#!/usr/bin/python3
"""
Structural validation of settings documents.

Settings are shipped with the application, replaced by remote updates and edited
by hand, so a malformed entry has to be found when the file is loaded instead of
when a conversion happens to use it. Every key is optional and unknown keys are
kept, so older and newer files keep working. Only the shape of the keys this
application reads is checked.
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable, Dict, List, Mapping, Set, Tuple, Union

from simplyconvertfile.config.types import ConverterType

PathPart = Union[str, int]
SettingsPath = Tuple[PathPart, ...]

COMMENT_KEY_PREFIX = "_"
MINIMUM_CHECK_INTERVAL_DAYS = 0
MINIMUM_DIRECTORY_THRESHOLD = 0
TEMPORARY_TEXT_KEYS = ("directory_prefix", "file_prefix", "file_suffix")
RULE_SECTIONS = tuple(
    f"{member.value}_rules"
    for member in ConverterType
    if member is not ConverterType.SPECIAL
)


@dataclass(frozen=True)
class SettingsIssue:
    """A problem found in a settings document.

    Attributes:
        path: Location of the offending value; empty for the document itself.
        message: What is wrong with it.
    """

    path: SettingsPath
    message: str

    def __str__(self) -> str:
        """Describe the issue with a readable location.

        Returns:
            str: Text such as ``special_rules[3]: 'to' must be a non-empty string``.
        """
        return f"{format_path(self.path)}: {self.message}"


Issues = List[SettingsIssue]
Checker = Callable[[object, SettingsPath, Issues], None]


def format_path(path: SettingsPath) -> str:
    """Write a settings path the way it would be typed in a JSON file.

    Args:
        path: Keys and list positions leading to a value.

    Returns:
        str: Dotted keys with list positions in brackets, ``settings`` when empty.
    """
    if not path:
        return "settings"

    text = ""
    for part in path:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else part

    return text


def _is_text(value: object) -> bool:
    """Tell whether a value is a string with visible characters.

    Args:
        value: Value read from JSON.

    Returns:
        bool: True for non-blank strings.
    """
    return isinstance(value, str) and bool(value.strip())


def _check_flag(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require ``true`` or ``false``.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if not isinstance(value, bool):
        issues.append(SettingsIssue(path, "must be true or false"))


def _check_opt_out_flag(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require a value that is read as on or off, so an opt-out is never dropped.

    Numbers and ``null`` are accepted next to booleans because the application
    reads them by truthiness; anything else would silently count as "on".

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if value is not None and not isinstance(value, (bool, int)):
        issues.append(SettingsIssue(path, "must be true or false"))


def _check_text(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require a non-blank string.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if not _is_text(value):
        issues.append(SettingsIssue(path, "must be a non-empty string"))


def _check_any_text(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require a string, which may be empty.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if not isinstance(value, str):
        issues.append(SettingsIssue(path, "must be a string"))


def _minimum_number(minimum: int) -> Checker:
    """Build a check that requires a whole number of at least ``minimum``.

    Args:
        minimum: Smallest accepted value.

    Returns:
        Checker: Function usable as a settings check.
    """

    def check(value: object, path: SettingsPath, issues: Issues) -> None:
        is_valid = (
            isinstance(value, int) and not isinstance(value, bool) and value >= minimum
        )
        if not is_valid:
            issues.append(
                SettingsIssue(path, f"must be a whole number of at least {minimum}")
            )

    return check


def _check_directory_name(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require a plain folder name that cannot point outside the output folder.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    is_plain_name = (
        isinstance(value, str)
        and _is_text(value)
        and PurePosixPath(value).name == value
        and value not in (".", "..")
    )
    if not is_plain_name:
        issues.append(SettingsIssue(path, "must be a folder name without a path"))


def _check_template(value: object, path: SettingsPath, issues: Issues) -> None:
    """Require a command string or a non-empty list of command strings.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if _is_text(value):
        return

    if isinstance(value, list) and value and all(_is_text(step) for step in value):
        return

    issues.append(
        SettingsIssue(path, "must be a command or a non-empty list of commands")
    )


def _check_mapping(check_value: Checker) -> Checker:
    """Build a check that requires an object whose values pass ``check_value``.

    Args:
        check_value: Check applied to every value of the object.

    Returns:
        Checker: Function usable as a settings check.
    """

    def check(value: object, path: SettingsPath, issues: Issues) -> None:
        if not isinstance(value, dict):
            issues.append(SettingsIssue(path, "must be an object"))
            return

        for key, item in value.items():
            check_value(item, path + (key,), issues)

    return check


def _check_list(check_item: Checker) -> Checker:
    """Build a check that requires a list whose items pass ``check_item``.

    Args:
        check_item: Check applied to every item of the list.

    Returns:
        Checker: Function usable as a settings check.
    """

    def check(value: object, path: SettingsPath, issues: Issues) -> None:
        if not isinstance(value, list):
            issues.append(SettingsIssue(path, "must be a list"))
            return

        for index, item in enumerate(value):
            check_item(item, path + (index,), issues)

    return check


def _check_temporary(value: object, path: SettingsPath, issues: Issues) -> None:
    """Check the ``temporary`` section.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if not isinstance(value, dict):
        issues.append(SettingsIssue(path, "must be an object"))
        return

    if "directory" in value:
        _check_text(value["directory"], path + ("directory",), issues)

    for key in TEMPORARY_TEXT_KEYS:
        if key in value:
            _check_any_text(value[key], path + (key,), issues)


_check_templates_by_target = _check_mapping(_check_template)


def _check_rule_section(value: object, path: SettingsPath, issues: Issues) -> None:
    """Check a ``<type>_rules`` section.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if not isinstance(value, dict):
        issues.append(SettingsIssue(path, "must be an object"))
        return

    if "by_target" in value:
        _check_templates_by_target(value["by_target"], path + ("by_target",), issues)

    if "default" in value:
        _check_template(value["default"], path + ("default",), issues)


