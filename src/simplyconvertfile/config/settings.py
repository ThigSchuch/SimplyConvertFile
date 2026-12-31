#!/usr/bin/python3
"""
Settings management for simplyconvertfile action.

This module handles loading and saving user configuration files,
merging them with default settings, and providing a clean API
for accessing conversion command templates and conversion rules.

The settings system uses a hierarchical approach:
1. Default settings (shipped with the application)
2. System settings (installed in user config directory)
3. User customizations (user_settings.json)

Settings are merged with user customizations taking precedence.
"""

import json
import re
import shutil
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from simplyconvertfile.config.schema import (
    remove_invalid_entries,
    validate_settings,
)
from simplyconvertfile.utils.logging import Logger
from simplyconvertfile.utils.text import Text

# Remote settings URL (GitHub Pages)
REMOTE_SETTINGS_URL = (
    "https://thigschuch.github.io/SimplyConvertFile/settings/settings.json"
)
# Default check interval for remote settings updates (days)
DEFAULT_CHECK_INTERVAL_DAYS = 7
# Timeout for remote settings fetch (seconds)
REMOTE_FETCH_TIMEOUT = 3
SECONDS_PER_DAY = 24 * 60 * 60
VERSION_NUMBER_PATTERN = re.compile(r"\d+")
# Used when the settings have no ``default_formats`` entry for a group.
FALLBACK_DEFAULT_FORMATS: Dict[str, Tuple[str, ...]] = {
    "IMAGE": ("PNG", "JPEG"),
    "VIDEO": ("MP4", "MKV"),
    "AUDIO": ("MP3", "AAC"),
    "DOCUMENT": ("PDF", "DOCX"),
    "ARCHIVE": ("ZIP", "ISO"),
    "OFFICE": ("PDF", "DOCX"),
    "SPREADSHEET": ("XLSX", "CSV"),
    "PRESENTATION": ("PPTX", "PDF"),
    "MARKUP": ("HTML", "MD"),
    "DATA": ("JSON", "TXT"),
}


def _parse_version(version: object) -> Optional[Tuple[int, ...]]:
    """Read the numbers of a version string such as ``"2.0.1"``.

    Args:
        version: Value of a ``version`` setting.

    Returns:
        Optional[Tuple[int, ...]]: The numeric parts in order, or ``None`` when
            the value has no numbers.
    """
    if not isinstance(version, str):
        return None

    numbers = VERSION_NUMBER_PATTERN.findall(version)
    if not numbers:
        return None

    return tuple(int(number) for number in numbers)


