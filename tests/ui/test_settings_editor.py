"""Tests for the form that edits the user settings."""

import json
import stat
import subprocess
from types import ModuleType
from typing import Any, Dict, Iterator
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.ui.settings_editor import SettingsEditorDialog

THRESHOLD = ("directory_creation_threshold",)
IMAGE_FORMATS = ("default_formats", "IMAGE")


class _Input(MagicMock):
    """Stand-in for the inputs that keeps the value given to it."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start empty."""
        super().__init__()
        self.value: Any = ""

    def _get_child_mock(self, **kwargs: Any) -> MagicMock:
        """Keep child mocks plain."""
        return MagicMock(**kwargs)

    def set_text(self, value: Any, *args: Any) -> None:
        """Store a value."""
        self.value = value

    set_active = set_value = set_text

    def get_text(self, *args: Any) -> Any:
        """Return the stored value."""
        return self.value

    get_active = get_value_as_int = get_text


def _text_view() -> MagicMock:
    """Return a text view whose buffer keeps its text."""
    text_view = MagicMock()
    text_view.get_buffer.return_value = _Input()
    return text_view


@pytest.fixture(autouse=True)
def _stateful_inputs(monkeypatch: pytest.MonkeyPatch, fake_gtk: ModuleType) -> None:
    """Make the fake inputs remember their values."""
    for name in ("CheckButton", "Entry"):
        monkeypatch.setattr(fake_gtk, name, _Input)
    monkeypatch.setattr(fake_gtk, "TextView", _text_view)
    spin_button = MagicMock()
    spin_button.new_with_range = _Input
    monkeypatch.setattr(fake_gtk, "SpinButton", spin_button)


@pytest.fixture(autouse=True)
def _restored_user_file(context: AppContext) -> Iterator[None]:
    """Leave the settings shared by the session as they were."""
    settings_file = context.settings.user_config_file
    previous_content = settings_file.read_text() if settings_file.exists() else "{}"

    yield

    settings_file.write_text(previous_content)
    context.settings.load_settings(force_reload=True)
    context.formats.reload()


def _editor(context: AppContext) -> SettingsEditorDialog:
    """Build the editor on the fake GTK."""
    return SettingsEditorDialog(context, MagicMock())


def _write_user_file(context: AppContext, document: Dict[str, object]) -> None:
    """Replace the user settings and reload them."""
    context.settings.user_config_file.write_text(json.dumps(document))
    context.settings.load_settings(force_reload=True)


def _read_user_file(context: AppContext) -> Dict[str, object]:
    """Return the saved user settings."""
    return json.loads(context.settings.user_config_file.read_text())


def test_saving_without_changes_keeps_the_file_content(context: AppContext) -> None:
    """Shipped values are not copied into the user's file."""
    document = {"directory_creation_threshold": 2, "format_aliases": {"A": "B"}}
    _write_user_file(context, document)

    assert _editor(context).save()

    assert _read_user_file(context) == document


def test_changed_inputs_are_saved(context: AppContext) -> None:
    """Numbers and format lists are written with their types."""
    _write_user_file(context, {})
    editor = _editor(context)
    editor.numbers[THRESHOLD].set_value(9)
    editor.formats[IMAGE_FORMATS].set_text("webp, png")

    assert editor.save()

    assert _read_user_file(context) == {
        "directory_creation_threshold": 9,
        "default_formats": {"IMAGE": ["WEBP", "PNG"]},
    }


def test_rules_are_saved_and_applied(context: AppContext) -> None:
    """New rules work without restarting, and comments stay."""
    comment = {"_COMMENT_": "A"}
    _write_user_file(context, {"special_rules": [comment]})
    editor = _editor(context)
    editor._add_rule_row({"from": "JPG", "to": "ABC", "command": ["cp", "mv"]})

    assert editor.save()

    assert _read_user_file(context)["special_rules"] == [
        comment,
        {"from": "JPG", "to": "ABC", "command": ["cp", "mv"]},
    ]
    assert "ABC" in context.formats.get_available_formats("JPG")


def test_incomplete_rules_are_not_saved(context: AppContext) -> None:
    """The file is left as it was and the error is shown."""
    _write_user_file(context, {})
    editor = _editor(context)
    editor._add_rule_row({"from": "JPG"})

    assert not editor.save()

    assert _read_user_file(context) == {}
    editor.error_label.set_visible.assert_called_once_with(True)


