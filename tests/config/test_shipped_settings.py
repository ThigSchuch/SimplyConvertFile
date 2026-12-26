"""Data-driven validation of the shipped ``settings.json`` and ``user_settings.json``."""

import json
import re
import shlex
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Set, Tuple

import pytest

from simplyconvertfile.config import ConverterType, SettingsManager, format_config
from simplyconvertfile.config import settings as settings_module
from simplyconvertfile.config import settings_manager
from simplyconvertfile.converters.helpers.commands import CommandParser
from simplyconvertfile.converters.helpers.sanitizer import CommandSanitizer
from simplyconvertfile.utils.dependencies import PACKAGE_NAMES

CONFIG_DIRECTORY = Path(settings_module.__file__).parent
SHIPPED: Dict[str, Any] = json.loads(
    (CONFIG_DIRECTORY / "settings.json").read_text(encoding="utf-8")
)
PACKAGED_USER: Dict[str, Any] = json.loads(
    (CONFIG_DIRECTORY / "user_settings.json").read_text(encoding="utf-8")
)

GROUP_CONVERTER_TYPES: Dict[str, str] = {
    group_name: group.default_converter.value
    for group_name, group in format_config._format_groups.items()
}
KNOWN_FORMATS: Dict[str, str] = {
    format_name: group_name
    for group_name, group in format_config._format_groups.items()
    for format_name in group.formats
}

RULE_SECTIONS: List[str] = [
    f"{member.value}_rules"
    for member in ConverterType
    if member is not ConverterType.SPECIAL
]

ALLOWED_PLACEHOLDERS = {
    "input",
    "input_name",
    "input_stem",
    "output",
    "output_dir",
    "temp_file",
    "temp_dir",
    "format",
}
PLACEHOLDER_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
SYSTEM_TOOLS = {"cd", "mv", "cp", "cat", "test", "python3"}

PLAIN_PATHS = (Path("/home/user/input.src"), Path("/home/user/out/result.dst"))
AWKWARD_PATHS = (
    Path("/home/user/My Files/it's a (draft) & more [v2] 100% $5 café.src"),
    Path("/home/user/out dir/it's done (1).dst"),
)
TEMP_DIRECTORY = Path("/tmp/convert_file_abc123")
TEMP_FILE = Path("/tmp/convert_file_abc123.tmp")

Template = Any


class TemplateCase(NamedTuple):
    """A command template of the shipped settings with a readable label."""

    label: str
    template: Template


def special_rule_entries() -> List[Dict[str, Any]]:
    """Return every shipped special rule that is not a section marker.

    Returns:
        List[Dict[str, Any]]: Rule dictionaries in file order.
    """
    return [
        entry
        for entry in SHIPPED.get("special_rules", [])
        if isinstance(entry, dict) and "_COMMENT_" not in entry
    ]


def collect_templates() -> List[TemplateCase]:
    """Gather every command template: section defaults, targets and special rules.

    Returns:
        List[TemplateCase]: Labelled templates in file order.
    """
    cases = []
    for section in RULE_SECTIONS:
        rules = SHIPPED.get(section, {})
        if "default" in rules:
            cases.append(TemplateCase(f"{section}.default", rules["default"]))
        for target, template in rules.get("by_target", {}).items():
            cases.append(TemplateCase(f"{section}.by_target.{target}", template))
    for rule in special_rule_entries():
        label = f"special.{rule.get('from')}->{rule.get('to')}"
        cases.append(TemplateCase(label, rule.get("command")))
    return cases


SPECIAL_RULES = special_rule_entries()
TEMPLATES = collect_templates()
TEMPLATE_CASES = [pytest.param(case.label, case.template, id=case.label) for case in TEMPLATES]
SPECIAL_RULE_CASES = [
    pytest.param(rule, id=f"{rule.get('from')}->{rule.get('to')}")
    for rule in SPECIAL_RULES
]
BY_TARGET_CASES = [
    pytest.param(section, target, id=f"{section}-{target}")
    for section in RULE_SECTIONS
    for target in SHIPPED.get(section, {}).get("by_target", {})
]


