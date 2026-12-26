"""Tests for the structural validation of settings documents."""

import copy
from typing import Any, Dict, List

import pytest

from simplyconvertfile.config.schema import (
    RULE_SECTIONS,
    SettingsIssue,
    format_path,
    remove_invalid_entries,
    validate_settings,
)


def paths_of(issues: List[SettingsIssue]) -> List[tuple]:
    """Return the location of every issue.

    Args:
        issues: Issues returned by the validator.

    Returns:
        List[tuple]: One path per issue, in the order found.
    """
    return [issue.path for issue in issues]


VALID_RULE = {"from": "A", "to": "B", "command": "tool '{input}' '{output}'"}


class TestFormatPath:
    """``format_path`` writes locations the way they are typed in JSON."""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            pytest.param((), "settings", id="document"),
            pytest.param(("version",), "version", id="key"),
            pytest.param(
                ("notifications", "enabled"), "notifications.enabled", id="nested"
            ),
            pytest.param(("special_rules", 3), "special_rules[3]", id="list-item"),
            pytest.param(
                ("image_rules", "by_target", "A"), "image_rules.by_target.A", id="deep"
            ),
            pytest.param(
                ("special_rules", 3, "command"),
                "special_rules[3].command",
                id="item-key",
            ),
        ],
    )
    def test_path_text(self, path: tuple, expected: str) -> None:
        """Keys are dotted and list positions are bracketed."""
        assert format_path(path) == expected

    def test_issue_text_names_location_and_problem(self) -> None:
        """``str(issue)`` reads ``location: problem``."""
        issue = SettingsIssue(("special_rules", 1), "is missing 'to'")

        assert str(issue) == "special_rules[1]: is missing 'to'"


class TestValidDocuments:
    """Documents that must pass untouched."""

    def test_shipped_settings_are_valid(self, shipped_settings: Dict[str, Any]) -> None:
        """The file the application ships has no invalid entry."""
        assert validate_settings(shipped_settings) == []

    def test_empty_document_is_valid(self) -> None:
        """Every key is optional."""
        assert validate_settings({}) == []

    def test_unknown_keys_are_kept_and_ignored(self) -> None:
        """Newer files may add keys that this version does not know."""
        assert validate_settings({"brand_new_key": [1, {"A": None}]}) == []

    def test_warning_and_comment_keys_are_ignored(self) -> None:
        """``_WARNING_`` style keys are free text."""
        assert validate_settings({"_WARNING_": 5, "_COMMENT_": []}) == []

    def test_every_rule_section_is_known(self) -> None:
        """One section per converter type, the special rules excluded."""
        assert set(RULE_SECTIONS) == {
            "image_rules",
            "video_rules",
            "audio_rules",
            "office_rules",
            "spreadsheet_rules",
            "presentation_rules",
            "markup_rules",
            "data_rules",
            "archive_rules",
        }


class TestRoot:
    """The document itself must be an object."""

    @pytest.mark.parametrize(
        "document",
        [[], [1], 0, 5, "", "text", None, True, False],
        ids=[
            "empty-list",
            "list",
            "zero",
            "number",
            "empty-string",
            "string",
            "null",
            "true",
            "false",
        ],
    )
    def test_anything_but_an_object_is_rejected(self, document: Any) -> None:
        """The issue is reported on the document and the whole thing is dropped."""
        issues = validate_settings(document)

        assert paths_of(issues) == [()]
        assert remove_invalid_entries({}, issues) == {}


class TestScalarSettings:
    """Single-value settings."""

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            pytest.param("version", "", id="version-empty"),
            pytest.param("version", 2, id="version-number"),
            pytest.param("allow_dangerous_commands", "false", id="dangerous-string"),
            pytest.param("allow_dangerous_commands", 1, id="dangerous-number"),
            pytest.param("allow_dangerous_commands", None, id="dangerous-null"),
            pytest.param("use_canonical_formats", "yes", id="canonical-string"),
            pytest.param("preselect_format_by_usage", 0, id="preselect-number"),
            pytest.param("auto_update_settings", "no", id="auto-update-string"),
            pytest.param("auto_update_settings", [], id="auto-update-list"),
            pytest.param("settings_check_interval_days", -1, id="interval-negative"),
            pytest.param("settings_check_interval_days", "7", id="interval-string"),
            pytest.param("settings_check_interval_days", 1.5, id="interval-float"),
            pytest.param("settings_check_interval_days", True, id="interval-boolean"),
            pytest.param("directory_creation_threshold", -1, id="threshold-negative"),
            pytest.param("directory_creation_threshold", "5", id="threshold-string"),
            pytest.param("directory_creation_threshold", False, id="threshold-boolean"),
            pytest.param("output_directory_name", "", id="folder-empty"),
            pytest.param("output_directory_name", "  ", id="folder-blank"),
            pytest.param("output_directory_name", "a/b", id="folder-path"),
            pytest.param("output_directory_name", "/tmp", id="folder-absolute"),
            pytest.param("output_directory_name", "..", id="folder-parent"),
            pytest.param("output_directory_name", ".", id="folder-current"),
            pytest.param("output_directory_name", 5, id="folder-number"),
        ],
    )
    def test_invalid_value_is_reported_on_its_key(self, key: str, value: Any) -> None:
        """Wrong type or out-of-range values are found."""
        assert paths_of(validate_settings({key: value})) == [(key,)]

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            pytest.param("allow_dangerous_commands", True, id="dangerous"),
            pytest.param("use_canonical_formats", False, id="canonical"),
            pytest.param("auto_update_settings", False, id="auto-update-false"),
            pytest.param("auto_update_settings", 0, id="auto-update-zero"),
            pytest.param("auto_update_settings", None, id="auto-update-null"),
            pytest.param("settings_check_interval_days", 0, id="interval-zero"),
            pytest.param("settings_check_interval_days", 30, id="interval-month"),
            pytest.param("directory_creation_threshold", 0, id="threshold-zero"),
            pytest.param(
                "output_directory_name", "converted files", id="folder-spaces"
            ),
        ],
    )
    def test_valid_value_is_accepted(self, key: str, value: Any) -> None:
        """Edge values that mean something are accepted."""
        assert validate_settings({key: value}) == []


