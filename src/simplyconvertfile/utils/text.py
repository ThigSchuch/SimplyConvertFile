#!/usr/bin/python3
"""
Internationalization and text utilities for the file converter.

This module handles all text localization and provides a centralized
location for all user-facing strings in the application.

Nothing runs on import: ``setup_translations`` binds the gettext catalogue and
``Text`` translates the messages when it is created.
"""

import gettext
import inspect
import locale
import subprocess
from pathlib import Path
from typing import Callable, List

from simplyconvertfile import APP_ID

_PACKAGE_DIR = Path(__file__).parent.parent


def get_locale_directories() -> List[str]:
    """Return the directories that may hold translation catalogues.

    The first directory that exists is used:
    1. Package-relative po/ directory (development / pip install)
    2. System locale directory (/usr/share/locale)
    3. User locale directory (~/.local/share/locale) - legacy

    Returns:
        List[str]: Candidate directories in priority order.
    """
    return [
        str(_PACKAGE_DIR / "po"),
        "/usr/share/locale",
        str(Path.home() / ".local" / "share" / "locale"),
    ]


def _compile_po_files(po_dir: Path) -> None:
    """Compile .po files to .mo if missing or outdated (dev/fallback).

    This ensures translations work when running from source without
    a prior build step. Silently skips if msgfmt is not available.
    """
    for po_file in po_dir.glob("*.po"):
        lang = po_file.stem
        out_dir = po_dir / lang / "LC_MESSAGES"
        mo_file = out_dir / f"{APP_ID}.mo"

        if mo_file.exists() and mo_file.stat().st_mtime >= po_file.stat().st_mtime:
            continue

        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["msgfmt", "-o", str(mo_file), str(po_file)],
                check=True,
                capture_output=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError, OSError):
            pass


def setup_translations() -> None:
    """Apply the system locale and bind the gettext catalogue.

    Binds the first locale directory that contains translation files, compiling
    outdated ``.po`` files first. ``bindtextdomain`` overwrites previous calls
    for the same domain, so only the right directory may be bound.
    """
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass

    locale_dirs = get_locale_directories()
    bound = False
    for locale_dir in locale_dirs:
        directory = Path(locale_dir)
        if directory.is_dir():
            _compile_po_files(directory)
            gettext.bindtextdomain(APP_ID, locale_dir)
            bound = True
            break

    if not bound:
        gettext.bindtextdomain(APP_ID, locale_dirs[0])

    gettext.textdomain(APP_ID)


def _(message: str) -> str:
    """Mark a message for translation without translating it.

    ``Text`` translates the marked messages when it is created, so the
    catalogue must be bound before that. The name is the gettext keyword, which
    keeps message extraction working.

    Args:
        message: The message to mark.

    Returns:
        str: The same message.
    """
    return message


class TranslatedGroup:
    """One group of translated messages, such as ``text.UI``."""

    def __init__(self, group: type, translate: Callable[[str], str]) -> None:
        """Translate every message of a group.

        Args:
            group: Class holding the untranslated messages.
            translate: Function that translates a message.
        """
        self.__doc__ = group.__doc__
        for name, message in vars(group).items():
            if not name.startswith("_"):
                setattr(self, name, translate(message))


