"""Tests for the start window where files are collected."""

import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Iterator, List
from unittest.mock import MagicMock

import pytest

from simplyconvertfile import __version__
from simplyconvertfile.context import AppContext
from simplyconvertfile.main import _get_supported_extensions
from simplyconvertfile.ui import launcher as launcher_module
from simplyconvertfile.ui.launcher import LauncherWindow

EXTENSIONS = ["jpg", "tar.gz"]


@pytest.fixture
def pick_files() -> MagicMock:
    """Return a file picker that selects nothing."""
    return MagicMock(name="pick_files", return_value=None)


@pytest.fixture
def launcher(context: AppContext, pick_files: MagicMock) -> LauncherWindow:
    """Return a start window built on the fake GTK.

    Args:
        context: Application services.
        pick_files: Stand-in for the file picker.

    Returns:
        LauncherWindow: The window.
    """
    return LauncherWindow(context, EXTENSIONS, pick_files)


@pytest.fixture
def files(tmp_path: Path) -> List[str]:
    """Create two supported files and return their paths."""
    paths = [tmp_path / "A.JPG", tmp_path / "B.tar.gz"]
    for path in paths:
        path.touch()

    return [str(path) for path in paths]


def test_supported_files_are_listed_once(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """Upper case and compound extensions count, repeats do not."""
    launcher.add_files(files + files)

    assert list(launcher.rows) == files


def test_folders_and_unsupported_files_are_ignored(
    launcher: LauncherWindow, tmp_path: Path
) -> None:
    """Only existing files with a supported extension are listed."""
    unsupported = tmp_path / "C.exe"
    unsupported.touch()

    launcher.add_files([str(tmp_path), str(unsupported), str(tmp_path / "D.jpg")])

    assert launcher.rows == {}
    launcher.status_label.set_text.assert_called_with(
        "Folders and unsupported files ignored: 3"
    )


def test_removing_a_file_takes_it_off_the_list(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """The other files stay."""
    launcher.add_files(files)

    launcher.remove_file(files[0])

    assert list(launcher.rows) == files[1:]


def test_the_placeholder_is_shown_while_there_are_no_files(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """The list takes its place, and Convert works, once there is a file."""
    launcher.add_files(files[:1])
    launcher.file_area.set_visible_child.assert_called_with(launcher.scrolled_window)
    launcher.convert_button.set_sensitive.assert_called_with(True)

    launcher.remove_file(files[0])
    launcher.file_area.set_visible_child.assert_called_with(launcher.placeholder)
    launcher.convert_button.set_sensitive.assert_called_with(False)


@pytest.mark.parametrize(
    ("button", "is_on_icon", "remaining"),
    [(1, True, 1), (1, False, 2), (3, True, 2)],
    ids=["icon", "file-name", "right-click"],
)
def test_clicking_the_remove_icon_removes_the_file(
    launcher: LauncherWindow,
    files: List[str],
    button: int,
    is_on_icon: bool,
    remaining: int,
) -> None:
    """Clicks elsewhere only select."""
    launcher.add_files(files)
    column = launcher.remove_column if is_on_icon else object()
    launcher.file_list.get_path_at_pos.return_value = (0, column, 0, 0)

    event = SimpleNamespace(button=button, x=1.0, y=1.0)
    launcher._on_list_clicked(launcher.file_list, event)

    assert list(launcher.rows) == files[-remaining:]


def test_clicking_below_the_files_does_nothing(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """There is no row under the pointer."""
    launcher.add_files(files)
    launcher.file_list.get_path_at_pos.return_value = None

    event = SimpleNamespace(button=1, x=1.0, y=1.0)

    assert launcher._on_list_clicked(launcher.file_list, event) is False
    assert list(launcher.rows) == files


def test_the_delete_key_removes_the_selected_file(
    launcher: LauncherWindow,
    files: List[str],
    fake_gdk: ModuleType,
    key_event: Callable[[int], SimpleNamespace],
) -> None:
    """Other keys, or no selection, leave the list alone."""
    launcher.add_files(files)
    selection = launcher.file_list.get_selection.return_value
    selection.get_selected.return_value = (launcher.files, None)
    delete_event = key_event(fake_gdk.KEY_Delete)
    assert not launcher._on_list_key_pressed(launcher.file_list, delete_event)

    selected_row = launcher.rows[files[0]]
    selection.get_selected.return_value = (launcher.files, selected_row)
    return_event = key_event(fake_gdk.KEY_Return)
    assert not launcher._on_list_key_pressed(launcher.file_list, return_event)
    assert list(launcher.rows) == files

    assert launcher._on_list_key_pressed(launcher.file_list, delete_event)
    assert list(launcher.rows) == files[1:]


def test_the_tooltip_shows_the_path_or_explains_the_icon(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """Files with the same name can be told apart."""
    launcher.add_files(files)
    launcher.file_list.get_tooltip_context.return_value = (True, 1, 1, None, 0, None)
    tooltip = MagicMock(name="Tooltip")

    launcher.file_list.get_path_at_pos.return_value = (0, object(), 0, 0)
    assert launcher._on_query_tooltip(launcher.file_list, 1, 1, False, tooltip)
    tooltip.set_text.assert_called_with(files[0])

    launcher.file_list.get_path_at_pos.return_value = (0, launcher.remove_column, 0, 0)
    assert launcher._on_query_tooltip(launcher.file_list, 1, 1, False, tooltip)
    tooltip.set_text.assert_called_with("Remove (Delete)")

    launcher.file_list.get_tooltip_context.return_value = (False, 1, 1, None, 0, None)
    assert not launcher._on_query_tooltip(launcher.file_list, 1, 1, False, tooltip)


def test_picked_files_are_added(
    launcher: LauncherWindow, pick_files: MagicMock, files: List[str]
) -> None:
    """The Add files button uses the file picker."""
    pick_files.return_value = files

    launcher._on_add_clicked(MagicMock())

    assert list(launcher.rows) == files


def test_dropped_local_files_are_added(
    launcher: LauncherWindow, tmp_path: Path
) -> None:
    """File URIs are decoded and other schemes are skipped."""
    path = tmp_path / "A B.jpg"
    path.touch()
    selection = MagicMock()
    selection.get_uris.return_value = [path.as_uri(), "https://host/C.jpg"]

    launcher._on_drag_data_received(None, None, 0, 0, selection, 0, 0)

    assert list(launcher.rows) == [str(path)]


def test_convert_returns_the_listed_files(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """Convert closes the window and hands over the files."""
    launcher.add_files(files)
    launcher._on_convert_clicked(MagicMock())

    assert launcher.run() == files


def test_closing_the_window_returns_nothing(
    launcher: LauncherWindow, files: List[str]
) -> None:
    """Listed files are not converted when the window is just closed."""
    launcher.add_files(files)

    assert launcher.run() is None


def test_about_dialog_shows_the_version_and_closes(
    launcher: LauncherWindow, monkeypatch: pytest.MonkeyPatch, fake_gtk: ModuleType
) -> None:
    """The About menu item opens a dialog that is destroyed afterwards."""
    dialog = MagicMock(name="AboutDialog")
    monkeypatch.setattr(fake_gtk, "AboutDialog", lambda **kwargs: dialog)

    launcher._on_about_activated(MagicMock())

    dialog.set_version.assert_called_once_with(__version__)
    dialog.run.assert_called_once_with()
    dialog.destroy.assert_called_once_with()


def _apply_user_file(context: AppContext, content: str) -> None:
    """Replace the user settings and apply them."""
    context.settings.user_config_file.write_text(content)
    context.settings.load_settings(force_reload=True)
    context.formats.reload()


def _add_custom_rule(context: AppContext) -> None:
    """Add a rule that converts the made up format ABC."""
    rule = {"from": "ABC", "to": "ABD", "command": "cp {input} {output}"}
    _apply_user_file(context, json.dumps({"special_rules": [rule]}))


@pytest.fixture
def restored_settings(context: AppContext) -> Iterator[None]:
    """Undo the changes a test makes to the user settings."""
    settings_file = context.settings.user_config_file
    previous_content = settings_file.read_text() if settings_file.exists() else "{}"

    yield

    _apply_user_file(context, previous_content)


@pytest.mark.usefixtures("restored_settings")
def test_sources_that_only_a_custom_rule_converts_are_accepted(
    context: AppContext, pick_files: MagicMock, tmp_path: Path
) -> None:
    """The window takes every file that the command line can convert."""
    _add_custom_rule(context)
    source = tmp_path / "A.abc"
    source.touch()
    assert context.validator.validate_single_file(source)[0]
    window = LauncherWindow(context, _get_supported_extensions(context), pick_files)

    window.add_files([str(source)])

    assert list(window.rows) == [str(source)]


@pytest.mark.usefixtures("restored_settings")
def test_rules_added_in_settings_apply_to_the_open_window(
    context: AppContext,
    pick_files: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file type added in Settings can be listed without restarting."""
    window = LauncherWindow(context, _get_supported_extensions(context), pick_files)
    editor = MagicMock(name="SettingsEditorDialog")
    editor.return_value.run.side_effect = lambda: _add_custom_rule(context)
    monkeypatch.setattr(launcher_module, "SettingsEditorDialog", editor)
    source = tmp_path / "A.abc"
    source.touch()

    window._on_edit_settings_activated(MagicMock())
    window.add_files([str(source)])

    assert list(window.rows) == [str(source)]