class TestStructuredSettings:
    """Settings that hold objects or lists."""

    @pytest.mark.parametrize(
        ("document", "expected"),
        [
            pytest.param(
                {"temporary": "/tmp"}, [("temporary",)], id="temporary-string"
            ),
            pytest.param(
                {"temporary": {"directory": ""}},
                [("temporary", "directory")],
                id="temp-dir",
            ),
            pytest.param(
                {"temporary": {"file_suffix": 5}},
                [("temporary", "file_suffix")],
                id="temp-suffix",
            ),
            pytest.param({"notifications": []}, [("notifications",)], id="notify-list"),
            pytest.param(
                {"notifications": {"enabled": "yes", "on_success": True}},
                [("notifications", "enabled")],
                id="notify-value",
            ),
            pytest.param(
                {"format_aliases": ["A"]}, [("format_aliases",)], id="alias-list"
            ),
            pytest.param(
                {"format_aliases": {"A": "B", "C": 5}},
                [("format_aliases", "C")],
                id="alias-value",
            ),
            pytest.param(
                {"default_formats": {"A": "B"}},
                [("default_formats", "A")],
                id="default-string",
            ),
            pytest.param(
                {"default_formats": {"A": ["B", 5]}},
                [("default_formats", "A", 1)],
                id="default-item",
            ),
            pytest.param(
                {"output_restricted_formats": "A"},
                [("output_restricted_formats",)],
                id="restricted-string",
            ),
            pytest.param(
                {"output_restricted_formats": ["A", ""]},
                [("output_restricted_formats", 1)],
                id="restricted-item",
            ),
            pytest.param(
                {"conversion_exclusions": [{"from": "A", "to": "B"}, {"from": "A"}]},
                [("conversion_exclusions", 1)],
                id="exclusion-missing-to",
            ),
            pytest.param(
                {"conversion_exclusions": ["A"]},
                [("conversion_exclusions", 0)],
                id="exclusion-string",
            ),
        ],
    )
    def test_invalid_entry_is_reported_where_it_sits(
        self, document: Dict[str, Any], expected: List[tuple]
    ) -> None:
        """Only the offending value is reported, not its siblings."""
        assert paths_of(validate_settings(document)) == expected

    def test_valid_structures_are_accepted(self) -> None:
        """Objects and lists of the right shape pass."""
        document = {
            "temporary": {
                "directory": "/tmp",
                "directory_prefix": "",
                "file_prefix": "A_",
                "file_suffix": ".tmp",
            },
            "notifications": {"enabled": True, "on_success": False},
            "format_aliases": {"A": "B"},
            "default_formats": {"IMAGE": ["A", "B"]},
            "output_restricted_formats": ["A", "B"],
            "conversion_exclusions": [{"from": "A", "to": "B"}],
        }

        assert validate_settings(document) == []