def steps_of(template: Template) -> List[str]:
    """Return the string steps of a template; a plain string is a single step.

    Args:
        template: A string, or a list of strings.

    Returns:
        List[str]: The steps that are strings.
    """
    steps = template if isinstance(template, list) else [template]
    return [step for step in steps if isinstance(step, str)]


def format_step(step: str, awkward: bool = False) -> str:
    """Format one step the way the command builder does.

    Args:
        step: Command step with placeholders.
        awkward: Use paths with spaces, quotes and shell-looking characters.

    Returns:
        str: The formatted command string.
    """
    input_file, output_file = AWKWARD_PATHS if awkward else PLAIN_PATHS
    return CommandParser.format_template(
        step,
        input_file=input_file,
        output_file=output_file,
        temp_file=TEMP_FILE,
        temp_dir=TEMP_DIRECTORY,
    )


def tools_in(formatted_step: str) -> List[str]:
    """Return the executables a formatted step starts, pipeline stages included.

    Args:
        formatted_step: Command string without placeholders.

    Returns:
        List[str]: First word of the step and of every stage after a pipe.
    """
    tools = []
    expect_tool = True
    for token in shlex.split(formatted_step):
        if expect_tool:
            tools.append(token)
            expect_tool = False
        if token == "|":
            expect_tool = True
    return tools


def collect_tools() -> Set[str]:
    """Return every executable that any shipped template starts.

    Returns:
        Set[str]: Executable names.
    """
    tools: Set[str] = set()
    for case in TEMPLATES:
        for step in steps_of(case.template):
            try:
                tools.update(tools_in(format_step(step)))
            except ValueError:
                continue
    return tools


def is_valid_template(template: Template) -> bool:
    """Check that a template is a non-empty string or a list of such strings.

    Args:
        template: Value read from the settings.

    Returns:
        bool: ``True`` when the template can be executed.
    """
    if isinstance(template, str):
        return bool(template.strip())
    return (
        isinstance(template, list)
        and bool(template)
        and all(isinstance(step, str) and step.strip() for step in template)
    )


def joined(template: Template) -> str:
    """Join the steps of a template the way the command builder does.

    Args:
        template: A string, or a list of strings.

    Returns:
        str: The steps joined with ``" && "``.
    """
    return " && ".join(steps_of(template))