def _is_section_marker(entry: Mapping[object, object]) -> bool:
    """Tell whether a special rule entry only labels a section of the file.

    Args:
        entry: Entry of the ``special_rules`` list.

    Returns:
        bool: True when every key starts with an underscore, as in ``_COMMENT_``.
    """
    return bool(entry) and all(
        isinstance(key, str) and key.startswith(COMMENT_KEY_PREFIX) for key in entry
    )


def _check_format_pair(
    entry: object, path: SettingsPath, issues: Issues, needs_command: bool
) -> None:
    """Check a ``from``/``to`` entry; every problem is reported on the entry.

    Reporting on the entry itself lets the caller drop the whole rule.

    Args:
        entry: Value to check.
        path: Where the entry sits in the document.
        issues: List that receives the problems found.
        needs_command: Whether the entry must carry a command template.
    """
    if not isinstance(entry, dict):
        issues.append(SettingsIssue(path, "must be an object"))
        return

    for field in ("from", "to"):
        if field not in entry:
            issues.append(SettingsIssue(path, f"is missing '{field}'"))
        elif not _is_text(entry[field]):
            issues.append(SettingsIssue(path, f"'{field}' must be a non-empty string"))

    if needs_command:
        found: Issues = []
        if "command" not in entry:
            issues.append(SettingsIssue(path, "is missing 'command'"))
        else:
            _check_template(entry["command"], path, found)
            issues.extend(
                SettingsIssue(path, f"'command' {issue.message}") for issue in found
            )

    suffix = entry.get("temp_file_suffix")
    if suffix is not None and not (isinstance(suffix, str) and suffix.startswith(".")):
        issues.append(
            SettingsIssue(path, "'temp_file_suffix' must be a string such as '.png'")
        )


def _check_special_rule(value: object, path: SettingsPath, issues: Issues) -> None:
    """Check one entry of ``special_rules``; section markers are accepted.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    if isinstance(value, dict) and _is_section_marker(value):
        return

    _check_format_pair(value, path, issues, needs_command=True)


def _check_exclusion(value: object, path: SettingsPath, issues: Issues) -> None:
    """Check one entry of ``conversion_exclusions``.

    Args:
        value: Value to check.
        path: Where the value sits in the document.
        issues: List that receives the problems found.
    """
    _check_format_pair(value, path, issues, needs_command=False)


TOP_LEVEL_CHECKS: Dict[str, Checker] = {
    "version": _check_text,
    "auto_update_settings": _check_opt_out_flag,
    "settings_check_interval_days": _minimum_number(MINIMUM_CHECK_INTERVAL_DAYS),
    "directory_creation_threshold": _minimum_number(MINIMUM_DIRECTORY_THRESHOLD),
    "output_directory_name": _check_directory_name,
    "temporary": _check_temporary,
    "allow_dangerous_commands": _check_flag,
    "use_canonical_formats": _check_flag,
    "preselect_format_by_usage": _check_flag,
    "notifications": _check_mapping(_check_flag),
    "format_aliases": _check_mapping(_check_text),
    "default_formats": _check_mapping(_check_list(_check_text)),
    "output_restricted_formats": _check_list(_check_text),
    "conversion_exclusions": _check_list(_check_exclusion),
    "special_rules": _check_list(_check_special_rule),
    **{section: _check_rule_section for section in RULE_SECTIONS},
}


def validate_settings(settings: object) -> List[SettingsIssue]:
    """Find the entries of a settings document that the application cannot use.

    Args:
        settings: Parsed content of a settings file.

    Returns:
        List[SettingsIssue]: One issue per offending value, empty when valid.
    """
    if not isinstance(settings, dict):
        return [SettingsIssue((), "must be a JSON object")]

    issues: Issues = []
    for key, check in TOP_LEVEL_CHECKS.items():
        if key in settings:
            check(settings[key], (key,), issues)

    return issues


def _prune(node: object, path: SettingsPath, dead_paths: Set[SettingsPath]) -> object:
    """Copy a JSON value without the entries located at ``dead_paths``.

    Args:
        node: Value to copy.
        path: Where the value sits in the document.
        dead_paths: Locations to leave out.

    Returns:
        object: Copy of the value.
    """
    if isinstance(node, dict):
        return {
            key: _prune(value, path + (key,), dead_paths)
            for key, value in node.items()
            if path + (key,) not in dead_paths
        }

    if isinstance(node, list):
        return [
            _prune(item, path + (index,), dead_paths)
            for index, item in enumerate(node)
            if path + (index,) not in dead_paths
        ]

    return node


def remove_invalid_entries(
    settings: Mapping[str, object], issues: List[SettingsIssue]
) -> Dict[str, object]:
    """Copy a settings document without the values named by ``issues``.

    Args:
        settings: Parsed content of a settings file.
        issues: Problems returned by :func:`validate_settings` for that document.

    Returns:
        Dict[str, object]: The document with every offending value left out.
    """
    dead_paths = {issue.path for issue in issues}
    if () in dead_paths:
        return {}

    pruned = _prune(settings, (), dead_paths)

    return pruned if isinstance(pruned, dict) else {}