class SettingsManager:
    """Manages user configuration settings for file conversions.

    Handles loading default settings, user customizations, and provides
    an API for accessing command templates and conversion rules.

    The settings manager implements a three-tier configuration system:
    - Default settings: Built-in application defaults
    - System settings: Application-maintained settings in user directory
    - User settings: User customizations that override defaults

    Attributes:
        _default_config_file: Path to built-in default settings.
        _user_config_dir: User configuration directory path.
        _system_config_file: System settings file in user directory.
        _user_config_file: User customization settings file.
        _merged_settings: Cached merged settings dictionary.

    Examples:
        >>> manager = SettingsManager()
        >>> settings = manager.load_settings()
        >>> template = manager.get_converter_template("image", "PNG")
    """

    def __init__(self, logger: Logger, text: Text, desktop_alerts: bool = True) -> None:
        """Initialize the settings manager.

        Sets up file paths for default, system, and user configuration files.
        Creates the user configuration directory if it doesn't exist and
        ensures all required configuration files are present. The remote
        settings check does not start until ``start_remote_check`` is called.

        Args:
            logger: Logger used for debug output.
            text: Translated messages.
            desktop_alerts: False to report a broken user file only through
                ``user_file_rejected``.

        Returns:
            None
        """
        self.logger = logger
        self.text = text
        self.desktop_alerts = desktop_alerts
        self.user_file_rejected = False
        self._default_config_file = Path(__file__).parent / "settings.json"
        self._default_user_config_file = Path(__file__).parent / "user_settings.json"
        self._user_config_dir = Path.home() / ".config" / "simplyconvertfile"
        self._system_config_file = self._user_config_dir / "settings.json"
        self._user_config_file = self._user_config_dir / "user_settings.json"

        self._merged_settings: Optional[Dict[str, Any]] = None

        self.logger.debug(
            "Initializing settings manager with config dir: {}", self._user_config_dir
        )
        self._ensure_user_config_exists()
        self.load_settings()

    @property
    def user_config_file(self) -> Path:
        """Path of the file that holds the user's own settings."""
        return self._user_config_file

    @property
    def default_settings(self) -> Dict[str, Any]:
        """Shipped settings, as they are before the user changes anything."""
        shipped_settings, _ = self._load_validated_file(self._default_config_file)
        user_template, _ = self._load_validated_file(self._default_user_config_file)
        return self._deep_merge_dicts(shipped_settings, user_template)

    def start_remote_check(self) -> threading.Thread:
        """Check for remote settings updates in a background thread.

        Returns:
            threading.Thread: The running daemon thread.
        """
        thread = threading.Thread(target=self._check_remote_settings, daemon=True)
        thread.start()
        return thread

    def _check_remote_settings(self) -> None:
        """Check for remote settings updates from GitHub Pages.

        Fetches the latest settings.json from the remote URL and updates
        the local system settings if a newer version is available.
        Checks at most once per week. Fails silently on any error.

        The check respects the user's ``auto_update_settings`` preference
        (defaults to True). User customizations in ``user_settings.json``
        are never modified.

        Returns:
            None
        """
        try:
            # Check if user opted out
            if not self.get("auto_update_settings", True):
                self.logger.debug("Remote settings check disabled by user")
                return

            # Check if enough time has passed since last check
            interval_days = self.get(
                "settings_check_interval_days", DEFAULT_CHECK_INTERVAL_DAYS
            )
            interval_seconds = interval_days * SECONDS_PER_DAY

            timestamp_file = self._user_config_dir / ".last_settings_check"
            last_check = self._read_last_check_time(timestamp_file)
            if last_check is not None:
                elapsed_seconds = time.time() - last_check
                if 0 <= elapsed_seconds < interval_seconds:
                    self.logger.debug(
                        "Skipping remote settings check (checked recently)"
                    )
                    return

            self.logger.debug("Checking for remote settings updates...")

            # Imported here: most runs skip the check and the import slows startup
            import urllib.request

            # Fetch remote settings
            req = urllib.request.Request(
                REMOTE_SETTINGS_URL,
                headers={"User-Agent": "SimplyConvertFile"},
            )
            with urllib.request.urlopen(req, timeout=REMOTE_FETCH_TIMEOUT) as response:
                remote_data = json.loads(response.read().decode("utf-8"))

            remote_issues = validate_settings(remote_data)
            if remote_issues:
                for issue in remote_issues:
                    self.logger.warning("Ignoring invalid remote settings: {}", issue)
                return

            # Compare versions
            local_settings = self._load_json_file(self._system_config_file)
            if self._needs_version_update(local_settings, remote_data):
                # Write remote settings as new system settings
                with open(self._system_config_file, "w", encoding="utf-8") as f:
                    json.dump(remote_data, f, indent=4, ensure_ascii=False)
                self.logger.info(
                    "Updated system settings from remote (version {} -> {})",
                    local_settings.get("version", "unknown"),
                    remote_data.get("version", "unknown"),
                )
                # Reload merged settings
                self.load_settings(force_reload=True)
            else:
                self.logger.debug("System settings are up to date")

            # Update timestamp
            timestamp_file.write_text(str(time.time()))

        except Exception as e:
            self.logger.debug("Remote settings check failed (non-fatal): {}", str(e))

    def _read_last_check_time(self, timestamp_file: Path) -> Optional[float]:
        """Read when the remote settings were last checked.

        Args:
            timestamp_file: File holding the time of the last check.

        Returns:
            Optional[float]: The time of the last check, or ``None`` when there
                is no readable timestamp, so the check runs again.
        """
        try:
            return float(timestamp_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def _ensure_user_config_exists(self) -> None:
        """Ensure user configuration directory and files exist.

        Creates the user config directory structure if it doesn't exist.
        Copies default settings to the user directory and creates empty
        user customization files. Updates system settings if version differs.

        Returns:
            None

        Note:
            This method handles version updates by replacing system settings
            when the default version differs from the installed version.
        """
        self.logger.debug(
            "Ensuring user config directory exists: {}", self._user_config_dir
        )
        if not self._user_config_dir.exists():
            self._user_config_dir.mkdir(parents=True, exist_ok=True)
            self.logger.debug("Created user config directory")

        if self._system_config_file.exists():
            try:
                default_settings = self._load_json_file(self._default_config_file)
                system_settings = self._load_json_file(self._system_config_file)

                if self._needs_version_update(system_settings, default_settings):
                    shutil.copy2(self._default_config_file, self._system_config_file)
                    self.logger.debug("Updated system settings to new version")
            except Exception:
                shutil.copy2(self._default_config_file, self._system_config_file)
                self.logger.debug(
                    "Copied default settings due to error loading existing"
                )
        elif self._default_config_file.exists():
            shutil.copy2(self._default_config_file, self._system_config_file)
            self.logger.debug("Copied default settings to system config")

        if not self._user_config_file.exists():
            shutil.copy2(self._default_user_config_file, self._user_config_file)
            self.logger.debug("Created user settings file")

    def _load_json_file(self, file_path: Path) -> Dict[str, Any]:
        """Load and parse a JSON configuration file.

        Args:
            file_path: Path to the JSON file to load.

        Returns:
            Dict[str, Any]: Dictionary containing the parsed JSON data.

        Raises:
            FileNotFoundError: If the configuration file doesn't exist.
            json.JSONDecodeError: If the file contains invalid JSON syntax.
        """
        try:
            with open(file_path, "r", encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError as e:
            raise FileNotFoundError(f"Configuration file not found: {file_path}") from e
        except json.JSONDecodeError as e:
            raise json.JSONDecodeError(
                f"Invalid JSON in configuration file: {file_path}", e.doc, e.pos
            ) from e

    def _load_validated_file(self, file_path: Path) -> Tuple[Dict[str, Any], bool]:
        """Load a settings file and leave out the entries that fail validation.

        Args:
            file_path: Path to the settings file.

        Returns:
            Tuple[Dict[str, Any], bool]: The usable settings, and whether the
                file had no invalid entries.

        Raises:
            FileNotFoundError: If the file doesn't exist.
            ValueError: If the file is not valid UTF-8 JSON, or its top level
                is not an object.
        """
        document = self._load_json_file(file_path)
        if not isinstance(document, dict):
            raise ValueError(f"Settings file must contain a JSON object: {file_path}")

        issues = validate_settings(document)
        for issue in issues:
            self.logger.warning(
                "Ignoring invalid setting in {}: {}", file_path.name, issue
            )

        return remove_invalid_entries(document, issues), not issues

    def _notify_user_settings_corrupted(self, already_reported: bool) -> None:
        """Warn the user that their settings file could not be used as written.

        Args:
            already_reported: True if the previous load rejected the file too.
        """
        self.user_file_rejected = True
        if already_reported or not self.desktop_alerts:
            return

        try:
            subprocess.Popen(
                [
                    "notify-send",
                    "--urgency=critical",
                    f"--app-name={self.text.UI.APPLICATION_TITLE}",
                    self.text.Notifications.USER_SETTINGS_CORRUPTED_TITLE,
                    self.text.Notifications.USER_SETTINGS_CORRUPTED_MESSAGE,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            self.logger.debug("Failed to show corrupted settings notification: {}", e)

    def _deep_merge_dicts(
        self, base: Dict[str, Any], override: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Deep merge two dictionaries with override values taking precedence.

        Performs a recursive merge of dictionaries, handling nested dictionaries
        and lists appropriately. Override values completely replace base values
        for simple types, but lists are prepended and dictionaries are merged.

        Args:
            base: Base dictionary to merge into.
            override: Dictionary with values that override the base.

        Returns:
            Dict[str, Any]: New dictionary with merged values.

        Note:
            For lists, the override items come first, in the order the
            override gives them, followed by the base items it does not repeat.
            For nested dictionaries, the merge is performed recursively.
        """
        result = base.copy()

        for key, value in override.items():
            if key in result:
                if isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = self._deep_merge_dicts(result[key], value)

                elif isinstance(result[key], list) and isinstance(value, list):
                    result[key] = value + [
                        item for item in result[key] if item not in value
                    ]

                else:
                    result[key] = value

            else:
                result[key] = value

        return result

    def load_settings(self, force_reload: bool = False) -> Dict[str, Any]:
        """Load and merge system and user settings.

        Loads settings from the three-tier configuration system:
        1. System settings (application defaults in user directory)
        2. User settings (customizations)
        3. Merges them with user settings taking precedence

        Args:
            force_reload: If True, reloads from disk even if cached. Defaults to False.

        Returns:
            Dict[str, Any]: Dictionary containing merged settings.

        Note:
            Settings are cached after first load for performance.
            Use force_reload=True to refresh from disk.
        """
        if self._merged_settings is not None and not force_reload:
            return self._merged_settings

        self.logger.debug("Loading settings from disk (force_reload={})", force_reload)
        try:
            system_settings, _ = self._load_validated_file(self._system_config_file)
            self.logger.debug("Loaded system settings successfully")
        except (FileNotFoundError, ValueError):
            try:
                system_settings, _ = self._load_validated_file(
                    self._default_config_file
                )
                self.logger.debug("Loaded default settings as fallback")
            except (FileNotFoundError, ValueError):
                system_settings = {
                    "version": "1.0.0",
                    "audio_rules": {},
                    "video_rules": {},
                    "image_rules": {},
                    "special_rules": [],
                }
                self.logger.warning("Using hardcoded fallback settings")

        user_settings: Dict[str, Any] = {}
        # A file already reported is not reported again on every reload.
        already_reported = self.user_file_rejected
        self.user_file_rejected = False
        try:
            user_settings, user_file_is_valid = self._load_validated_file(
                self._user_config_file
            )
            self.logger.debug("Loaded user settings successfully")
            if not user_file_is_valid:
                self._notify_user_settings_corrupted(already_reported)
        except FileNotFoundError:
            self.logger.debug("User settings file not found, using defaults")
        except ValueError:
            self.logger.warning("User settings file corrupted, using defaults")
            self._notify_user_settings_corrupted(already_reported)

        if user_settings:
            self._merged_settings = self._deep_merge_dicts(
                system_settings, user_settings
            )
            self.logger.debug("Merged system and user settings")
        else:
            self._merged_settings = system_settings
            self.logger.debug("Using system settings only")

        self._clear_derived_caches()

        return self._merged_settings

    def _clear_derived_caches(self) -> None:
        """Forget the results computed from settings that were just replaced."""
        SettingsManager.find_special_rule.cache_clear()
        SettingsManager.get_output_restricted_formats.cache_clear()
        SettingsManager.get_default_formats.cache_clear()

    def _needs_version_update(
        self, user_settings: Dict[str, Any], default_settings: Dict[str, Any]
    ) -> bool:
        """Check if system settings need to be updated based on version.

        Compares version numbers between installed system settings and
        default settings to determine if an update is needed. Versions are
        compared number by number, so "1.10" is newer than "1.9". Versions
        without numbers are only compared for equality.

        Args:
            user_settings: Current system settings from user directory.
            default_settings: Latest default settings from application.

        Returns:
            bool: True if settings should be replaced with newer version.
        """
        user_version = user_settings.get("version", "0.0.0")
        default_version = default_settings.get("version", "1.0.0")

        installed = _parse_version(user_version)
        available = _parse_version(default_version)
        if installed is None or available is None:
            return user_version != default_version

        width = max(len(installed), len(available))
        installed += (0,) * (width - len(installed))
        available += (0,) * (width - len(available))

        return installed < available

    def get_special_rules(self) -> List[Dict[str, Any]]:
        """Get list of special conversion rules.

        Retrieves all special conversion rules defined in settings.
        Special rules handle cross-format conversions that don't follow
        standard converter patterns (e.g., PDF→JPEG, MP4→MP3).

        Returns:
            List[Dict[str, Any]]: List of special rule dictionaries, each containing
                                'from_format', 'to_format', and command information.
        """
        special_rules = self.get("special_rules", [])
        return special_rules if isinstance(special_rules, list) else []

    @lru_cache(maxsize=256)
    def find_special_rule(
        self, from_format: str, to_format: str
    ) -> Optional[Dict[str, Any]]:
        """Find a special rule for specific format conversion.

        Searches through special conversion rules to find one that matches
        the given source and target formats.

        Args:
            from_format: Source format (case-insensitive).
            to_format: Target format (case-insensitive).

        Returns:
            Optional[Dict[str, Any]]: Special rule dictionary if found, None otherwise.

        Examples:
            >>> rule = manager.find_special_rule("PDF", "JPEG")
            >>> rule is not None
            True
        """
        from_format = from_format.upper()
        to_format = to_format.upper()
        if not from_format or not to_format:
            return None

        return next(
            (
                rule
                for rule in self.get_special_rules()
                if (
                    rule.get("from", "").upper() == from_format
                    and rule.get("to", "").upper() == to_format
                )
            ),
            None,
        )

    def _find_special_rule_through_aliases(
        self, from_format: str, to_format: str
    ) -> Optional[Dict[str, Any]]:
        """Find a special rule written for the canonical names of two formats.

        Args:
            from_format: Source format, possibly an alias such as JPG.
            to_format: Target format, possibly an alias.

        Returns:
            Optional[Dict[str, Any]]: The rule, or ``None`` if there is none.
        """
        aliases = self.get("format_aliases", {})
        canonical_from = aliases.get(from_format.upper(), from_format)
        canonical_to = aliases.get(to_format.upper(), to_format)

        return self.find_special_rule(canonical_from, canonical_to)

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting value with a default fallback.

        Retrieves a setting value from the merged settings, returning the
        default value if the key is not found.

        Args:
            key: Setting key to retrieve.
            default: Default value to return if key not found.

        Returns:
            Any: The setting value or the default value.

        Examples:
            >>> version = manager.get("version", "1.0.0")
            >>> timeout = manager.get("timeout", 30000)
        """
        settings = self.load_settings()
        return settings.get(key, default)

    @lru_cache(maxsize=128)
    def get_output_restricted_formats(self) -> set:
        """Get formats that are restricted from being used as output targets.

        Returns a set of formats that cannot be generated as output due to
        technical limitations or specialized requirements. These include:
        - Archive formats that require specific internal structures (DMG, DEB, RPM)
        - Image formats that need specialized hardware/software (RAW formats)

        However, if a user defines a special rule for creating these formats,
        they will be allowed as exceptions.

        Returns:
            set: Set of format names (uppercase) that are restricted as output targets.
        """
        output_restricted: set[str] = self.get("output_restricted_formats", set())
        return {fmt.upper() for fmt in output_restricted}

    @lru_cache(maxsize=32)
    def get_default_formats(self, group_name: str) -> List[str]:
        """Get the default target formats for a format group.

        Retrieves the recommended target formats for a given format group
        (IMAGE, VIDEO, AUDIO, DOCUMENT, ARCHIVE).

        Args:
            group_name: Name of the format group (case-insensitive).

        Returns:
            List[str]: List of default format names (uppercase) for the group.
                      Falls back to hardcoded defaults if not configured.

        Examples:
            >>> formats = manager.get_default_formats("IMAGE")
            >>> "PNG" in formats
            True
        """
        group_key = group_name.upper()
        default_formats_config: dict = self.get("default_formats", {})
        configured_formats = {
            name.upper(): formats for name, formats in default_formats_config.items()
        }

        formats = configured_formats.get(
            group_key, FALLBACK_DEFAULT_FORMATS.get(group_key, ())
        )

        return [fmt.upper() for fmt in formats]

    def get_converter_template(
        self,
        converter_type: str,
        target_format: str,
        source_format: str = "",
    ) -> tuple[Optional[str], Optional[dict]]:
        """Get the appropriate command template for a converter type and target format.

        Retrieves command templates from settings, checking format-specific
        templates first, then falling back to general command templates. Handles
        special conversion rules for cross-format conversions.

        Args:
            converter_type: Type of converter ('audio', 'video', 'image', 'document', 'archive', 'special').
            target_format: Target format (e.g., 'MP3', 'MP4', 'JPEG').
            source_format: Source format, required for the special converter type.

        Returns:
            tuple[Optional[str], Optional[dict]]: Tuple containing:
                - Command template string or None if not found
                - Rule dictionary or None (for additional context)

        Examples:
            >>> template, rule = manager.get_converter_template("image", "PNG")
            >>> template is not None
            True
        """
        self.logger.debug(
            "Getting converter template for type '{}' and format '{}'",
            converter_type,
            target_format,
        )
        settings = self.load_settings()

        if converter_type == "special":
            rule = self.find_special_rule(
                source_format, target_format
            ) or self._find_special_rule_through_aliases(source_format, target_format)
            if not rule:
                self.logger.warning(
                    "No special rule found for {} -> {}", source_format, target_format
                )
                return None, None

            self.logger.debug("Found special rule for conversion")

            command = rule.get("command")
            if command:
                self.logger.debug("Returning special rule command")
                return command, rule
            else:
                self.logger.warning("Special rule found but has no command")
                return None, None

        rule_key = f"{converter_type}_rules"
        rule = settings.get(rule_key, {})

        format_commands = rule.get("by_target", {})
        target_format_upper = target_format.upper()

        if target_format_upper in format_commands:
            self.logger.debug("Using format-specific command template")
            return format_commands[target_format_upper], None

        template = rule.get("default")
        self.logger.debug("Using general command template: {}", template is not None)
        return template, rule