class TestFileStructure:
    """Top-level shape of the shipped files."""

    def test_settings_file_is_a_json_object(self) -> None:
        """The shipped file parses to a dictionary."""
        assert isinstance(SHIPPED, dict)

    @pytest.mark.parametrize("file_name", ["settings.json", "user_settings.json"])
    def test_files_have_no_duplicate_keys(self, file_name: str) -> None:
        """Duplicate keys would silently drop one of the values."""
        duplicates: List[str] = []

        def reject_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
            """Record keys that appear twice inside one object."""
            counts = Counter(key for key, _ in pairs)
            duplicates.extend(key for key, count in counts.items() if count > 1)
            return dict(pairs)

        json.loads(
            (CONFIG_DIRECTORY / file_name).read_text(encoding="utf-8"),
            object_pairs_hook=reject_duplicates,
        )

        assert duplicates == []

    def test_version_is_a_dotted_number(self) -> None:
        """Versions are compared as numbers, so they must look like numbers."""
        assert re.fullmatch(r"\d+(\.\d+)+", SHIPPED["version"])

    @pytest.mark.parametrize(
        ("key", "expected_type"),
        [
            ("version", str),
            ("auto_update_settings", bool),
            ("settings_check_interval_days", int),
            ("directory_creation_threshold", int),
            ("output_directory_name", str),
            ("temporary", dict),
            ("allow_dangerous_commands", bool),
            ("use_canonical_formats", bool),
            ("notifications", dict),
            ("format_aliases", dict),
            ("preselect_format_by_usage", bool),
            ("default_formats", dict),
            ("output_restricted_formats", list),
            ("conversion_exclusions", list),
            ("special_rules", list),
        ],
    )
    def test_setting_has_the_expected_type(
        self, key: str, expected_type: type
    ) -> None:
        """Every documented setting exists with the right JSON type."""
        assert key in SHIPPED
        assert type(SHIPPED[key]) is expected_type

    def test_dangerous_commands_are_blocked_by_default(self) -> None:
        """The security gate is on unless the user opts out."""
        assert SHIPPED["allow_dangerous_commands"] is False

    def test_automatic_settings_updates_are_on_by_default(self) -> None:
        """The remote check is opt-out, as documented."""
        assert SHIPPED["auto_update_settings"] is True

    @pytest.mark.parametrize(
        "key", ["settings_check_interval_days", "directory_creation_threshold"]
    )
    def test_counters_are_positive(self, key: str) -> None:
        """Zero or negative counters make no sense."""
        assert SHIPPED[key] > 0

    def test_output_directory_name_is_a_plain_folder_name(self) -> None:
        """The name is appended to a path, so it must not contain separators."""
        name = SHIPPED["output_directory_name"]

        assert name.strip()
        assert "/" not in name
        assert name not in {".", ".."}

    def test_temporary_section_is_complete(self) -> None:
        """Directory, prefixes and suffix are all defined."""
        temporary = SHIPPED["temporary"]

        assert set(temporary) == {
            "directory",
            "directory_prefix",
            "file_prefix",
            "file_suffix",
        }
        assert Path(temporary["directory"]).is_absolute()
        assert temporary["directory_prefix"]
        assert temporary["file_prefix"]
        assert temporary["file_suffix"].startswith(".")

    def test_notification_flags_are_booleans(self) -> None:
        """``enabled`` plus ``on_*`` switches, all true or false."""
        notifications = SHIPPED["notifications"]

        assert "enabled" in notifications
        assert all(isinstance(value, bool) for value in notifications.values())
        assert all(
            key == "enabled" or key.startswith("on_") for key in notifications
        )

    def test_rule_sections_match_the_converter_types(self) -> None:
        """Every converter type has a section and every section a type."""
        sections = {
            key
            for key in SHIPPED
            if key.endswith("_rules") and key != "special_rules"
        }

        assert sections == set(RULE_SECTIONS)

    def test_conversion_exclusions_are_complete_pairs(self) -> None:
        """Each exclusion names both formats."""
        for exclusion in SHIPPED["conversion_exclusions"]:
            assert exclusion.get("from")
            assert exclusion.get("to")


class TestRuleSections:
    """The ``<type>_rules`` sections."""

    @pytest.mark.parametrize("section", RULE_SECTIONS)
    def test_section_has_a_default_and_by_target(self, section: str) -> None:
        """Both keys are required."""
        assert section in SHIPPED
        assert set(SHIPPED[section]) == {"default", "by_target"}
        assert isinstance(SHIPPED[section]["by_target"], dict)

    @pytest.mark.parametrize("section", RULE_SECTIONS)
    def test_by_target_keys_are_uppercase(self, section: str) -> None:
        """Lookups upper-case the target, so lower-case keys could never match."""
        targets = SHIPPED[section]["by_target"]

        assert all(target == target.upper() for target in targets)

    @pytest.mark.parametrize(("section", "target"), BY_TARGET_CASES)
    def test_by_target_key_is_a_format_of_a_matching_group(
        self, section: str, target: str
    ) -> None:
        """A target template must belong to a format its converter can produce."""
        converter_type = section.removesuffix("_rules")
        group_name = KNOWN_FORMATS.get(target)

        assert group_name is not None, f"{target} is not a format of any group"
        assert GROUP_CONVERTER_TYPES[group_name] == converter_type