class Text:
    """Centralized text constants for the application.

    All user-facing strings are defined here to facilitate internationalization
    and maintain consistency across the application. Strings are wrapped with
    gettext _() function for translation support.

    This class contains constants organized into categories for:
    - UI elements and labels
    - File validation messages
    - Conversion process messages
    - Error handling and notifications
    - Application constants

    All messages support string formatting with named placeholders.

    Examples:
        >>> text = Text()
        >>> text.UI.APPLICATION_TITLE
        'File Converter'
        >>> text.Validation.FILE_NOT_FOUND_MESSAGE.format(path="/tmp/test.jpg")
        "File not found:\n/tmp/test.jpg\n\nCheck if the file exists."
    """

    class UI:
        """UI elements, labels, and button text."""

        APPLICATION_TITLE = _("File Converter")
        FORMAT_SELECTION_LABEL = _("Choose output format:")
        CONVERSION_PROGRESS_LABEL = _("Converting\n{file} to {extension}")
        COPY_ERROR_BUTTON_LABEL = _("Copy Error")
        COPY_COMMAND_BUTTON_LABEL = _("Copy Command")
        REPORT_ERROR_BUTTON_LABEL = _("Report Error")
        OK_BUTTON_LABEL = _("OK")
        CANCEL_BUTTON_LABEL = _("Cancel")
        CANCELLING_BUTTON_LABEL = _("Cancelling...")
        START_BUTTON_LABEL = _("Start")
        ERROR_DETAILS_COPIED_MESSAGE = _("Error details copied to clipboard")
        INSTALL_COMMAND_COPIED_MESSAGE = _("Install command copied to clipboard")
        MANUAL_INSTALLATION_REQUIRED_MESSAGE = _(
            "No installation instructions available. Please install '{dependency}' manually."
        )
        MIXED_FORMATS_PLACEHOLDER = _("multiple files selected")
        ADD_FILES_BUTTON_LABEL = _("Add files")
        CONVERT_BUTTON_LABEL = _("Convert")
        DROP_FILES_PLACEHOLDER = _("Drag and drop files here")
        REMOVE_FILE_TOOLTIP = _("Remove")
        MENU_TOOLTIP = _("Menu")
        ABOUT_MENU_LABEL = _("About")
        SETTINGS_MENU_LABEL = _("Settings")
        IGNORED_FILES_MESSAGE = _("Folders and unsupported files ignored: {count}")
        SUPPORTED_FORMATS_FILTER_LABEL = _("Supported Formats")
        ALL_FILES_FILTER_LABEL = _("All Files")
        SAVE_BUTTON_LABEL = _("Save")

    class Settings:
        """Settings editor messages."""

        INVALID_JSON_MESSAGE = _(
            "Invalid JSON at line {line}, column {column}: {error}"
        )
        INVALID_SETTINGS_MESSAGE = _("Invalid settings:\n{errors}")
        SAVE_FAILED_MESSAGE = _("Could not save the settings: {error}")
        PLACEHOLDERS_TITLE = _("Placeholders you can use in commands:")
        PLACEHOLDER_INPUT_LABEL = _("Path of the file being converted")
        PLACEHOLDER_OUTPUT_LABEL = _("Path of the converted file")
        PLACEHOLDER_INPUT_NAME_LABEL = _("Name of the original file")
        PLACEHOLDER_INPUT_STEM_LABEL = _("Name of the original file without extension")
        PLACEHOLDER_OUTPUT_DIR_LABEL = _("Folder of the converted file")
        PLACEHOLDER_FORMAT_LABEL = _("Target format in lowercase")
        PLACEHOLDER_TEMP_FILE_LABEL = _("Temporary file, deleted afterwards")
        PLACEHOLDER_TEMP_DIR_LABEL = _("Temporary folder, deleted afterwards")
        RESET_BUTTON_LABEL = _("Reset to default")
        ADD_RULE_BUTTON_LABEL = _("Add rule")
        GENERAL_TAB_LABEL = _("General")
        NOTIFICATIONS_TAB_LABEL = _("Notifications")
        FORMATS_TAB_LABEL = _("Default formats")
        RULES_TAB_LABEL = _("Custom rules")
        AUTO_UPDATE_LABEL = _("Update settings automatically")
        PRESELECT_FORMAT_LABEL = _("Preselect the most used format")
        CANONICAL_FORMATS_LABEL = _("Use canonical format names")
        DANGEROUS_COMMANDS_LABEL = _("Allow dangerous commands after confirmation")
        CHECK_INTERVAL_LABEL = _("Days between update checks")
        FOLDER_THRESHOLD_LABEL = _("Files needed to create an output folder")
        FOLDER_NAME_LABEL = _("Output folder name")
        NOTIFICATIONS_ENABLED_LABEL = _("Show notifications")
        ON_START_LABEL = _("Conversion started")
        ON_SUCCESS_LABEL = _("Conversion succeeded")
        ON_FAILURE_LABEL = _("Conversion failed")
        ON_CANCEL_LABEL = _("Conversion cancelled")
        ON_BATCH_START_LABEL = _("Batch started")
        ON_BATCH_FINISH_LABEL = _("Batch finished")
        ON_BATCH_CANCEL_LABEL = _("Batch cancelled")
        ON_BATCH_STEP_START_LABEL = _("Batch file started")
        ON_BATCH_STEP_SUCCESS_LABEL = _("Batch file succeeded")
        ON_BATCH_STEP_FAILURE_LABEL = _("Batch file failed")
        ON_MISSING_DEPENDENCY_LABEL = _("Missing dependency")
        ON_SETTINGS_CORRUPTED_LABEL = _("Corrupted settings")
        IMAGE_LABEL = _("Images")
        VIDEO_LABEL = _("Videos")
        AUDIO_LABEL = _("Audio")
        OFFICE_LABEL = _("Office documents")
        SPREADSHEET_LABEL = _("Spreadsheets")
        PRESENTATION_LABEL = _("Presentations")
        MARKUP_LABEL = _("Markup")
        DATA_LABEL = _("Data")
        ARCHIVE_LABEL = _("Archives")
        RULE_SOURCE_LABEL = _("From format")
        RULE_TARGET_LABEL = _("To format")
        RULE_COMMAND_LABEL = _("Command (one per line)")
        RULE_SUFFIX_LABEL = _("Temporary file suffix")

    class Validation:
        """File and input validation messages."""

        INVALID_USAGE_MESSAGE = _("Select one or more files to convert.")
        FILE_NOT_FOUND_MESSAGE = _(
            "File not found:\n{path}\n\nCheck if the file exists."
        )
        INVALID_FILE_MESSAGE = _(
            "Invalid file:\n{path}\n\nSelect a file, not a folder."
        )
        MISSING_EXTENSION_MESSAGE = _(
            "No file extension:\n{path}\n\n"
            "Add an extension (e.g., .jpg, .mp4, .pdf) to determine the format."
        )
        UNSUPPORTED_FORMAT_ERROR_MESSAGE = _("Unsupported file format: {extension}")
        UNSUPPORTED_FORMAT_DETAILS_MESSAGE = _(
            "The file '{filename}' has an unsupported format ({extension}).\n\n"
            "This format is not recognized by the converter or the required "
            "tools are not installed on your system."
        )
        ERRORS_MESSAGE = _(
            "Found {error_count} validation error(s) in the selected files:\n\n"
            "{errors}\n\n"
            "The process will continue with valid files only."
        )

    class Conversion:
        """Conversion process related messages."""

        ERROR_MESSAGE = _("Conversion failed.")
        NO_SUITABLE_CONVERTER_MESSAGE = _("No converter found for this format")
        NO_CONVERSION_OPTIONS_MESSAGE = _(
            "No converters available for {extension} files.\n\n"
            "File: {filename}\n\n"
            "Possible causes:\n"
            "• Missing rules\n"
            "• Missing required tools\n"
            "• Unsupported format\n"
            "• Installation issue\n\n"
            "Check system dependencies."
        )
        CONVERTER_ERROR_DETAILS_MESSAGE = _(
            "Failed to create converter for {source} → {target}\n\n"
            "File: {file}\n\n"
            "This could indicate:\n"
            "• Missing conversion tools\n"
            "• Incompatible format combination\n"
            "• System configuration issue"
        )
        BATCH_CONVERSION_PROGRESS_MESSAGE = _(
            "Converting {current} of {total} files to {extension}\n{file}"
        )
        OUTPUT_DIRECTORY_ERROR_MESSAGE = _(
            "Failed to create or access output directory.\n\n" "Error: {error}"
        )
        FAILED_MESSAGE = _("Conversion failed: {error}")
        CANCELLED_BY_USER_MESSAGE = _("Conversion cancelled by user")
        FAILED_CHECK_TOOLS_MESSAGE = _(
            "Conversion failed - check if required tools are installed "
            "(e.g., ffmpeg, convert, 7z, rar, etc.) and the file format is supported"
        )
        TEMPLATE_ERROR_MESSAGE = _("Template error: {error}")

    class Errors:
        """General error messages and tool-related errors."""

        MISSING_TOOL_MESSAGE = _("Required tool '{tool}' is not installed.")
        MISSING_TOOL_MAIN_MESSAGE = _(
            "The conversion tool '{tool}' is required but not found on your system."
        )
        MISSING_TOOL_ERROR_DETAILS = _(
            "Missing Tool: {tool}\n\n"
            "Install Command:\n{install_command}\n\n"
            "Instructions:\n"
            "Copy the install command above and run it in your terminal. "
            "If the command does not work, please refer to your distribution's "
            "package manager or the tool's official installation instructions."
        )
        UNEXPECTED_ERROR_MESSAGE = _("An unexpected error occurred during conversion.")
        REQUIRED_TOOL_NOT_FOUND_MESSAGE = _(
            "Required tool not found. Please make sure all required "
            "conversion tools are installed (e.g., ffmpeg, convert, etc.)"
        )
        SHELL_COMMAND_EXECUTION_FAILED_MESSAGE = _(
            "Shell command execution failed.\n\nError: {error}\n\nCommand: {command}"
        )
        CHAINED_COMMAND_EXECUTION_FAILED_MESSAGE = _(
            "Chained command execution failed.\n\nError: {error}\n\nCommand: {command}"
        )
        FAILED_CONVERSIONS_PLACEHOLDER = _("Failed conversions:\n\n{errors}")
        FAILED_TO_CREATE_TEMP_DIR_MESSAGE = _("Failed to create temporary directory")
        TEMP_DIR_NOT_AVAILABLE_MESSAGE = _("Temporary directory not available")
        TEMP_DIR_DOES_NOT_EXIST_MESSAGE = _("Temporary directory does not exist")
        NO_ARCHIVE_TEMPLATE_MESSAGE = _("No archive template available in settings")
        NO_CONTENTS_IN_ARCHIVE_MESSAGE = _("No contents found in extracted archive")

    class Operations:
        """Operation status and batch processing messages."""

        FAILED_MESSAGE = _("Operation failed")
        CANCELLED_BY_USER_MESSAGE = _("Operation cancelled by user")
        CHAINED_COMMAND_STEP_FAILED_MESSAGE = _(
            "Step {step}/{total} failed.\n\nError: {error}\n\nCommand: {command}"
        )
        FILE_VALIDATION_FAILED_MESSAGE = _(
            "File validation failed: {file}\n\n"
            "The previous conversion step likely failed.\n\n"
            "Previous step output:\n{previous_error}"
        )
        BATCH_CONVERSION_CANCELLED_MESSAGE = _("Batch conversion cancelled")
        BATCH_CONVERSION_COMPLETED_WITH_ERRORS_MESSAGE = _(
            "Batch conversion completed with {error_count} error(s)."
        )
        EMPTY_COMMAND_MESSAGE = _("No command to execute")

    class Notifications:
        """Desktop notification titles and messages."""

        SUCCESS_TITLE = _("Conversion Complete")
        SUCCESS_MESSAGE = _("Successfully converted {filename} to {extension}")
        FAILURE_TITLE = _("Conversion Failed")
        FAILURE_MESSAGE = _("Failed to convert {filename} to {extension}")
        BATCH_SUCCESS_TITLE = _("Batch Conversion Complete")
        BATCH_SUCCESS_MESSAGE = _(
            "Successfully converted {successful} of {total} files to {extension}"
        )
        BATCH_FAILURE_TITLE = _("Batch Conversion Failed")
        BATCH_FAILURE_MESSAGE = _(
            "Failed to convert {failed} of {total} files to {extension}"
        )
        CONVERSION_STARTED_TITLE = _("Conversion Started")
        CONVERSION_STARTED_MESSAGE = _(
            "Conversion started for {filename} to {extension}"
        )
        BATCH_CONVERSION_STARTED_TITLE = _("Batch Conversion Started")
        BATCH_CONVERSION_STARTED_MESSAGE = _(
            "Batch conversion of {total} files to {extension} has started"
        )
        BATCH_STEP_CONVERSION_STARTED_TITLE = _("Batch Step Conversion Started")
        BATCH_STEP_CONVERSION_STARTED_MESSAGE = _(
            "Converting {filename} to {extension}"
        )
        BATCH_CONVERSION_CANCELLED_TITLE = _("Batch Conversion Cancelled")
        BATCH_CONVERSION_CANCELLED_MESSAGE = _(
            "Conversion cancelled after processing {completed} of {total} files to {extension}"
        )
        SINGLE_CONVERSION_CANCELLED_TITLE = _("Conversion Cancelled")
        SINGLE_CONVERSION_CANCELLED_MESSAGE = _(
            "File conversion to {extension} was cancelled"
        )
        USER_SETTINGS_CORRUPTED_TITLE = _("Settings Error")
        USER_SETTINGS_CORRUPTED_MESSAGE = _(
            "User settings file is corrupted\n"
            "(~/.config/simplyconvertfile/user_settings.json)\n"
            "Using default settings instead."
        )
        MISSING_TOOL_TITLE = _("Missing Conversion Tool")
        MISSING_TOOL_MESSAGE = _("Required tool '{tool}' is not installed.")

    class Security:
        """Security-related messages for dangerous command detection."""

        DANGEROUS_COMMAND_BLOCKED_TITLE = _("Dangerous Command Blocked")
        DANGEROUS_COMMAND_BLOCKED_MESSAGE = _(
            "A potentially dangerous command was blocked.\n\n"
            "Reason: {reason}\n\n"
            "Command: {command}\n\n"
            "If you need to allow dangerous commands, enable the "
            "'allow_dangerous_commands' option in your user settings."
        )
        DANGEROUS_COMMAND_CONFIRM_TITLE = _("Potentially Dangerous Command")
        DANGEROUS_COMMAND_CONFIRM_MESSAGE = _(
            "The following command contains a potentially dangerous operation "
            "and requires your confirmation to proceed.\n\n"
            "Reason: {reason}\n\n"
            "Command:\n{command}"
        )
        CONTINUE_ANYWAY_BUTTON_LABEL = _("Continue Anyway")

        # Dangerous command category labels
        CATEGORY_PRIVILEGE_ESCALATION = _("privilege escalation")
        CATEGORY_FILE_DELETION = _("file deletion")
        CATEGORY_DIRECTORY_DELETION = _("directory deletion")
        CATEGORY_FILE_DESTRUCTION = _("file destruction")
        CATEGORY_FILE_TRUNCATION = _("file truncation")
        CATEGORY_RAW_DISK_OPERATION = _("raw disk operation")
        CATEGORY_FILESYSTEM_CREATION = _("filesystem creation")
        CATEGORY_DISK_PARTITIONING = _("disk partitioning")
        CATEGORY_FILESYSTEM_SIGNATURE_REMOVAL = _("filesystem signature removal")
        CATEGORY_BLOCK_DEVICE_DISCARD = _("block device discard")
        CATEGORY_SYSTEM_SHUTDOWN = _("system shutdown")
        CATEGORY_SYSTEM_REBOOT = _("system reboot")
        CATEGORY_SYSTEM_POWER_OFF = _("system power off")
        CATEGORY_SYSTEM_HALT = _("system halt")
        CATEGORY_SYSTEM_INIT_CONTROL = _("system init control")
        CATEGORY_SYSTEM_SERVICE_CONTROL = _("system service control")
        CATEGORY_NETWORK_ACCESS = _("network access")
        CATEGORY_NETWORK_DOWNLOAD = _("network download")
        CATEGORY_NETWORK_CONNECTION = _("network connection")
        CATEGORY_REMOTE_SHELL_ACCESS = _("remote shell access")
        CATEGORY_REMOTE_FILE_COPY = _("remote file copy")
        CATEGORY_REMOTE_FILE_SYNC = _("remote file sync")
        CATEGORY_FILE_TRANSFER = _("file transfer")
        CATEGORY_PERMISSION_CHANGE = _("permission change")
        CATEGORY_OWNERSHIP_CHANGE = _("ownership change")
        CATEGORY_GROUP_OWNERSHIP_CHANGE = _("group ownership change")
        CATEGORY_SHELL_CODE_EXECUTION = _("shell code execution")
        CATEGORY_DANGEROUS_OPERATION = _("dangerous operation")

    class CLI:
        """Command-line interface messages."""

        APPLICATION_DESCRIPTION = _(
            "Universal file format converter for Linux. Supports images, videos, audio, documents, and archives."
        )
        FILES_ARGUMENT_HELP = _(
            "File paths to convert (optional; opens a window if none)"
        )
        GITHUB_LINK_MESSAGE = _("For more info, visit {url}")
        PICK_ARGUMENT_HELP = _("Open the file picker directly")
        SETTINGS_ARGUMENT_HELP = _("Open the settings editor")
        TO_ARGUMENT_HELP = _("Convert to this format without opening any window")
        TO_REQUIRES_FILES_MESSAGE = _("--to needs a format and at least one file")
        UNSUPPORTED_CONVERSION_MESSAGE = _("Cannot convert {source} to {target}")
        CONVERSION_FAILED_MESSAGE = _("Conversion failed")
        INTERRUPTED_MESSAGE = _("Interrupted")

    def __init__(self, translate: Callable[[str], str] = gettext.gettext) -> None:
        """Translate every message.

        Args:
            translate: Function that translates a message. Defaults to gettext,
                which uses the catalogue bound by ``setup_translations``.
        """
        for name, group in vars(type(self)).items():
            if inspect.isclass(group):
                setattr(self, name, TranslatedGroup(group, translate))
