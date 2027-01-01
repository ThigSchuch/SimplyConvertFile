"""Tests for the dialog toolkit in ``ui/aui.py``."""

import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import aui
from simplyconvertfile.ui.aui import (
    DialogWindow,
    InfoDialogWindow,
    ProgressbarDialogWindow,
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

    def test_message_label_is_centered_selectable_plain_text(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The message is shown as selectable, centred, padded plain text."""
        dialog = self.build(context, message="<b>Done</b>")

        label = dialog.label
        label.set_markup.assert_called_once_with("&lt;b&gt;Done&lt;/b&gt;")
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

        assert window.dialog.message_label is None
        assert "message_box" not in vars(window.dialog)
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