class TestFormatSettings:
    """Default formats, aliases and output restrictions."""

    @pytest.mark.parametrize("group_name", list(SHIPPED.get("default_formats", {})))
    def test_default_formats_key_is_a_real_group(self, group_name: str) -> None:
        """Stale group names have no effect and only confuse users."""
        assert group_name in GROUP_CONVERTER_TYPES

    @pytest.mark.parametrize("group_name", sorted(GROUP_CONVERTER_TYPES))
    def test_every_group_has_default_formats(self, group_name: str) -> None:
        """Each group needs a configured preselection."""
        assert SHIPPED["default_formats"].get(group_name)

    @pytest.mark.parametrize(
        "group_name",
        [name for name in SHIPPED.get("default_formats", {}) if name in KNOWN_FORMATS.values()],
    )
    def test_default_formats_are_clean_lists(self, group_name: str) -> None:
        """Upper-case, unique and not empty."""
        formats = SHIPPED["default_formats"][group_name]

        assert formats
        assert all(name == name.upper() for name in formats)
        assert len(formats) == len(set(formats))

    @pytest.mark.parametrize(
        ("group_name", "format_name"),
        [
            pytest.param(group_name, format_name, id=f"{group_name}-{format_name}")
            for group_name, formats in SHIPPED.get("default_formats", {}).items()
            if group_name in GROUP_CONVERTER_TYPES
            for format_name in formats
        ],
    )
    def test_default_format_belongs_to_its_group(
        self, group_name: str, format_name: str
    ) -> None:
        """A group never suggests a format outside itself."""
        assert KNOWN_FORMATS.get(format_name) == group_name

    @pytest.mark.parametrize(
        ("alias", "canonical"),
        [
            pytest.param(alias, canonical, id=f"{alias}-to-{canonical}")
            for alias, canonical in SHIPPED.get("format_aliases", {}).items()
        ],
    )
    def test_alias_target_is_a_real_format_of_the_same_group(
        self, alias: str, canonical: str
    ) -> None:
        """An alias resolves to a supported format in its own group."""
        assert canonical in KNOWN_FORMATS
        assert KNOWN_FORMATS.get(alias) in (None, KNOWN_FORMATS[canonical])

    @pytest.mark.parametrize("alias", list(SHIPPED.get("format_aliases", {})))
    def test_alias_is_itself_a_supported_format(self, alias: str) -> None:
        """An alias nobody can select or open is dead configuration."""
        assert alias in KNOWN_FORMATS

    def test_aliases_do_not_chain(self) -> None:
        """Resolution is a single step, so a target must not be an alias."""
        aliases = SHIPPED["format_aliases"]

        assert not set(aliases.values()) & set(aliases)

    def test_aliases_are_uppercase(self) -> None:
        """Lookups upper-case the format before resolving it."""
        aliases = SHIPPED["format_aliases"]

        assert all(alias == alias.upper() for alias in aliases)
        assert all(canonical == canonical.upper() for canonical in aliases.values())

    def test_output_restricted_formats_are_uppercase_and_unique(self) -> None:
        """Entries are compared in upper case and listed once."""
        restricted = SHIPPED["output_restricted_formats"]

        assert all(name == name.upper() for name in restricted)
        assert len(restricted) == len(set(restricted))