class TestRuleSections:
    """``<type>_rules`` sections."""

    @pytest.mark.parametrize("section", RULE_SECTIONS)
    def test_section_must_be_an_object(self, section: str) -> None:
        """A list or string is not a rule section."""
        assert paths_of(validate_settings({section: ["x"]})) == [(section,)]

    @pytest.mark.parametrize(
        "template",
        [
            "tool '{input}' '{output}'",
            ["tool '{input}' '{temp_file}'", "tool '{temp_file}' '{output}'"],
        ],
        ids=["string", "list"],
    )
    def test_templates_may_be_text_or_a_list_of_text(self, template: Any) -> None:
        """Both forms are used by the shipped settings."""
        document = {"image_rules": {"by_target": {"A": template}, "default": template}}

        assert validate_settings(document) == []

    @pytest.mark.parametrize(
        "template",
        ["", "  ", [], [""], ["tool", 5], 5, None, {"A": "B"}],
        ids=[
            "empty",
            "blank",
            "empty-list",
            "blank-step",
            "number-step",
            "number",
            "null",
            "object",
        ],
    )
    def test_bad_target_template_is_reported_on_its_target(self, template: Any) -> None:
        """The path ends with the target format."""
        document = {"video_rules": {"by_target": {"A": "tool", "B": template}}}

        assert paths_of(validate_settings(document)) == [
            ("video_rules", "by_target", "B")
        ]

    def test_bad_default_template_is_reported_on_default(self) -> None:
        """The path ends with ``default``."""
        document = {"audio_rules": {"default": 5}}

        assert paths_of(validate_settings(document)) == [("audio_rules", "default")]

    def test_by_target_must_be_an_object(self) -> None:
        """A list of templates is not a target table."""
        document = {"audio_rules": {"by_target": ["tool"]}}

        assert paths_of(validate_settings(document)) == [("audio_rules", "by_target")]


class TestSpecialRules:
    """``special_rules`` entries."""

    def test_complete_rules_and_section_markers_are_valid(self) -> None:
        """Markers such as ``_COMMENT_`` label sections of the file."""
        document = {
            "special_rules": [
                {"_COMMENT_": "AUDIO"},
                VALID_RULE,
                {**VALID_RULE, "temp_file_suffix": ".png"},
                {**VALID_RULE, "command": ["tool A", "tool B"]},
            ]
        }

        assert validate_settings(document) == []

    @pytest.mark.parametrize(
        "entry",
        [
            {"to": "B", "command": "tool"},
            {"from": "A", "command": "tool"},
            {"from": "A", "to": "B"},
            {"from": "", "to": "B", "command": "tool"},
            {"from": "A", "to": 5, "command": "tool"},
            {"from": "A", "to": "B", "command": ""},
            {"from": "A", "to": "B", "command": []},
            {"from": "A", "to": "B", "command": 5},
            {**VALID_RULE, "temp_file_suffix": "png"},
            {**VALID_RULE, "temp_file_suffix": 5},
            {},
            "A",
            ["A", "B"],
            None,
        ],
        ids=[
            "no-from",
            "no-to",
            "no-command",
            "blank-from",
            "number-to",
            "blank-command",
            "empty-command-list",
            "number-command",
            "suffix-without-dot",
            "suffix-number",
            "empty-object",
            "string",
            "list",
            "null",
        ],
    )
    def test_broken_rule_is_reported_on_the_entry(self, entry: Any) -> None:
        """Every problem of a rule is reported on the rule so it can be dropped whole."""
        document = {"special_rules": [VALID_RULE, entry]}

        issues = validate_settings(document)

        assert issues
        assert set(paths_of(issues)) == {("special_rules", 1)}

    def test_special_rules_must_be_a_list(self) -> None:
        """An object is not a list of rules."""
        assert paths_of(validate_settings({"special_rules": VALID_RULE})) == [
            ("special_rules",)
        ]

    def test_every_problem_of_one_rule_is_listed(self) -> None:
        """A rule with several faults produces several messages."""
        issues = validate_settings({"special_rules": [{"from": "", "to": "B"}]})

        messages = [issue.message for issue in issues]

        assert len(messages) == 2
        assert any("'from'" in message for message in messages)
        assert any("'command'" in message for message in messages)


class TestRemoveInvalidEntries:
    """``remove_invalid_entries`` keeps everything that was found valid."""

    def test_valid_document_is_returned_unchanged_as_a_copy(self) -> None:
        """Nothing is dropped and the input is not shared."""
        document = {"directory_creation_threshold": 3, "special_rules": [VALID_RULE]}

        result = remove_invalid_entries(document, [])

        assert result == document
        assert result is not document
        assert result["special_rules"] is not document["special_rules"]

    def test_offending_keys_are_dropped_and_siblings_kept(self) -> None:
        """Only the invalid key goes; the rest of the section stays."""
        document = {
            "directory_creation_threshold": "many",
            "output_directory_name": "out",
            "notifications": {"enabled": "yes", "on_success": False},
        }

        result = remove_invalid_entries(document, validate_settings(document))

        assert result == {
            "output_directory_name": "out",
            "notifications": {"on_success": False},
        }

    def test_offending_list_items_are_dropped_and_order_kept(self) -> None:
        """Indexes stay correct even when several items are removed."""
        other = {**VALID_RULE, "to": "C"}
        document = {
            "special_rules": [{"from": "A"}, VALID_RULE, 5, other, {"to": "B"}],
        }

        result = remove_invalid_entries(document, validate_settings(document))

        assert result == {"special_rules": [VALID_RULE, other]}

    def test_input_is_not_modified(self) -> None:
        """Pruning works on a copy."""
        document = {"special_rules": [{"from": "A"}], "version": 3}
        snapshot = copy.deepcopy(document)

        remove_invalid_entries(document, validate_settings(document))

        assert document == snapshot
