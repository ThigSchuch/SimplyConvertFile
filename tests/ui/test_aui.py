"""Tests for the dialog toolkit in ``ui/aui.py``."""

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import aui
from simplyconvertfile.ui.aui import (
    DialogWindow,
    EntryDialogWindow,
    InfoDialogWindow,
    ProgressbarDialogWindow,
    QuestionDialogWindow,
    RadioChoiceButton,
    RadioChoiceDialogWindow,
)

RESOURCES_DIR = Path(aui.__file__).parent.parent / "resources"
MARKUP_BREAKING_MESSAGES = [
    pytest.param("File not found:\n/home/user/R&D plan.pdf", id="ampersand-in-path"),
    pytest.param("Cannot convert a<b.txt", id="less-than-in-name"),
    pytest.param("Cannot convert a>b.txt", id="greater-than-in-name"),
    pytest.param("Tom & Jerry <1> > 2", id="all-three"),
]


def place_icon(path: Path) -> Path:
    """Create an icon file, including its parent directories.

    Args:
        path: Where the icon should exist.

    Returns:
        Path: The same path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"icon")
    return path


@pytest.fixture
def fake_package_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the module's package and resources folders at an empty tree.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to patch the module constants.

    Returns:
        Path: Root of the fake package; ``resources`` is its empty sub folder.
    """
    package_dir = tmp_path / "fake_package"
    (package_dir / "resources").mkdir(parents=True)
    monkeypatch.setattr(aui, "_PACKAGE_DIR", package_dir)
    monkeypatch.setattr(aui, "_RESOURCES_DIR", package_dir / "resources")
    return package_dir


class TestGetAppIconPath:
    """Resolution of the window icon file."""

    def test_bundled_icon_is_returned_as_a_string(self) -> None:
        """With the real package, the icon in the resources folder is found."""
        icon_path = aui.get_app_icon_path()

        assert icon_path == str(RESOURCES_DIR / "icon.png")
        assert Path(icon_path).is_file()

    def test_resources_icon_wins_over_the_legacy_location(
        self, fake_package_dirs: Path
    ) -> None:
        """When both folders hold an icon, the resources one is returned."""
        resources_icon = place_icon(fake_package_dirs / "resources" / "icon.png")
        place_icon(fake_package_dirs / "icon.png")

        assert aui.get_app_icon_path() == str(resources_icon)

    def test_legacy_icon_is_the_fallback(self, fake_package_dirs: Path) -> None:
        """An icon beside the package is used when resources has none."""
        legacy_icon = place_icon(fake_package_dirs / "icon.png")

        assert aui.get_app_icon_path() == str(legacy_icon)

    @pytest.mark.usefixtures("fake_package_dirs")
    def test_missing_icon_gives_an_empty_string(self) -> None:
        """No icon anywhere gives an empty string, not ``None``."""
        assert aui.get_app_icon_path() == ""