class TestSpecialRules:
    """The ``special_rules`` list."""

    def test_entries_are_section_markers_or_complete_rules(self) -> None:
        """Markers hold only ``_COMMENT_``; rules only the known keys."""
        offenders = []
        for entry in SHIPPED["special_rules"]:
            if "_COMMENT_" in entry:
                valid = set(entry) == {"_COMMENT_"} and entry["_COMMENT_"].strip()
            else:
                valid = {"from", "to", "command"} <= set(entry) <= {
                    "from",
                    "to",
                    "command",
                    "temp_file_suffix",
                }
            if not valid:
                offenders.append(entry)

        assert offenders == []

    @pytest.mark.parametrize("rule", SPECIAL_RULE_CASES)
    def test_rule_has_source_target_and_command(self, rule: Dict[str, Any]) -> None:
        """All three fields are present and non-empty."""
        assert isinstance(rule.get("from"), str) and rule["from"].strip()
        assert isinstance(rule.get("to"), str) and rule["to"].strip()
        assert is_valid_template(rule.get("command"))

    @pytest.mark.parametrize("rule", SPECIAL_RULE_CASES)
    def test_rule_formats_are_uppercase_known_and_different(
        self, rule: Dict[str, Any]
    ) -> None:
        """Both formats belong to a group; converting a format to itself is pointless."""
        assert rule["from"] == rule["from"].upper()
        assert rule["to"] == rule["to"].upper()
        assert rule["from"] in KNOWN_FORMATS
        assert rule["to"] in KNOWN_FORMATS
        assert rule["from"] != rule["to"]

    def test_no_pair_is_defined_twice(self) -> None:
        """Only the first rule of a pair is ever used, so a repeat is dead weight."""
        pairs = Counter((rule["from"], rule["to"]) for rule in SPECIAL_RULES)

        assert [pair for pair, count in pairs.items() if count > 1] == []

    @pytest.mark.parametrize("rule", SPECIAL_RULE_CASES)
    def test_rule_target_is_offered_in_the_format_menu(
        self, rule: Dict[str, Any]
    ) -> None:
        """A rule that never shows up in the menu cannot be used."""
        restricted = settings_manager.get_output_restricted_formats()
        offered = format_config.get_available_formats(rule["from"])

        if rule["to"] in restricted:
            assert rule["to"] in offered
        else:
            assert rule["to"] in offered

    @pytest.mark.parametrize(
        "rule",
        [
            pytest.param(rule, id=f"{rule['from']}->{rule['to']}")
            for rule in SPECIAL_RULES
            if "temp_file_suffix" in rule
        ],
    )
    def test_temp_file_suffix_is_an_extension_used_by_the_command(
        self, rule: Dict[str, Any]
    ) -> None:
        """The suffix starts with a dot and only makes sense with ``{temp_file}``."""
        suffix = rule["temp_file_suffix"]

        assert isinstance(suffix, str)
        assert suffix.startswith(".") and len(suffix) > 1
        assert "{temp_file}" in joined(rule["command"])

    @pytest.mark.parametrize(
        "rule",
        [
            pytest.param(rule, id=f"{rule['from']}->{rule['to']}")
            for rule in SPECIAL_RULES
            if "temp_file_suffix" in rule
        ],
    )
    def test_command_does_not_append_the_declared_suffix_again(
        self, rule: Dict[str, Any]
    ) -> None:
        """``{temp_file}`` already ends in the suffix; adding it again leaks a file."""
        doubled = "{temp_file}" + rule["temp_file_suffix"]

        assert doubled not in joined(rule["command"])

    @pytest.mark.parametrize(
        "rule",
        [
            pytest.param(rule, id=f"{rule['from']}->{rule['to']}")
            for rule in SPECIAL_RULES
            if "{temp_file}" in joined(rule.get("command"))
        ],
    )
    def test_rule_using_a_temp_file_declares_its_extension(
        self, rule: Dict[str, Any]
    ) -> None:
        """Tools such as ebook-convert and pandoc pick the format from the extension."""
        assert "temp_file_suffix" in rule