def test_reset_restores_the_defaults_only_on_save(context: AppContext) -> None:
    """Custom rules go away and advanced settings stay."""
    document = {
        "directory_creation_threshold": 2,
        "format_aliases": {"A": "B"},
        "special_rules": [{"from": "A", "to": "B", "command": "cp"}],
    }
    _write_user_file(context, document)
    editor = _editor(context)

    editor.reset()

    editor.error_label.set_visible.assert_called_with(False)
    assert _read_user_file(context) == document
    assert editor.save()
    saved = _read_user_file(context)
    assert saved["directory_creation_threshold"] == 5
    assert saved["special_rules"] == []
    assert saved["format_aliases"] == {"A": "B"}


def test_a_broken_file_is_only_replaced_after_a_reset(
    context: AppContext, fake_gtk: ModuleType
) -> None:
    """Save is disabled while the file cannot be read."""
    context.settings.user_config_file.write_text("{")
    editor = _editor(context)

    editor.dialog.set_response_sensitive.assert_called_once_with(
        fake_gtk.ResponseType.OK, False
    )


def test_run_resets_and_stays_open_until_cancelled(
    context: AppContext, fake_gtk: ModuleType
) -> None:
    """Reset does not close the dialog."""
    editor = _editor(context)
    responses = [fake_gtk.ResponseType.APPLY, fake_gtk.ResponseType.CANCEL]
    editor.dialog.run = MagicMock(side_effect=responses)
    editor.reset = MagicMock()

    editor.run()

    editor.reset.assert_called_once_with()
    assert editor.dialog.destroy_calls == 1


class _RangedInput(_Input):
    """Spin button stand-in that keeps its value inside a range, like GTK."""

    def __init__(self, minimum: int, maximum: int, step: int) -> None:
        """Remember the range."""
        super().__init__()
        self.minimum = minimum
        self.maximum = maximum

    def set_value(self, value: int) -> None:
        """Store the value, clamped to the range."""
        self.value = min(max(value, self.minimum), self.maximum)


def test_changes_made_to_the_file_are_shown_and_kept(context: AppContext) -> None:
    """A file edited outside the application is not overwritten with old values."""
    loaded_threshold, edited_threshold = 2, 10
    _write_user_file(context, {"directory_creation_threshold": loaded_threshold})
    edited = {"directory_creation_threshold": edited_threshold}
    context.settings.user_config_file.write_text(json.dumps(edited))

    editor = _editor(context)

    assert editor.numbers[THRESHOLD].get_value_as_int() == edited_threshold
    assert editor.save()
    assert _read_user_file(context) == edited


def test_a_command_written_over_two_lines_stays_one_command(
    context: AppContext,
) -> None:
    """A rule that was not edited is saved as it was."""
    rule = {"from": "JPG", "to": "ABC", "command": "cp {input}\n{output}"}
    _write_user_file(context, {"special_rules": [rule]})

    assert _editor(context).save()

    assert _read_user_file(context) == {"special_rules": [rule]}


def test_a_command_with_an_unclosed_quote_is_not_saved(context: AppContext) -> None:
    """A command that can never run is reported instead of saved."""
    _write_user_file(context, {})
    editor = _editor(context)
    editor._add_rule_row({"from": "JPG", "to": "ABC", "command": "cp '{input}"})

    assert not editor.save()


def test_a_file_that_is_not_an_object_is_not_replaced(
    context: AppContext, fake_gtk: ModuleType
) -> None:
    """Save is disabled when the file holds something else than settings."""
    context.settings.user_config_file.write_text("[1]")

    editor = _editor(context)

    editor.dialog.set_response_sensitive.assert_called_once_with(
        fake_gtk.ResponseType.OK, False
    )