class TestDialogWindow:
    """The base window wrapper."""

    def test_window_receives_the_positional_and_keyword_arguments(
        self, context: AppContext
    ) -> None:
        """Everything except ``icon_path`` goes to ``Gtk.Window``."""
        window = DialogWindow(context, "first", title="Title", icon_path=None)

        assert window.init_args == ("first",)
        assert window.init_kwargs == {"title": "Title"}

    def test_existing_icon_is_loaded_and_applied(
        self, icon_file: Path, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """An icon path that exists becomes the window icon."""
        window = DialogWindow(context, icon_path=str(icon_file))

        fake_pixbuf.Pixbuf.new_from_file.assert_called_once_with(str(icon_file))
        loaded_icon = fake_pixbuf.Pixbuf.new_from_file.return_value
        window.set_icon.assert_called_once_with(loaded_icon)
        assert window._icon is loaded_icon
        assert window._icon_path == str(icon_file)

    def test_missing_icon_file_is_skipped(
        self, tmp_path: Path, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """A path that does not exist is ignored without an error."""
        window = DialogWindow(context, icon_path=str(tmp_path / "missing.png"))

        fake_pixbuf.Pixbuf.new_from_file.assert_not_called()
        window.set_icon.assert_not_called()
        assert "_icon" not in vars(window)

    def test_no_icon_path_is_skipped(
        self, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """Without an ``icon_path`` no pixbuf is loaded."""
        window = DialogWindow(context)

        fake_pixbuf.Pixbuf.new_from_file.assert_not_called()
        assert window._icon_path is None
        assert "_icon" not in vars(window)

    def test_application_icon_and_name_are_initialised_once(
        self, fake_glib: ModuleType, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Several windows set up the application identity a single time."""
        DialogWindow(context)
        DialogWindow(context)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once()
        fake_glib.set_application_name.assert_called_once()

    def test_window_can_be_built_when_the_icons_module_cannot_be_imported(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fake_glib: ModuleType,
        context: AppContext,
    ) -> None:
        """A failing import of the icons helper is tolerated."""
        monkeypatch.setitem(sys.modules, "simplyconvertfile.ui.icons", None)

        window = DialogWindow(context, title="Still works")

        assert window.init_kwargs == {"title": "Still works"}
        fake_glib.set_application_name.assert_not_called()

    def test_run_returns_the_response_of_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The wrapper hands back whatever the dialog answered."""
        window = DialogWindow(context)
        window.dialog = MagicMock()
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == fake_gtk.ResponseType.OK
        window.dialog.run.assert_called_once_with()

    def test_destroy_destroys_the_dialog_before_the_window(
        self, context: AppContext
    ) -> None:
        """Both widgets are destroyed, the inner dialog first."""
        window = DialogWindow(context)
        window.dialog = MagicMock()
        window_destroys_seen_by_dialog: List[int] = []
        window.dialog.destroy.side_effect = lambda: (
            window_destroys_seen_by_dialog.append(window.destroy_calls)
        )

        window.destroy()

        window.dialog.destroy.assert_called_once_with()
        assert window.destroy_calls == 1
        assert window_destroys_seen_by_dialog == [0]


class TestInfoDialog:
    """The internal information dialog and its window wrapper."""

    @staticmethod
    def build(context: AppContext, **overrides: Any) -> aui._InfoDialog:
        """Create an information dialog with sensible defaults.

        Args:
            **overrides: Constructor arguments replacing the defaults.

        Returns:
            aui._InfoDialog: The new dialog.
        """
        options: Dict[str, Any] = {
            "message": "Hello",
            "title": "Title",
            "width": 400,
            "height": 150,
        }
        options.update(overrides)
        return aui._InfoDialog(context, **options)

    def test_gtk_dialog_receives_title_and_extra_arguments(
        self, context: AppContext
    ) -> None:
        """Positional arguments, the title and other keywords reach ``Gtk.Dialog``."""
        dialog = self.build(context, flags=0)

        assert dialog.init_kwargs == {"title": "Title", "flags": 0}
        positional_dialog = aui._InfoDialog(
            context, "first", message="m", width=1, height=1
        )
        assert positional_dialog.init_args == ("first",)

    def test_has_a_single_ok_button(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Only OK is offered."""
        dialog = self.build(context)

        dialog.add_buttons.assert_called_once_with("OK", fake_gtk.ResponseType.OK)

    def test_message_label_is_centered_selectable_markup(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The message is shown as selectable, centred, padded markup."""
        dialog = self.build(context, message="<b>Done</b>")

        label = dialog.label
        label.set_markup.assert_called_once_with("<b>Done</b>")
        label.set_selectable.assert_called_once_with(True)
        label.set_halign.assert_called_once_with(fake_gtk.Align.CENTER)
        label.set_valign.assert_called_once_with(fake_gtk.Align.CENTER)
        label.set_justify.assert_called_once_with(fake_gtk.Justification.CENTER)
        label.set_xalign.assert_called_once_with(0.5)
        label.set_yalign.assert_called_once_with(0.5)
        for margin_setter in (
            label.set_margin_top,
            label.set_margin_bottom,
            label.set_margin_start,
            label.set_margin_end,
        ):
            margin_setter.assert_called_once_with(8)

    def test_layout_and_size_without_expander(self, context: AppContext) -> None:
        """The label fills the content area and the dialog gets its size."""
        dialog = self.build(context, width=420, height=130)

        assert dialog._box.pack_start.call_args_list == [
            call(dialog.label, True, True, 0)
        ]
        dialog._content_area.add.assert_called_once_with(dialog._box)
        dialog.set_default_size.assert_called_once_with(420, 130)
        dialog.show_all.assert_called_once_with()

    def test_no_expander_by_default(self, context: AppContext) -> None:
        """Without an expander label no expander widgets exist."""
        dialog = self.build(context, expanded_text="ignored without a label")

        attributes = vars(dialog)
        assert "expander" not in attributes
        assert "expanded_text_label" not in attributes
        assert dialog.expander_label is None
        assert dialog.expanded_text is None

    def test_expander_holds_the_details_text(self, context: AppContext) -> None:
        """With an expander label the details sit in a collapsible section."""
        dialog = self.build(context, expander_label="More", expanded_text="the details")

        assert dialog.expander.init_kwargs == {"label": "More"}
        dialog.expanded_text_label.set_markup.assert_called_once_with("the details")
        dialog.expander.add.assert_called_once_with(dialog.expanded_text_label)
        assert dialog._box.pack_start.call_args_list == [
            call(dialog.label, True, True, 0),
            call(dialog.expander, True, True, 8),
        ]

    @pytest.mark.parametrize("message", MARKUP_BREAKING_MESSAGES)
    def test_message_is_valid_markup_for_awkward_text(
        self,
        message: str,
        shown_text: Callable[[MagicMock], str],
        context: AppContext,
    ) -> None:
        """Awkward characters in a message must not break the label markup.

        GTK renders an empty label for invalid markup, so '&' and '<' (as in a
        file name) have to reach ``set_markup`` escaped.
        """
        dialog = self.build(context, message=message)

        assert shown_text(dialog.label) == message


class TestInfoDialogWindow:
    """The information dialog wrapper."""

    def test_defaults(self, context: AppContext) -> None:
        """Without options the dialog is 360 by 120 and has no expander."""
        window = InfoDialogWindow(context, "Message")

        assert window.init_kwargs == {"title": None}
        window.dialog.set_default_size.assert_called_once_with(360, 120)
        assert "expander" not in vars(window.dialog)

    def test_dialog_is_transient_for_the_window_and_gets_every_option(
        self, context: AppContext
    ) -> None:
        """All options are forwarded to the inner dialog."""
        window = InfoDialogWindow(
            context,
            "Message",
            title="Title",
            width=500,
            height=200,
            expander_label="More",
            expanded_text="Details",
        )

        assert window.init_kwargs == {"title": "Title"}
        assert window.dialog.init_kwargs == {
            "title": "Title",
            "flags": 0,
            "transient_for": window,
        }
        window.dialog.label.set_markup.assert_called_once_with("Message")
        window.dialog.set_default_size.assert_called_once_with(500, 200)
        assert window.dialog.expander.init_kwargs == {"label": "More"}
        window.dialog.expanded_text_label.set_markup.assert_called_once_with("Details")

    def test_window_icon_is_loaded_when_the_file_exists(
        self, icon_file: Path, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """``window_icon_path`` becomes the icon of the wrapper window."""
        window = InfoDialogWindow(context, "Message", window_icon_path=str(icon_file))

        fake_pixbuf.Pixbuf.new_from_file.assert_called_once_with(str(icon_file))
        window.set_icon.assert_called_once()

    def test_run_and_destroy_use_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Running shows the dialog; destroying removes both widgets."""
        window = InfoDialogWindow(context, "Message")
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == fake_gtk.ResponseType.OK
        window.destroy()

        assert window.dialog.destroy_calls == 1
        assert window.destroy_calls == 1

    def test_realistic_not_found_message_is_valid_markup(
        self, shown_text: Callable[[MagicMock], str], context: AppContext
    ) -> None:
        """The 'File not found' text for 'R&D plan.pdf' must be displayable."""
        message = context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(
            path="/home/user/R&D plan.pdf"
        )
        window = InfoDialogWindow(context, message=message)

        assert shown_text(window.dialog.label) == message


class TestQuestionDialogWindow:
    """The yes/no question dialog."""

    def test_response_constants(self) -> None:
        """Yes and no are reported as 'y' and 'n'."""
        assert QuestionDialogWindow.RESPONSE_YES == "y"
        assert QuestionDialogWindow.RESPONSE_NO == "n"

    def test_message_dialog_is_built_with_yes_no_buttons(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """A modal question with Yes/No buttons shows the message as secondary text."""
        window = QuestionDialogWindow(context, "Continue?", title="Question")

        assert window.init_kwargs == {"title": "Question"}
        assert window.dialog.init_kwargs == {
            "flags": 0,
            "transient_for": window,
            "title": "Question",
            "message_type": fake_gtk.MessageType.QUESTION,
            "buttons": fake_gtk.ButtonsType.YES_NO,
        }
        window.dialog.format_secondary_text.assert_called_once_with("Continue?")

    @pytest.mark.parametrize(
        ("response_name", "expected"),
        [
            pytest.param("YES", "y", id="yes"),
            pytest.param("NO", "n", id="no"),
            pytest.param("CANCEL", None, id="cancel"),
            pytest.param("DELETE_EVENT", None, id="window-closed"),
            pytest.param("OK", None, id="unrelated-ok"),
            pytest.param("NONE", None, id="none"),
        ],
    )
    def test_run_maps_the_response(
        self,
        fake_gtk: ModuleType,
        response_name: str,
        expected: Optional[str],
        context: AppContext,
    ) -> None:
        """Only Yes and No are translated; everything else counts as cancelled."""
        window = QuestionDialogWindow(context, "Continue?")
        window.dialog.run.return_value = getattr(fake_gtk.ResponseType, response_name)

        assert window.run() == expected
        window.dialog.run.assert_called_once_with()


class TestEntryDialogWindow:
    """The text entry dialog."""

    def test_dialog_has_cancel_and_ok_buttons(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Cancel comes first, then OK."""
        window = EntryDialogWindow(context, "Rename")

        window.dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "OK", fake_gtk.ResponseType.OK
        )

    def test_window_and_dialog_receive_the_options(self, context: AppContext) -> None:
        """Title, size and default text reach the right widgets."""
        window = EntryDialogWindow(
            context, title="Rename", label="New name:", default_text="draft", width=300
        )

        assert window.init_kwargs == {"title": "Rename"}
        assert window.dialog.init_kwargs == {
            "title": "Rename",
            "flags": 0,
            "transient_for": window,
        }
        assert window.dialog.entry.init_kwargs == {"text": "draft"}
        window.dialog.set_default_size.assert_called_once_with(300, 120)

    def test_label_is_shown_above_the_entry(self, context: AppContext) -> None:
        """A label becomes markup above the entry field."""
        window = EntryDialogWindow(context, label="<b>Name</b>")

        window.dialog._label.set_markup.assert_called_once_with("<b>Name</b>")
        assert window.dialog._box.pack_start.call_args_list == [
            call(window.dialog._label, False, False, 8),
            call(window.dialog.entry, True, True, 0),
        ]

    def test_no_label_means_only_the_entry(self, context: AppContext) -> None:
        """Without a label only the entry field is packed."""
        window = EntryDialogWindow(context)

        assert "_label" not in vars(window.dialog)
        assert window.dialog._box.pack_start.call_args_list == [
            call(window.dialog.entry, True, True, 0)
        ]
        assert window.dialog.entry.init_kwargs == {"text": ""}

    def test_pressing_enter_in_the_entry_is_connected(
        self, context: AppContext
    ) -> None:
        """The entry's ``activate`` signal is wired to the OK shortcut."""
        window = EntryDialogWindow(context)

        window.dialog.entry.connect.assert_called_once_with(
            "activate", window.on_entry_activate
        )

    def test_entry_activation_emits_the_ok_response(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Enter in the entry behaves like pressing OK."""
        window = EntryDialogWindow(context)

        window.on_entry_activate(window.dialog.entry)

        window.dialog.emit.assert_called_once_with("response", fake_gtk.ResponseType.OK)

    @pytest.mark.parametrize("entered_text", ["name", "", "ação & <more>"])
    def test_run_returns_the_text_on_ok(
        self, fake_gtk: ModuleType, entered_text: str, context: AppContext
    ) -> None:
        """OK returns exactly what was typed, even an empty string."""
        window = EntryDialogWindow(context)
        window.dialog.run.return_value = fake_gtk.ResponseType.OK
        window.dialog.entry.get_text.return_value = entered_text

        assert window.run() == entered_text

    @pytest.mark.parametrize("response_name", ["CANCEL", "DELETE_EVENT", "NONE"])
    def test_run_returns_none_unless_ok(
        self, fake_gtk: ModuleType, response_name: str, context: AppContext
    ) -> None:
        """Cancelling or closing the window gives no text."""
        window = EntryDialogWindow(context)
        window.dialog.run.return_value = getattr(fake_gtk.ResponseType, response_name)
        window.dialog.entry.get_text.return_value = "typed anyway"

        assert window.run() is None


@pytest.fixture
def timeout_callback() -> MagicMock:
    """Return a progress callback that never asks to stop.

    Returns:
        MagicMock: Callback returning ``None``.
    """
    return MagicMock(name="timeout_callback", return_value=None)


@pytest.fixture
def progress_window(
    timeout_callback: MagicMock, context: AppContext
) -> ProgressbarDialogWindow:
    """Build a progress window with a message and an expander.

    Args:
        timeout_callback: Callback given to the window.

    Returns:
        ProgressbarDialogWindow: The new window.
    """
    return ProgressbarDialogWindow(
        context,
        timeout_callback,
        timeout_ms=50,
        title="Converting",
        message="Working on photo.jpg",
        expander_label="Details",
        expanded_text="step 1",
    )


class TestProgressbarDialogLayout:
    """Widgets of the progress dialog."""

    def test_window_and_dialog_receive_the_options(
        self, progress_window: ProgressbarDialogWindow, timeout_callback: MagicMock
    ) -> None:
        """Title, timing and callback are stored and forwarded."""
        assert progress_window.init_kwargs == {"title": "Converting"}
        assert progress_window.dialog.init_kwargs == {
            "title": "Converting",
            "flags": 0,
            "transient_for": progress_window,
        }
        assert progress_window._timeout_ms == 50
        assert progress_window._timeout_callback is timeout_callback
        assert progress_window._timeout_id is None
        assert progress_window._active is True

    def test_dialog_only_offers_cancel(
        self, progress_window: ProgressbarDialogWindow, fake_gtk: ModuleType
    ) -> None:
        """There is no OK button, only a way to cancel."""
        progress_window.dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL
        )

    def test_progress_bar_is_exposed_by_the_window(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """The ``progressbar`` property is the dialog's progress bar."""
        assert progress_window.progressbar is progress_window.dialog.progressbar
        for margin_setter in (
            progress_window.progressbar.set_margin_top,
            progress_window.progressbar.set_margin_bottom,
            progress_window.progressbar.set_margin_start,
            progress_window.progressbar.set_margin_end,
        ):
            margin_setter.assert_called_once_with(8)

    def test_message_label_is_centered_markup_in_its_own_box(
        self, progress_window: ProgressbarDialogWindow, fake_gtk: ModuleType
    ) -> None:
        """The message sits centred above the bar."""
        dialog = progress_window.dialog

        dialog.message_label.set_markup.assert_called_once_with("Working on photo.jpg")
        dialog.message_label.set_halign.assert_called_once_with(fake_gtk.Align.CENTER)
        dialog.message_label.set_valign.assert_called_once_with(fake_gtk.Align.CENTER)
        dialog.message_label.set_justify.assert_called_once_with(
            fake_gtk.Justification.CENTER
        )
        dialog.message_box.pack_start.assert_called_once_with(
            dialog.message_label, True, False, 0
        )

    def test_widgets_are_stacked_message_bar_expander(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """Message, progress bar and expander are packed in that order."""
        dialog = progress_window.dialog

        assert dialog.box.init_kwargs == {"spacing": 8}
        assert dialog.box.pack_start.call_args_list == [
            call(dialog.message_box, False, False, 0),
            call(dialog.progressbar, True, True, 0),
            call(dialog.expander, True, True, 0),
        ]
        dialog._content_area.add.assert_called_once_with(dialog.box)
        dialog.set_default_size.assert_called_once_with(360, 120)
        dialog.show_all.assert_called_once_with()

    def test_expander_shows_the_details_text(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """The expander holds a left-aligned label with the details."""
        dialog = progress_window.dialog

        assert dialog.expander.init_kwargs == {"label": "Details"}
        dialog.expanded_text_label.set_markup.assert_called_once_with("step 1")
        dialog.expander.add.assert_called_once_with(dialog.expanded_text_label)

    @pytest.mark.parametrize("message", [None, ""], ids=["none", "empty"])
    def test_no_message_means_no_message_widgets(
        self, timeout_callback: MagicMock, message: Optional[str], context: AppContext
    ) -> None:
        """Without message text only the progress bar is packed."""
        window = ProgressbarDialogWindow(context, timeout_callback, message=message)

        attributes = vars(window.dialog)
        assert "message_label" not in attributes
        assert "message_box" not in attributes
        assert window.dialog.box.pack_start.call_args_list == [
            call(window.dialog.progressbar, True, True, 0)
        ]

    def test_no_expander_label_means_no_expander(
        self, timeout_callback: MagicMock, context: AppContext
    ) -> None:
        """Without an expander label the expander attributes are ``None``."""
        window = ProgressbarDialogWindow(
            context, timeout_callback, message="Working", expanded_text="ignored"
        )

        assert window.dialog.expander is None
        assert window.dialog.expanded_text_label is None
        assert len(window.dialog.box.pack_start.call_args_list) == 2

    def test_custom_size_is_applied(
        self, timeout_callback: MagicMock, context: AppContext
    ) -> None:
        """Width and height reach ``set_default_size``."""
        window = ProgressbarDialogWindow(
            context, timeout_callback, width=500, height=240
        )

        window.dialog.set_default_size.assert_called_once_with(500, 240)

    def test_window_icon_is_loaded_when_the_file_exists(
        self,
        timeout_callback: MagicMock,
        icon_file: Path,
        fake_pixbuf: ModuleType,
        context: AppContext,
    ) -> None:
        """``window_icon_path`` is handed to the base window."""
        ProgressbarDialogWindow(
            context, timeout_callback, window_icon_path=str(icon_file)
        )

        fake_pixbuf.Pixbuf.new_from_file.assert_called_once_with(str(icon_file))


class TestProgressbarDialogLifecycle:
    """Timeout scheduling, stopping and destroying."""

    def test_run_schedules_the_timeout_and_returns_the_dialog_response(
        self,
        progress_window: ProgressbarDialogWindow,
        fake_glib: ModuleType,
        fake_gtk: ModuleType,
    ) -> None:
        """Running registers the periodic callback and shows the dialog."""
        progress_window.dialog.run.return_value = fake_gtk.ResponseType.CANCEL

        response = progress_window.run()

        assert response == fake_gtk.ResponseType.CANCEL
        fake_glib.timeout_add.assert_called_once_with(
            50, progress_window._handle_on_timeout, None
        )
        assert progress_window._timeout_id == fake_glib.timeout_add.return_value
        progress_window.dialog.run.assert_called_once_with()

    def test_run_reactivates_a_stopped_window(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """Running again after ``stop`` starts updating once more."""
        progress_window.stop()
        assert progress_window._active is False

        progress_window.run()

        assert progress_window._active is True

    @pytest.mark.parametrize(
        ("callback_result", "keeps_running"),
        [
            pytest.param(None, True, id="none-keeps-going"),
            pytest.param(True, True, id="true-keeps-going"),
            pytest.param(False, False, id="false-stops"),
        ],
    )
    def test_timeout_handler_follows_the_callback_result(
        self,
        progress_window: ProgressbarDialogWindow,
        timeout_callback: MagicMock,
        callback_result: Optional[bool],
        keeps_running: bool,
    ) -> None:
        """``None`` and ``True`` keep the timer, ``False`` ends it."""
        timeout_callback.return_value = callback_result

        outcome = progress_window._handle_on_timeout("user data")

        assert outcome is keeps_running
        timeout_callback.assert_called_once_with("user data", progress_window)

    def test_callback_is_not_called_again_after_it_asked_to_stop(
        self, progress_window: ProgressbarDialogWindow, timeout_callback: MagicMock
    ) -> None:
        """After returning ``False`` the timer handler becomes inert."""
        timeout_callback.return_value = False
        progress_window._handle_on_timeout(None)

        outcome = progress_window._handle_on_timeout(None)

        assert outcome is False
        timeout_callback.assert_called_once()

    def test_stopped_window_does_not_call_the_callback(
        self, progress_window: ProgressbarDialogWindow, timeout_callback: MagicMock
    ) -> None:
        """Once stopped, ticks neither update nor continue."""
        progress_window.stop()

        outcome = progress_window._handle_on_timeout(None)

        assert outcome is False
        timeout_callback.assert_not_called()

    def test_stop_removes_the_timeout_source_once(
        self, progress_window: ProgressbarDialogWindow, fake_glib: ModuleType
    ) -> None:
        """Stopping twice only removes the GLib source the first time."""
        progress_window.run()

        progress_window.stop()
        progress_window.stop()

        fake_glib.source_remove.assert_called_once_with(
            fake_glib.timeout_add.return_value
        )
        assert progress_window._timeout_id is None
        assert progress_window._active is False

    def test_stop_before_run_removes_nothing(
        self, progress_window: ProgressbarDialogWindow, fake_glib: ModuleType
    ) -> None:
        """Without a scheduled timeout there is nothing to remove."""
        progress_window.stop()

        fake_glib.source_remove.assert_not_called()
        assert progress_window._active is False

    def test_destroy_stops_the_timeout_then_destroys_both_widgets(
        self,
        progress_window: ProgressbarDialogWindow,
        fake_glib: ModuleType,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """No timer outlives the dialog it updates."""
        progress_window.run()
        events: List[str] = []
        monkeypatch.setattr(
            fake_glib,
            "source_remove",
            MagicMock(side_effect=lambda source_id: events.append("timer removed")),
        )
        progress_window.dialog.destroy = MagicMock(
            side_effect=lambda: events.append("dialog destroyed")
        )

        progress_window.destroy()

        assert events == ["timer removed", "dialog destroyed"]
        assert progress_window.destroy_calls == 1
        assert progress_window._active is False


class TestProgressbarDialogUpdates:
    """Changing the message and details while the dialog is open."""

    def test_set_message_updates_the_label(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """The new text replaces the previous message."""
        progress_window.dialog.message_label.set_markup.reset_mock()

        progress_window.set_message("Converting 2 of 5")

        progress_window.dialog.message_label.set_markup.assert_called_once_with(
            "Converting 2 of 5"
        )

    def test_long_messages_are_not_truncated_in_the_label(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """Only the debug log shortens long messages, never the displayed text."""
        long_message = "x" * 200
        progress_window.dialog.message_label.set_markup.reset_mock()

        progress_window.set_message(long_message)

        progress_window.dialog.message_label.set_markup.assert_called_once_with(
            long_message
        )

    def test_set_message_without_a_message_label_does_not_raise(
        self,
        timeout_callback: MagicMock,
        strict_attributes: Callable[..., None],
        context: AppContext,
    ) -> None:
        """A dialog created without a message must not fail on a later update.

        A real GObject raises ``AttributeError`` for the missing ``message_label``.
        """
        strict_attributes("message_label")
        window = ProgressbarDialogWindow(context, timeout_callback)

        window.set_message("Converting 1 of 3")

    def test_set_expanded_text_updates_the_details(
        self, progress_window: ProgressbarDialogWindow
    ) -> None:
        """The details label receives the new text."""
        progress_window.dialog.expanded_text_label.set_markup.reset_mock()

        progress_window.set_expanded_text("step 2 of 3")

        progress_window.dialog.expanded_text_label.set_markup.assert_called_once_with(
            "step 2 of 3"
        )

    def test_set_expanded_text_without_an_expander_is_a_no_op(
        self,
        timeout_callback: MagicMock,
        strict_attributes: Callable[..., None],
        context: AppContext,
    ) -> None:
        """Details can be pushed to a dialog that has no expander."""
        strict_attributes("expanded_text_label")
        window = ProgressbarDialogWindow(context, timeout_callback, message="Working")

        window.set_expanded_text("ignored")

    @pytest.mark.parametrize("message", MARKUP_BREAKING_MESSAGES)
    def test_initial_message_is_valid_markup_for_awkward_text(
        self,
        timeout_callback: MagicMock,
        shown_text: Callable[[MagicMock], str],
        message: str,
        context: AppContext,
    ) -> None:
        """File names with '&' or '<' reach the progress message label.

        The label markup has to stay well formed or GTK shows nothing.
        """
        window = ProgressbarDialogWindow(context, timeout_callback, message=message)

        assert shown_text(window.dialog.message_label) == message

    @pytest.mark.parametrize("message", MARKUP_BREAKING_MESSAGES)
    def test_updated_message_is_valid_markup_for_awkward_text(
        self,
        progress_window: ProgressbarDialogWindow,
        shown_text: Callable[[MagicMock], str],
        message: str,
    ) -> None:
        """The same holds for messages set after the dialog was built."""
        progress_window.dialog.message_label.set_markup.reset_mock()

        progress_window.set_message(message)

        shown = shown_text(progress_window.dialog.message_label)
        assert shown == message

    def test_conversion_label_for_an_ampersand_file_is_valid_markup(
        self,
        timeout_callback: MagicMock,
        shown_text: Callable[[MagicMock], str],
        context: AppContext,
    ) -> None:
        """The label every conversion shows must work for 'R&D plan.pdf'."""
        message = context.text.UI.CONVERSION_PROGRESS_LABEL.format(
            file="R&D plan.pdf", extension="PNG"
        )
        window = ProgressbarDialogWindow(context, timeout_callback, message=message)

        assert shown_text(window.dialog.message_label) == message


class TestRadioChoiceButton:
    """A single radio choice."""

    def test_properties_expose_the_constructor_values(self) -> None:
        """Id and label are readable; the GTK button does not exist yet."""
        button = RadioChoiceButton("png", "PNG image")

        assert button.id == "png"
        assert button.label == "PNG image"
        assert button.gtk_button is None

    def test_creating_the_gtk_button_uses_the_label_and_group(
        self, fake_gtk: ModuleType
    ) -> None:
        """The widget is built from the label and joins the given group."""
        previous = MagicMock(name="previous")
        gtk_button = fake_gtk.RadioButton.new_with_label_from_widget.return_value
        button = RadioChoiceButton("jpg", "JPEG image")

        created = button.create_gtk_button(previous)

        assert created is gtk_button
        assert button.gtk_button is gtk_button
        fake_gtk.RadioButton.new_with_label_from_widget.assert_called_once_with(
            previous, "JPEG image"
        )

    def test_first_button_starts_a_new_group(self, fake_gtk: ModuleType) -> None:
        """Passing no widget creates the first member of a group."""
        RadioChoiceButton("png", "PNG").create_gtk_button()

        fake_gtk.RadioButton.new_with_label_from_widget.assert_called_once_with(
            None, "PNG"
        )

    def test_toggled_callback_is_connected_with_the_id(
        self, fake_gtk: ModuleType
    ) -> None:
        """The callback gets the choice id as extra data."""
        on_toggled = MagicMock(name="on_toggled")
        gtk_button = fake_gtk.RadioButton.new_with_label_from_widget.return_value

        RadioChoiceButton("png", "PNG", on_toggled).create_gtk_button()

        gtk_button.connect.assert_called_once_with("toggled", on_toggled, "png")

    def test_no_callback_means_no_signal_connection(self, fake_gtk: ModuleType) -> None:
        """Without a callback nothing is connected."""
        gtk_button = fake_gtk.RadioButton.new_with_label_from_widget.return_value

        RadioChoiceButton("png", "PNG").create_gtk_button()

        gtk_button.connect.assert_not_called()


@pytest.fixture
def radio_widgets(fake_gtk: ModuleType) -> SimpleNamespace:
    """Make radio buttons distinguishable and remember how each was created.

    Args:
        fake_gtk: The fake ``Gtk`` module.

    Returns:
        SimpleNamespace: ``widgets`` and ``groups`` map each label to the created
            mock and to the widget it was grouped with.
    """
    registry = SimpleNamespace(widgets={}, groups={})

    def create(from_widget: Any, label: str) -> MagicMock:
        """Create a mock radio button for the given label."""
        registry.widgets[label] = MagicMock(name=f"radio-{label}")
        registry.groups[label] = from_widget
        return registry.widgets[label]

    fake_gtk.RadioButton.new_with_label_from_widget.side_effect = create
    return registry


def make_choices() -> List[RadioChoiceButton]:
    """Build three radio choices.

    Returns:
        List[RadioChoiceButton]: Choices with ids a, b and c and labels A, B and C.
    """
    return [RadioChoiceButton(letter, letter.upper()) for letter in "abc"]


class TestRadioChoiceDialog:
    """Construction of the radio button dialog."""

    @pytest.mark.parametrize(
        ("default_id", "active_labels"),
        [
            pytest.param("a", ["A"], id="default-is-first"),
            pytest.param("c", ["C"], id="default-is-last"),
            pytest.param("b", ["B"], id="default-is-in-the-middle"),
            pytest.param(None, [], id="no-default"),
            pytest.param("unknown", [], id="unknown-default"),
        ],
    )
    def test_only_the_default_button_is_activated(
        self,
        radio_widgets: SimpleNamespace,
        default_id: Optional[str],
        active_labels: List[str],
        context: AppContext,
    ) -> None:
        """The button whose id matches the default is switched on explicitly."""
        aui._RadioChoiceDialog(
            context, radio_buttons=make_choices(), default_active_button_id=default_id
        )

        for label, widget in radio_widgets.widgets.items():
            if label in active_labels:
                widget.set_active.assert_called_once_with(True)
            else:
                widget.set_active.assert_not_called()

    def test_buttons_form_one_group_and_are_packed_in_order(
        self, radio_widgets: SimpleNamespace, context: AppContext
    ) -> None:
        """Later buttons join the first one's group and keep their order."""
        dialog = aui._RadioChoiceDialog(context, radio_buttons=make_choices())

        widgets = radio_widgets.widgets
        assert radio_widgets.groups == {
            "A": None,
            "B": widgets["A"],
            "C": widgets["A"],
        }
        assert dialog._radio_box.pack_start.call_args_list == [
            call(widgets["A"], False, False, 0),
            call(widgets["B"], False, False, 0),
            call(widgets["C"], False, False, 0),
        ]

    def test_empty_choice_list_builds_an_empty_dialog(
        self, radio_widgets: SimpleNamespace, context: AppContext
    ) -> None:
        """No choices means no radio buttons and no error."""
        dialog = aui._RadioChoiceDialog(context, radio_buttons=[])

        assert radio_widgets.widgets == {}
        dialog._radio_box.pack_start.assert_not_called()
        dialog.show_all.assert_called_once_with()

    def test_buttons_layout_and_defaults(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Default spacing, vertical orientation, size and OK/Cancel buttons."""
        dialog = aui._RadioChoiceDialog(context, radio_buttons=make_choices())

        assert dialog._radio_box.init_kwargs == {
            "spacing": 8,
            "orientation": fake_gtk.Orientation.VERTICAL,
        }
        dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "OK", fake_gtk.ResponseType.OK
        )
        dialog.set_default_size.assert_called_once_with(360, 120)
        dialog._content_area.add.assert_called_once_with(dialog._box)

    def test_custom_spacing_and_orientation_are_used(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Layout options reach the box holding the radio buttons."""
        dialog = aui._RadioChoiceDialog(
            context,
            radio_buttons=make_choices(),
            radio_spacing=20,
            radio_orientation=fake_gtk.Orientation.HORIZONTAL,
        )

        assert dialog._radio_box.init_kwargs == {
            "spacing": 20,
            "orientation": fake_gtk.Orientation.HORIZONTAL,
        }

    def test_label_is_shown_above_the_buttons(
        self, radio_widgets: SimpleNamespace, context: AppContext
    ) -> None:
        """A label is packed before the radio box."""
        dialog = aui._RadioChoiceDialog(
            context, radio_buttons=make_choices(), label="Pick one"
        )

        dialog._label.set_markup.assert_called_once_with("Pick one")
        assert dialog._box.pack_start.call_args_list == [
            call(dialog._label, False, False, 8),
            call(dialog._radio_box, True, True, 0),
        ]

    def test_no_label_means_only_the_radio_box(
        self, radio_widgets: SimpleNamespace, context: AppContext
    ) -> None:
        """Without a label only the radio box is packed."""
        dialog = aui._RadioChoiceDialog(context, radio_buttons=make_choices())

        assert "_label" not in vars(dialog)
        assert dialog._box.pack_start.call_args_list == [
            call(dialog._radio_box, True, True, 0)
        ]


class TestRadioChoiceDialogWindow:
    """The radio choice window wrapper."""

    def test_orientation_constants(self, fake_gtk: ModuleType) -> None:
        """Vertical and horizontal layouts are exposed on the class."""
        assert RadioChoiceDialogWindow.VERTICAL_RADIO == fake_gtk.Orientation.VERTICAL
        assert (
            RadioChoiceDialogWindow.HORIZONTAL_RADIO == fake_gtk.Orientation.HORIZONTAL
        )

    def test_options_reach_the_inner_dialog(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Choices, default, layout and size are forwarded."""
        choices = make_choices()

        window = RadioChoiceDialogWindow(
            context,
            choices,
            default_active_button_id="b",
            radio_spacing=4,
            radio_orientation=RadioChoiceDialogWindow.HORIZONTAL_RADIO,
            title="Format",
            label="Pick",
            width=300,
            height=200,
        )

        assert window.init_kwargs == {"title": "Format"}
        assert window.dialog.init_kwargs == {
            "flags": 0,
            "transient_for": window,
            "title": "Format",
        }
        assert window.dialog.radio_buttons is choices
        assert window.dialog._radio_box.init_kwargs == {
            "spacing": 4,
            "orientation": fake_gtk.Orientation.HORIZONTAL,
        }
        radio_widgets.widgets["B"].set_active.assert_called_once_with(True)
        window.dialog.set_default_size.assert_called_once_with(300, 200)

    def test_run_returns_the_id_of_the_selected_button_on_ok(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The first active button decides the returned id."""
        window = RadioChoiceDialogWindow(context, make_choices())
        for label, active in {"A": False, "B": True, "C": False}.items():
            radio_widgets.widgets[label].get_active.return_value = active
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == "b"

    def test_run_returns_none_when_ok_but_nothing_is_active(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """OK without any active button yields no selection."""
        window = RadioChoiceDialogWindow(context, make_choices())
        for widget in radio_widgets.widgets.values():
            widget.get_active.return_value = False
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() is None

    def test_run_with_no_choices_returns_none(
        self, radio_widgets: SimpleNamespace, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """An empty dialog answers OK with no selection."""
        window = RadioChoiceDialogWindow(context, [])
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() is None

    @pytest.mark.parametrize("response_name", ["CANCEL", "DELETE_EVENT", "NONE"])
    def test_run_returns_none_unless_ok(
        self,
        radio_widgets: SimpleNamespace,
        fake_gtk: ModuleType,
        response_name: str,
        context: AppContext,
    ) -> None:
        """Cancelling never reports a selection, even if a button is active."""
        window = RadioChoiceDialogWindow(context, make_choices())
        for widget in radio_widgets.widgets.values():
            widget.get_active.return_value = True
        window.dialog.run.return_value = getattr(fake_gtk.ResponseType, response_name)

        assert window.run() is None