class TestTemplates:
    """Every command template: sections, targets and special rules."""

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    def test_template_is_well_formed_and_reads_input_and_writes_output(
        self, label: str, template: Template
    ) -> None:
        """A template is a non-empty string or step list using ``{input}``/``{output}``."""
        assert is_valid_template(template)
        assert "{input}" in joined(template)
        assert "{output}" in joined(template)

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    def test_template_uses_only_known_placeholders(
        self, label: str, template: Template
    ) -> None:
        """Unknown ``{names}`` would reach the shell untouched."""
        used = set(PLACEHOLDER_PATTERN.findall(joined(template)))

        assert used <= ALLOWED_PLACEHOLDERS

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    def test_python_snippets_open_the_output_file_for_writing(
        self, label: str, template: Template
    ) -> None:
        """``open('{output}')`` alone would read a file that does not exist yet."""
        opening = re.compile(
            r"""open\(\s*(['"])\{output\}\1\s*(?:,\s*(['"])([^'"]*)\2)?"""
        )
        read_only = [
            match.group(0)
            for match in opening.finditer(joined(template))
            if not set(match.group(3) or "r") & set("wax+")
        ]

        assert read_only == []

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    def test_command_builder_resolves_every_placeholder(
        self, label: str, template: Template
    ) -> None:
        """After formatting no known placeholder may remain in the command."""
        for step in steps_of(template):
            remaining = set(PLACEHOLDER_PATTERN.findall(format_step(step)))

            assert not remaining & ALLOWED_PLACEHOLDERS, step

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    def test_formatted_steps_parse_and_keep_awkward_paths_in_one_piece(
        self, label: str, template: Template
    ) -> None:
        """Quotes balance, and quoted placeholders arrive as exactly one argument."""
        input_file, output_file = AWKWARD_PATHS
        paths = {
            "input": str(input_file),
            "output": str(output_file),
            "temp_dir": str(TEMP_DIRECTORY),
            "temp_file": str(TEMP_FILE),
        }
        for step in steps_of(template):
            tokens = shlex.split(format_step(step, awkward=True))
            for placeholder, path in paths.items():
                if re.search(rf"(?:^|\s)'\{{{placeholder}\}}'(?:\s|$)", step):
                    assert path in tokens, (placeholder, step)

    @pytest.mark.parametrize(("label", "template"), TEMPLATE_CASES)
    @pytest.mark.parametrize("awkward", [False, True], ids=["plain", "awkward"])
    def test_no_formatted_step_is_blocked_by_the_sanitizer(
        self, label: str, template: Template, awkward: bool
    ) -> None:
        """Shipped conversions must pass the security gate, alone and chained."""
        sanitizer = CommandSanitizer()
        steps = [format_step(step, awkward=awkward) for step in steps_of(template)]

        for step in steps:
            assert sanitizer.check_command(step) is None, step
        assert sanitizer.check_command(" && ".join(steps)) is None

    @pytest.mark.parametrize("tool", sorted(collect_tools() - SYSTEM_TOOLS))
    def test_tool_has_install_instructions(self, tool: str) -> None:
        """Users missing the tool must get a package to install, not a generic hint."""
        assert tool in PACKAGE_NAMES


class TestPackagedUserSettings:
    """The ``user_settings.json`` copied to new installations."""

    def test_file_is_a_json_object(self) -> None:
        """The packaged file parses to a dictionary."""
        assert isinstance(PACKAGED_USER, dict)

    @pytest.mark.parametrize("key", list(PACKAGED_USER.get("default_formats", {})))
    def test_default_formats_key_is_a_real_group(self, key: str) -> None:
        """Stale group names have no effect."""
        assert key in GROUP_CONVERTER_TYPES

    @pytest.mark.parametrize(
        ("group_name", "format_name"),
        [
            pytest.param(group_name, format_name, id=f"{group_name}-{format_name}")
            for group_name, formats in PACKAGED_USER.get("default_formats", {}).items()
            if group_name in GROUP_CONVERTER_TYPES
            for format_name in formats
        ],
    )
    def test_default_format_belongs_to_its_group(
        self, group_name: str, format_name: str
    ) -> None:
        """A group never suggests a format outside itself."""
        assert KNOWN_FORMATS.get(format_name) == group_name

    @pytest.mark.parametrize("key", list(PACKAGED_USER))
    def test_every_key_is_a_known_setting(self, key: str) -> None:
        """The packaged file only customises settings that exist."""
        assert key in SHIPPED

    def test_packaged_file_does_not_add_special_rules(self) -> None:
        """New installations start without custom conversions."""
        assert PACKAGED_USER.get("special_rules", []) == []

    def test_merging_the_packaged_file_leaves_the_system_settings_unchanged(
        self, manager: SettingsManager
    ) -> None:
        """A fresh installation behaves exactly like the shipped defaults."""
        assert manager._deep_merge_dicts(SHIPPED, PACKAGED_USER) == SHIPPED