def test_numbers_above_the_input_limit_are_kept(
    context: AppContext, fake_gtk: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saving without changes does not lower a large value."""
    monkeypatch.setattr(fake_gtk.SpinButton, "new_with_range", _RangedInput)
    large_threshold = 100_000
    document = {"directory_creation_threshold": large_threshold}
    _write_user_file(context, document)

    assert _editor(context).save()

    assert _read_user_file(context) == document


def test_a_null_flag_is_shown_off(context: AppContext) -> None:
    """The form agrees with the application, which reads null as off."""
    _write_user_file(context, {"auto_update_settings": None})
    assert not context.settings.get("auto_update_settings", True)

    editor = _editor(context)

    assert not editor.flags[("auto_update_settings",)].get_active()


def test_saving_without_changes_keeps_the_default_formats(
    context: AppContext,
) -> None:
    """The shipped formats are not copied into the user's list."""
    document = {"default_formats": {"IMAGE": ["GIF"]}}
    _write_user_file(context, document)

    assert _editor(context).save()

    assert _read_user_file(context) == document


def test_format_groups_written_in_lower_case_are_edited(context: AppContext) -> None:
    """A change in the form applies even if the file spells the group in lower case."""
    _write_user_file(context, {"default_formats": {"image": ["GIF"]}})
    editor = _editor(context)
    editor.formats[IMAGE_FORMATS].set_text("PNG")

    assert editor.save()

    assert context.settings.get_default_formats("IMAGE")[0] == "PNG"


def test_saving_keeps_the_file_permissions(context: AppContext) -> None:
    """A settings file that only its owner can read stays that way."""
    owner_only_mode = 0o600
    _write_user_file(context, {})
    settings_file = context.settings.user_config_file
    settings_file.chmod(owner_only_mode)

    assert _editor(context).save()

    assert stat.S_IMODE(settings_file.stat().st_mode) == owner_only_mode


@pytest.fixture
def desktop_alert(context: AppContext, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Record the alerts instead of showing them, starting from a good file."""
    _write_user_file(context, {})
    started_process = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", started_process)
    return started_process


@pytest.mark.usefixtures("desktop_alert")
def test_reset_removes_entries_that_have_no_input(context: AppContext) -> None:
    """A bad entry the form cannot show does not block saving for good."""
    _write_user_file(context, {"format_aliases": "A"})
    editor = _editor(context)
    assert not editor.save()

    editor.reset()

    assert editor.save()
    assert "format_aliases" not in _read_user_file(context)


def test_comments_keep_their_place_between_rules(context: AppContext) -> None:
    """Section comments still label the rules below them after a save."""
    first_comment, second_comment = {"_COMMENT_": "A"}, {"_COMMENT_": "B"}
    first_rule = {"from": "JPG", "to": "ABC", "command": "cp"}
    second_rule = {"from": "PNG", "to": "ABC", "command": "cp"}
    rules = [first_comment, first_rule, second_comment, second_rule]
    _write_user_file(context, {"special_rules": rules})
    editor = _editor(context)
    editor._remove_rule_row(editor.rule_rows[0])

    assert editor.save()

    saved_rules = _read_user_file(context)["special_rules"]
    assert saved_rules == [first_comment, second_comment, second_rule]


@pytest.mark.usefixtures("desktop_alert")
@pytest.mark.parametrize(
    "document",
    [{"directory_creation_threshold": "A"}, {"notifications": "A"}],
    ids=["value", "section"],
)
def test_an_unusable_entry_is_left_out_on_save(
    context: AppContext, document: Dict[str, object]
) -> None:
    """Saving drops what was ignored and copies no shipped value."""
    _write_user_file(context, document)

    assert _editor(context).save()

    assert _read_user_file(context) == {}


def test_opening_the_form_does_not_repeat_the_alert(
    context: AppContext, desktop_alert: MagicMock
) -> None:
    """A bad file reported when it was read is not reported again."""
    _write_user_file(context, {"format_aliases": "A"})

    _editor(context)

    desktop_alert.assert_called_once()


def test_an_edited_rule_is_saved_with_its_changes(context: AppContext) -> None:
    """Changed inputs replace the values the rule had."""
    rule = {"from": "JPG", "to": "ABC", "command": "cp", "temp_file_suffix": ".d"}
    _write_user_file(context, {"special_rules": [rule]})
    editor = _editor(context)
    editor.rule_rows[0].target_entry.set_text("ABD")
    editor.rule_rows[0].suffix_entry.set_text("")

    assert editor.save()

    assert _read_user_file(context)["special_rules"] == [
        {"from": "JPG", "to": "ABD", "command": "cp"}
    ]


def test_a_file_that_cannot_be_decoded_is_not_replaced(
    context: AppContext, fake_gtk: ModuleType
) -> None:
    """Save is disabled when the file cannot be read as text."""
    context.settings.user_config_file.write_bytes(b"\xff")

    editor = _editor(context)

    editor.dialog.set_response_sensitive.assert_called_once_with(
        fake_gtk.ResponseType.OK, False
    )
