"""Tests for the specialised dialogs in ``ui/dialogs.py``."""

import subprocess
import webbrowser
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional
from unittest.mock import ANY, MagicMock, call

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import dialogs
from simplyconvertfile.ui.dialogs import (
    ConversionErrorDialogWindow,
    DangerousCommandDialogWindow,
    ErrorDialogWindow,
    MissingToolDialogWindow,
    SelectDropdownDialogWindow,
)

GITHUB_ISSUES_URL = "https://github.com/ThigSchuch/SimplyConvertFile/issues"
FORMATS = ["PNG", "JPEG", "WEBP"]
MARKUP_BREAKING_MESSAGES = [
    pytest.param("File not found:\n/home/user/R&D plan.pdf", id="ampersand-in-path"),
    pytest.param("Cannot convert a<b.txt", id="less-than-in-name"),
    pytest.param("Cannot convert a>b.txt", id="greater-than-in-name"),
    pytest.param("Tom & Jerry <1> > 2", id="all-three"),
]
OTHER_KEYS = [
    pytest.param(65307, id="escape"),
    pytest.param(32, id="space"),
    pytest.param(65289, id="tab"),
    pytest.param(97, id="letter-a"),
    pytest.param(65362, id="arrow-up"),
    pytest.param(65364, id="arrow-down"),
]


def as_list(items: List[str]) -> Iterable[str]:
    """Return the items as a list.

    Args:
        items: Values to wrap.

    Returns:
        Iterable[str]: A list.
    """
    return list(items)


def as_tuple(items: List[str]) -> Iterable[str]:
    """Return the items as a tuple.

    Args:
        items: Values to wrap.

    Returns:
        Iterable[str]: A tuple.
    """
    return tuple(items)


def as_dict_keys(items: List[str]) -> Iterable[str]:
    """Return the items as a reusable view of dictionary keys.

    Args:
        items: Values to wrap.

    Returns:
        Iterable[str]: A ``dict_keys`` view.
    """
    return dict.fromkeys(items).keys()


def as_generator(items: List[str]) -> Iterator[str]:
    """Return the items as a one-shot generator.

    Args:
        items: Values to wrap.

    Returns:
        Iterator[str]: A generator that can be consumed only once.
    """
    return (item for item in items)


def as_iterator(items: List[str]) -> Iterator[str]:
    """Return the items as a one-shot iterator.

    Args:
        items: Values to wrap.

    Returns:
        Iterator[str]: An iterator that can be consumed only once.
    """
    return iter(items)


ITERABLE_KINDS = [
    pytest.param(as_list, id="list"),
    pytest.param(as_tuple, id="tuple"),
    pytest.param(as_dict_keys, id="dict-keys"),
    pytest.param(as_generator, id="generator"),
    pytest.param(as_iterator, id="iterator"),
]


class DialogWithoutContinueButton(dialogs._DangerousCommandDialog):
    """Dangerous command dialog for which GTK finds no 'Continue' button."""

    def get_widget_for_response(self, response_id: int) -> None:
        """Pretend no button answers the given response.

        Args:
            response_id: Response whose button is looked up.
        """
        return None


def build_dropdown(
    context: AppContext, **overrides: Any
) -> dialogs._SelectDropdownDialog:
    """Create a dropdown dialog with sensible defaults.

    Args:
        **overrides: Constructor arguments replacing the defaults.

    Returns:
        dialogs._SelectDropdownDialog: The new dialog.
    """
    options: Dict[str, Any] = {
        "label": "Choose output format:",
        "choices": list(FORMATS),
        "default_choice": None,
    }
    options.update(overrides)
    return dialogs._SelectDropdownDialog(context, **options)


def build_error(context: AppContext, **overrides: Any) -> dialogs._ErrorDialog:
    """Create an error dialog with sensible defaults.

    Args:
        **overrides: Constructor arguments replacing the defaults.

    Returns:
        dialogs._ErrorDialog: The new dialog.
    """
    options: Dict[str, Any] = {"message": "Something failed"}
    options.update(overrides)
    return dialogs._ErrorDialog(context, **options)


class TestSelectDropdownDialog:
    """The internal dropdown dialog."""

    def test_every_choice_is_appended_in_order(self, context: AppContext) -> None:
        """The combo box lists the choices as given."""
        dialog = build_dropdown(context=context)

        assert dialog.combo.append_text.call_args_list == [
            call("PNG"),
            call("JPEG"),
            call("WEBP"),
        ]

    @pytest.mark.parametrize("make_iterable", ITERABLE_KINDS)
    def test_any_iterable_of_choices_is_accepted(
        self, make_iterable: Callable[[List[str]], Iterable[str]], context: AppContext
    ) -> None:
        """``choices`` is documented as an ``Iterable``, so one-shot iterators
        must work too."""
        dialog = build_dropdown(
            choices=make_iterable(FORMATS), default_choice="JPEG", context=context
        )

        assert dialog.combo.append_text.call_args_list == [
            call("PNG"),
            call("JPEG"),
            call("WEBP"),
        ]
        dialog.combo.set_active.assert_called_once_with(1)

    @pytest.mark.parametrize(
        ("default_choice", "expected_index"),
        [
            pytest.param("PNG", 0, id="first"),
            pytest.param("JPEG", 1, id="middle"),
            pytest.param("WEBP", 2, id="last"),
        ],
    )
    def test_default_choice_is_selected_by_index(
        self, default_choice: str, expected_index: int, context: AppContext
    ) -> None:
        """The default is looked up in the choices and activated."""
        dialog = build_dropdown(default_choice=default_choice, context=context)

        dialog.combo.set_active.assert_called_once_with(expected_index)

    @pytest.mark.parametrize(
        "default_choice",
        [
            pytest.param("GIF", id="not-in-choices"),
            pytest.param(None, id="none"),
            pytest.param("", id="empty"),
            pytest.param("png", id="different-case"),
        ],
    )
    def test_missing_or_unknown_default_selects_the_first_choice(
        self, default_choice: Optional[str], context: AppContext
    ) -> None:
        """Without a usable default the first entry is activated."""
        dialog = build_dropdown(default_choice=default_choice, context=context)

        dialog.combo.set_active.assert_called_once_with(0)

    def test_duplicate_choices_select_the_first_match(
        self, context: AppContext
    ) -> None:
        """A repeated entry resolves to its first position."""
        dialog = build_dropdown(
            choices=["PNG", "JPEG", "PNG"], default_choice="PNG", context=context
        )

        dialog.combo.set_active.assert_called_once_with(0)

    @pytest.mark.parametrize("default_choice", ["PNG", None])
    def test_no_choices_means_nothing_is_appended_or_selected(
        self, default_choice: Optional[str], context: AppContext
    ) -> None:
        """An empty list leaves the combo box empty, with or without a default."""
        dialog = build_dropdown(
            choices=[], default_choice=default_choice, context=context
        )

        dialog.combo.append_text.assert_not_called()
        dialog.combo.set_active.assert_not_called()

    def test_buttons_are_cancel_and_ok_by_default(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Cancel comes first, then the default OK label."""
        dialog = build_dropdown(context=context)

        dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "_OK", fake_gtk.ResponseType.OK
        )

    @pytest.mark.parametrize("empty_label", ["", None], ids=["empty", "none"])
    def test_empty_ok_label_falls_back_to_the_default(
        self, fake_gtk: ModuleType, empty_label: Optional[str], context: AppContext
    ) -> None:
        """An empty custom label is replaced by 'OK'."""
        dialog = build_dropdown(ok_button_label=empty_label, context=context)

        dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "_OK", fake_gtk.ResponseType.OK
        )

    def test_custom_ok_label_is_used(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """A custom label replaces 'OK' on the confirm button."""
        dialog = build_dropdown(ok_button_label="Start", context=context)

        dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "Start", fake_gtk.ResponseType.OK
        )

    def test_extra_keyword_arguments_reach_the_gtk_dialog(
        self, context: AppContext
    ) -> None:
        """Window options such as ``flags`` are forwarded."""
        dialog = build_dropdown(flags=0, title="Pick", context=context)

        assert dialog.init_kwargs == {"flags": 0, "title": "Pick"}

    def test_label_and_layout(self, context: AppContext) -> None:
        """The prompt sits above the combo box; the dialog gets its size."""
        dialog = build_dropdown(width=300, height=200, context=context)

        assert dialog.label.init_kwargs == {"xalign": 0}
        dialog.label.set_markup.assert_called_once_with("Choose output format:")
        assert dialog.box.init_kwargs == {"spacing": 8}
        assert dialog.box.pack_start.call_args_list == [
            call(dialog.label, False, False, 0),
            call(dialog.combo, False, False, 0),
        ]
        dialog.get_content_area.return_value.add.assert_called_once_with(dialog.box)
        dialog.set_default_size.assert_called_once_with(300, 200)
        dialog.show_all.assert_called_once_with()

    def test_default_size(self, context: AppContext) -> None:
        """Without size arguments the dialog is 360 by 120."""
        dialog = build_dropdown(context=context)

        dialog.set_default_size.assert_called_once_with(360, 120)

    def test_key_presses_in_the_combo_box_are_handled_by_the_dialog(
        self, context: AppContext
    ) -> None:
        """The combo box reports its key events to ``_on_combo_key_press``."""
        dialog = build_dropdown(context=context)

        dialog.combo.connect.assert_called_once_with(
            "key-press-event", dialog._on_combo_key_press
        )

    @pytest.mark.parametrize("key_name", ["KEY_Return", "KEY_KP_Enter"])
    def test_enter_keys_answer_ok_and_stop_the_event(
        self,
        fake_gtk: ModuleType,
        fake_gdk: ModuleType,
        key_event: Callable[[int], SimpleNamespace],
        key_name: str,
        context: AppContext,
    ) -> None:
        """Enter confirms the dialog instead of opening the drop-down list."""
        dialog = build_dropdown(context=context)

        handled = dialog._on_combo_key_press(
            dialog.combo, key_event(getattr(fake_gdk, key_name))
        )

        assert handled is True
        dialog.response.assert_called_once_with(fake_gtk.ResponseType.OK)

    @pytest.mark.parametrize("keyval", OTHER_KEYS)
    def test_other_keys_keep_their_default_behaviour(
        self,
        key_event: Callable[[int], SimpleNamespace],
        keyval: int,
        context: AppContext,
    ) -> None:
        """Any other key is left to GTK, in particular Space and the arrows."""
        dialog = build_dropdown(context=context)

        handled = dialog._on_combo_key_press(dialog.combo, key_event(keyval))

        assert handled is False
        dialog.response.assert_not_called()

    @pytest.mark.parametrize("active_text", ["JPEG", None])
    def test_get_selected_returns_the_active_text(
        self, active_text: Optional[str], context: AppContext
    ) -> None:
        """The selection is read from the combo box; ``None`` means no selection."""
        dialog = build_dropdown(context=context)
        dialog.combo.get_active_text.return_value = active_text

        assert dialog.get_selected() == active_text


class TestSelectDropdownDialogWindow:
    """The dropdown dialog wrapper."""

    def test_options_reach_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Label, choices, default, button label and size are forwarded."""
        window = SelectDropdownDialogWindow(
            context,
            "Pick one:",
            FORMATS,
            default_choice="JPEG",
            ok_button_label="Start",
            width=300,
            height=200,
            title="Format",
        )

        assert window.init_kwargs == {"title": "Format"}
        dialog = window.dialog
        dialog.label.set_markup.assert_called_once_with("Pick one:")
        assert dialog.combo.append_text.call_args_list == [
            call(name) for name in FORMATS
        ]
        dialog.combo.set_active.assert_called_once_with(1)
        dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "Start", fake_gtk.ResponseType.OK
        )
        dialog.set_default_size.assert_called_once_with(300, 200)

    def test_defaults(self, fake_gtk: ModuleType, context: AppContext) -> None:
        """Without options the first choice is active and the label is 'OK'."""
        window = SelectDropdownDialogWindow(context, "Pick one:", FORMATS)

        window.dialog.combo.set_active.assert_called_once_with(0)
        window.dialog.add_buttons.assert_called_once_with(
            "Cancel", fake_gtk.ResponseType.CANCEL, "_OK", fake_gtk.ResponseType.OK
        )
        window.dialog.set_default_size.assert_called_once_with(360, 120)

    @pytest.mark.parametrize("make_iterable", ITERABLE_KINDS)
    def test_any_iterable_of_choices_is_accepted(
        self, make_iterable: Callable[[List[str]], Iterable[str]], context: AppContext
    ) -> None:
        """The wrapper passes ``choices`` on untouched, whatever its type."""
        window = SelectDropdownDialogWindow(
            context, "Pick one:", make_iterable(FORMATS), default_choice="WEBP"
        )

        assert window.dialog.combo.append_text.call_args_list == [
            call(name) for name in FORMATS
        ]
        window.dialog.combo.set_active.assert_called_once_with(2)

    def test_get_selected_delegates_to_the_dialog(self, context: AppContext) -> None:
        """The wrapper returns what the combo box reports."""
        window = SelectDropdownDialogWindow(context, "Pick one:", FORMATS)
        window.dialog.combo.get_active_text.return_value = "WEBP"

        assert window.get_selected() == "WEBP"

    def test_window_icon_is_loaded_through_the_base_class(
        self, icon_file: Path, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """``icon_path`` is accepted as a keyword and handled by ``DialogWindow``."""
        SelectDropdownDialogWindow(
            context, "Pick one:", FORMATS, icon_path=str(icon_file)
        )

        fake_pixbuf.Pixbuf.new_from_file.assert_called_once_with(str(icon_file))

    def test_run_and_destroy_use_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Running returns the dialog response; destroying removes both widgets."""
        window = SelectDropdownDialogWindow(context, "Pick one:", FORMATS)
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == fake_gtk.ResponseType.OK
        window.destroy()

        assert window.dialog.destroy_calls == 1
        assert window.destroy_calls == 1


class TestErrorDialogWithoutDetails:
    """An error dialog that only has a message."""

    def test_only_the_ok_button_exists(
        self,
        fake_gtk: ModuleType,
        record_widgets: Callable[..., Dict[str, List[SimpleNamespace]]],
        context: AppContext,
    ) -> None:
        """Copy and report buttons and the expander need details to show."""
        created = record_widgets("Button", "Expander")

        dialog = build_error(context=context)

        assert created["Button"] == []
        assert created["Expander"] == []
        assert "copy_confirmation" not in vars(dialog)
        dialog.get_action_area.assert_not_called()
        dialog.add_button.assert_called_once_with("_OK", fake_gtk.ResponseType.OK)

    def test_dialog_is_modal_but_does_not_cover_other_windows(
        self, context: AppContext
    ) -> None:
        """The user can work in another window while the error is open."""
        dialog = build_error(context=context)

        dialog.set_modal.assert_called_once_with(True)
        dialog.set_keep_above.assert_not_called()

    def test_signals_are_connected(self, context: AppContext) -> None:
        """Response and key presses are routed to the dialog's own handlers."""
        dialog = build_error(context=context)

        assert dialog.connect.call_args_list == [
            call("key-press-event", ANY),
            call("response", dialog._on_response),
        ]

    def test_message_label_is_bold_wrapped_text(self, context: AppContext) -> None:
        """The message appears bold, left aligned and wrapped."""
        dialog = build_error(message="Conversion failed", context=context)

        dialog.label.set_markup.assert_called_once_with(
            "<span weight='bold'>Conversion failed</span>"
        )
        dialog.label.set_xalign.assert_called_once_with(0)
        dialog.label.set_line_wrap.assert_called_once_with(True)
        for margin_setter in (
            dialog.label.set_margin_top,
            dialog.label.set_margin_start,
            dialog.label.set_margin_end,
        ):
            margin_setter.assert_called_once_with(8)

    def test_layout_and_size(self, context: AppContext) -> None:
        """Only the message is packed; the dialog gets its size and is shown."""
        dialog = build_error(width=500, height=250, context=context)

        assert dialog.box.init_kwargs == {"spacing": 8}
        assert dialog.box.pack_start.call_args_list == [
            call(dialog.label, False, False, 0)
        ]
        content_area = dialog.get_content_area.return_value
        content_area.pack_start.assert_called_once_with(dialog.box, True, True, 0)
        dialog.set_default_size.assert_called_once_with(500, 250)
        dialog.show_all.assert_called_once_with()

    def test_default_size(self, context: AppContext) -> None:
        """The internal dialog defaults to 400 by 152."""
        dialog = build_error(context=context)

        dialog.set_default_size.assert_called_once_with(400, 152)

    @pytest.mark.parametrize("message", MARKUP_BREAKING_MESSAGES)
    def test_message_is_valid_markup_for_awkward_text(
        self, message: str, shown_text: Callable[[MagicMock], str], context: AppContext
    ) -> None:
        """Awkward characters in the message must not break the label markup.

        GTK renders an empty label for invalid markup, so '&' and '<' (as in a
        file name) have to reach ``set_markup`` escaped.
        """
        dialog = build_error(message=message, context=context)

        assert shown_text(dialog.label) == message

    def test_message_stays_bold_for_plain_text(
        self, parse_markup: Callable[[str], ElementTree.Element], context: AppContext
    ) -> None:
        """Plain text is wrapped in a bold span."""
        dialog = build_error(message="Plain text", context=context)

        root = parse_markup(dialog.label.set_markup.call_args.args[0])

        span = root.find("span")
        assert span is not None
        assert span.get("weight") == "bold"
        assert span.text == "Plain text"


class TestErrorDialogWithDetails:
    """An error dialog with expandable details and copy/report buttons."""

    DETAILS = "Traceback (most recent call last):\n  File 'x.py', line 1"

    @pytest.fixture
    def widgets(
        self, record_widgets: Callable[..., Dict[str, List[SimpleNamespace]]]
    ) -> Dict[str, List[SimpleNamespace]]:
        """Record the widgets a details dialog creates.

        Args:
            record_widgets: Fixture that patches widget classes.

        Returns:
            Dict[str, List[SimpleNamespace]]: Records per widget class name.
        """
        return record_widgets(
            "Button", "Expander", "ScrolledWindow", "TextView", "VBox"
        )

    def test_copy_and_report_buttons_are_added_to_the_action_area(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Two buttons with the default labels are packed and shown."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        copy_button, report_button = (record.widget for record in widgets["Button"])
        assert [record.kwargs for record in widgets["Button"]] == [
            {"label": "_Copy Error", "use_underline": True},
            {"label": "_Report Error", "use_underline": True},
        ]
        assert dialog.get_action_area.return_value.pack_start.call_args_list == [
            call(copy_button, False, False, 0),
            call(report_button, False, False, 0),
        ]
        copy_button.show.assert_called_once_with()
        report_button.show.assert_called_once_with()

    def test_buttons_work_on_the_details(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """The details are what is copied and reported."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        copy_button, report_button = (record.widget for record in widgets["Button"])
        copy_button.connect.assert_called_once_with(
            "clicked", dialog._copy_to_clipboard, self.DETAILS
        )
        report_button.connect.assert_called_once_with(
            "clicked", dialog._report_error_to_github, self.DETAILS
        )

    def test_details_are_in_an_expanded_scrolled_text_view(
        self,
        widgets: Dict[str, List[SimpleNamespace]],
        fake_gtk: ModuleType,
        context: AppContext,
    ) -> None:
        """The details sit in a wrapped, read-only text view in a scroll area."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        expander = widgets["Expander"][0].widget
        details_view = widgets["TextView"][0].widget
        scrolled_window = widgets["ScrolledWindow"][0].widget
        assert widgets["Expander"][0].kwargs == {"label": "Technical details"}
        expander.set_expanded.assert_called_once_with(True)
        details_view.get_accessible.return_value.set_name.assert_called_once_with(
            "Technical details"
        )
        details_view.set_editable.assert_called_once_with(False)
        details_view.set_accepts_tab.assert_called_once_with(False)
        text_buffer = details_view.get_buffer()
        text_buffer.place_cursor.assert_called_once_with(text_buffer.get_start_iter())
        details_view.set_wrap_mode.assert_called_once_with(fake_gtk.WrapMode.WORD_CHAR)
        scrolled_window.set_policy.assert_called_once_with(
            fake_gtk.PolicyType.AUTOMATIC, fake_gtk.PolicyType.AUTOMATIC
        )
        scrolled_window.set_min_content_height.assert_called_once_with(256)
        scrolled_window.set_can_focus.assert_called_once_with(False)
        scrolled_window.set_vexpand.assert_called_once_with(True)
        scrolled_window.add.assert_called_once_with(details_view)
        expander.add.assert_called_once_with(scrolled_window)
        assert dialog.box.pack_start.call_args_list == [
            call(dialog.label, False, False, 0),
            call(expander, True, True, 0),
            call(dialog.copy_confirmation, False, False, 0),
        ]

    @pytest.mark.parametrize(
        "details",
        [
            "a < b && c > d",
            "<module> failed: R&D plan.pdf",
            "Error: 'quoted' and \"double\" text",
            "</span><b>injected</b>",
        ],
        ids=["comparison", "angle-and-ampersand", "quotes", "markup-looking"],
    )
    def test_details_are_displayed_literally(
        self,
        widgets: Dict[str, List[SimpleNamespace]],
        details: str,
        context: AppContext,
    ) -> None:
        """Details are shown literally, never interpreted as markup."""
        build_error(error_details=details, context=context)

        details_view = widgets["TextView"][0].widget
        details_view.get_buffer().set_text.assert_called_once_with(details)

    def test_copy_confirmation_label_is_hidden_until_needed(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """The confirmation exists, shows the default text and is not auto shown."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        assert dialog.copy_confirmation.init_kwargs == {
            "label": "Error details copied to clipboard"
        }
        dialog.copy_confirmation.set_no_show_all.assert_called_once_with(True)

    def test_details_do_not_change_the_message_label(self, context: AppContext) -> None:
        """Details never leak into the bold message."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        dialog.label.set_markup.assert_called_once_with(
            "<span weight='bold'>Something failed</span>"
        )


class TestCopyToClipboard:
    """The copy button handler."""

    DETAILS = "Error: boom"

    def test_text_is_copied_and_stored(
        self, fake_gtk: ModuleType, fake_gdk: ModuleType, context: AppContext
    ) -> None:
        """The text goes to the clipboard and is persisted for after exit."""
        dialog = build_error(error_details=self.DETAILS, context=context)

        dialog._copy_to_clipboard(None, "text to copy")

        fake_gtk.Clipboard.get.assert_called_once_with(fake_gdk.SELECTION_CLIPBOARD)
        clipboard = fake_gtk.Clipboard.get.return_value
        clipboard.set_text.assert_called_once_with("text to copy", -1)
        clipboard.store.assert_called_once_with()

    def test_confirmation_is_shown_and_stays(
        self, fake_glib: ModuleType, context: AppContext
    ) -> None:
        """Nobody has to read the confirmation before it disappears."""
        dialog = build_error(error_details=self.DETAILS, context=context)
        dialog.copy_confirmation.show.assert_not_called()

        dialog._copy_to_clipboard(None, "text to copy")

        dialog.copy_confirmation.show.assert_called_once_with()
        dialog.copy_confirmation.hide.assert_not_called()
        fake_glib.timeout_add.assert_not_called()

    def test_every_copy_is_announced_to_screen_readers(
        self, context: AppContext
    ) -> None:
        """A second click is confirmed too, although the label is already there."""
        dialog = build_error(error_details=self.DETAILS, context=context)
        dialog.copy_confirmation.get_text.return_value = "Copied"

        dialog._copy_to_clipboard(None, "text to copy")
        dialog._copy_to_clipboard(None, "text to copy")

        accessible = dialog.copy_confirmation.get_accessible.return_value
        assert accessible.emit.call_args_list == [call("announcement", "Copied")] * 2

    def test_old_atk_without_announcements_is_tolerated(
        self, context: AppContext
    ) -> None:
        """The confirmation is still shown where nothing can be announced."""
        dialog = build_error(error_details=self.DETAILS, context=context)
        accessible = dialog.copy_confirmation.get_accessible.return_value
        accessible.emit.side_effect = TypeError("unknown signal name: announcement")

        dialog._copy_to_clipboard(None, "text to copy")

        dialog.copy_confirmation.show.assert_called_once_with()

    def test_failure_to_store_falls_back_to_a_plain_copy(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """If persisting fails, a second clipboard handle gets the text."""
        dialog = build_error(error_details=self.DETAILS, context=context)
        persisting_clipboard = MagicMock(name="persisting-clipboard")
        persisting_clipboard.store.side_effect = RuntimeError("no clipboard manager")
        plain_clipboard = MagicMock(name="plain-clipboard")
        fake_gtk.Clipboard.get.side_effect = [persisting_clipboard, plain_clipboard]

        dialog._copy_to_clipboard(None, "text to copy")

        plain_clipboard.set_text.assert_called_once_with("text to copy", -1)
        dialog.copy_confirmation.show.assert_called_once_with()

    def test_failure_to_set_the_text_also_falls_back(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """An error while copying is retried once with a fresh clipboard."""
        dialog = build_error(error_details=self.DETAILS, context=context)
        first_clipboard = MagicMock(name="first-clipboard")
        first_clipboard.set_text.side_effect = RuntimeError("display closed")
        second_clipboard = MagicMock(name="second-clipboard")
        fake_gtk.Clipboard.get.side_effect = [first_clipboard, second_clipboard]

        dialog._copy_to_clipboard(None, "text to copy")

        second_clipboard.set_text.assert_called_once_with("text to copy", -1)


class TestReportToGithub:
    """The report button handler."""

    @pytest.fixture
    def openers(self, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
        """Replace everything that could open a browser.

        Args:
            monkeypatch: Pytest fixture used to patch the standard library.

        Returns:
            SimpleNamespace: ``popen`` and ``browser_open`` mocks.
        """
        popen = MagicMock(name="Popen")
        browser_open = MagicMock(name="webbrowser.open", return_value=True)
        monkeypatch.setattr(subprocess, "Popen", popen)
        monkeypatch.setattr(webbrowser, "open", browser_open)
        return SimpleNamespace(popen=popen, browser_open=browser_open)

    @pytest.fixture
    def dialog(self, context: AppContext) -> dialogs._ErrorDialog:
        """Build an error dialog with details.

        Returns:
            dialogs._ErrorDialog: The new dialog.
        """
        return build_error(error_details="Error: boom", context=context)

    def test_xdg_open_is_started_with_the_issues_url(
        self,
        dialog: dialogs._ErrorDialog,
        openers: SimpleNamespace,
        fake_gtk: ModuleType,
    ) -> None:
        """Normally only ``xdg-open`` runs, silently and without a shell."""
        dialog._report_error_to_github(None, "Error: boom")

        openers.popen.assert_called_once_with(
            ["xdg-open", GITHUB_ISSUES_URL],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        openers.browser_open.assert_not_called()
        fake_gtk.Clipboard.get.assert_not_called()

    @pytest.mark.parametrize(
        "failure",
        [
            pytest.param(FileNotFoundError("xdg-open"), id="xdg-open-missing"),
            pytest.param(subprocess.SubprocessError("failed"), id="subprocess-error"),
        ],
    )
    def test_webbrowser_is_used_when_xdg_open_cannot_start(
        self,
        dialog: dialogs._ErrorDialog,
        openers: SimpleNamespace,
        fake_gtk: ModuleType,
        failure: Exception,
    ) -> None:
        """The Python ``webbrowser`` module is the second attempt."""
        openers.popen.side_effect = failure

        dialog._report_error_to_github(None, "Error: boom")

        openers.browser_open.assert_called_once_with(GITHUB_ISSUES_URL)
        fake_gtk.Clipboard.get.assert_not_called()

    def test_url_is_copied_when_no_browser_can_be_opened(
        self,
        dialog: dialogs._ErrorDialog,
        openers: SimpleNamespace,
        fake_gtk: ModuleType,
        fake_gdk: ModuleType,
    ) -> None:
        """As a last resort the issues URL is put on the clipboard."""
        openers.popen.side_effect = FileNotFoundError("xdg-open")
        openers.browser_open.side_effect = webbrowser.Error("no runnable browser")

        dialog._report_error_to_github(None, "Error: boom")

        fake_gtk.Clipboard.get.assert_called_once_with(fake_gdk.SELECTION_CLIPBOARD)
        clipboard = fake_gtk.Clipboard.get.return_value
        clipboard.set_text.assert_called_once_with(GITHUB_ISSUES_URL, -1)
        clipboard.store.assert_called_once_with()

    def test_failing_clipboard_fallback_is_suppressed(
        self,
        dialog: dialogs._ErrorDialog,
        openers: SimpleNamespace,
        fake_gtk: ModuleType,
    ) -> None:
        """Even the last fallback may fail without raising."""
        openers.popen.side_effect = FileNotFoundError("xdg-open")
        openers.browser_open.side_effect = webbrowser.Error("no runnable browser")
        fake_gtk.Clipboard.get.side_effect = RuntimeError("no display")

        dialog._report_error_to_github(None, "Error: boom")

        fake_gtk.Clipboard.get.assert_called_once()

    def test_url_is_copied_when_webbrowser_reports_that_nothing_was_launched(
        self,
        dialog: dialogs._ErrorDialog,
        openers: SimpleNamespace,
        fake_gtk: ModuleType,
    ) -> None:
        """``webbrowser.open`` returns ``False`` instead of raising when no browser
        starts, and the user must still get the URL."""
        openers.popen.side_effect = FileNotFoundError("xdg-open")
        openers.browser_open.return_value = False

        dialog._report_error_to_github(None, "Error: boom")

        fake_gtk.Clipboard.get.return_value.set_text.assert_called_once_with(
            GITHUB_ISSUES_URL, -1
        )

    def test_issues_url_matches_the_project_url(self) -> None:
        """The hard-coded URL belongs to the published project."""
        from simplyconvertfile import APP_URL

        assert GITHUB_ISSUES_URL == f"{APP_URL}/issues"


class TestErrorDialogEvents:
    """Keyboard and response handling of the error dialog."""

    def test_enter_is_left_to_the_focused_button(self, context: AppContext) -> None:
        """Enter presses what has the focus, and OK has it when the dialog opens."""
        dialog = build_error(context=context)

        connected = [call_.args[0] for call_ in dialog.connect.call_args_list]
        assert connected.count("key-press-event") == 1
        dialog.get_widget_for_response.return_value.grab_focus.assert_called_once()

    def test_ok_response_destroys_the_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Answering OK closes and destroys the dialog."""
        dialog = build_error(context=context)

        dialog._on_response(dialog, fake_gtk.ResponseType.OK)

        assert dialog.destroy_calls == 1

    @pytest.mark.parametrize(
        "response_name", ["CANCEL", "DELETE_EVENT", "NONE", "YES", "CLOSE"]
    )
    def test_other_responses_leave_the_dialog_alone(
        self, fake_gtk: ModuleType, response_name: str, context: AppContext
    ) -> None:
        """Only OK triggers the explicit destroy."""
        dialog = build_error(context=context)

        dialog._on_response(dialog, getattr(fake_gtk.ResponseType, response_name))

        assert dialog.destroy_calls == 0


class TestErrorDialogWindow:
    """The error dialog wrapper."""

    def test_defaults(self, context: AppContext) -> None:
        """Without options the wrapper builds a 600 by 400 details-less dialog."""
        window = ErrorDialogWindow(context, "Something failed")

        assert window.init_kwargs == {}
        window.dialog.set_default_size.assert_called_once_with(600, 400)
        window.dialog.label.set_markup.assert_called_once_with(
            "<span weight='bold'>Something failed</span>"
        )

    def test_options_reach_the_inner_dialog(
        self,
        record_widgets: Callable[..., Dict[str, List[SimpleNamespace]]],
        context: AppContext,
    ) -> None:
        """Details and size are forwarded to ``_ErrorDialog``."""
        created = record_widgets("TextView")

        window = ErrorDialogWindow(
            context,
            "Something failed",
            error_details="Error: boom",
            width=700,
            height=500,
            title="Error",
        )

        assert window.init_kwargs == {"title": "Error"}
        details_view = created["TextView"][0].widget
        details_view.get_buffer().set_text.assert_called_once_with("Error: boom")
        window.dialog.set_default_size.assert_called_once_with(700, 500)

    def test_window_icon_is_loaded_through_the_base_class(
        self, icon_file: Path, fake_pixbuf: ModuleType, context: AppContext
    ) -> None:
        """``icon_path`` is accepted as a keyword and handled by ``DialogWindow``."""
        ErrorDialogWindow(context, "Something failed", icon_path=str(icon_file))

        fake_pixbuf.Pixbuf.new_from_file.assert_called_once_with(str(icon_file))

    def test_run_and_destroy_use_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Running returns the dialog response; destroying removes both widgets."""
        window = ErrorDialogWindow(context, "Something failed")
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == fake_gtk.ResponseType.OK
        window.destroy()

        assert window.dialog.destroy_calls == 1
        assert window.destroy_calls == 1


def label_texts(widgets: Dict[str, List[SimpleNamespace]]) -> List[str]:
    """Read the text of the labels in the order they were created.

    Args:
        widgets: Records of the created widgets.

    Returns:
        List[str]: Markup of each label that has some.
    """
    return [
        record.widget.set_markup.call_args.args[0]
        for record in widgets["Label"]
        if record.widget.set_markup.called
    ]


class TestConversionErrorDialogWindow:
    """The window for a file that could not be converted."""

    @pytest.fixture
    def widgets(
        self, record_widgets: Callable[..., Dict[str, List[SimpleNamespace]]]
    ) -> Dict[str, List[SimpleNamespace]]:
        """Record the widgets the window creates.

        Args:
            record_widgets: Fixture that patches widget classes.

        Returns:
            Dict[str, List[SimpleNamespace]]: Records per widget class name.
        """
        return record_widgets("Button", "Expander", "Frame", "Label", "TextView")

    def test_file_hint_and_error_are_shown_literally(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """File names and tool messages are never read as markup."""
        ConversionErrorDialogWindow(context, "A&B.png", "SVG", summary="<boom>")

        heading, *paragraphs = label_texts(widgets)
        assert "Could not convert to SVG" in heading
        assert paragraphs == [
            "A&amp;B.png was not converted.",
            context.text.Errors.CONVERSION_ERROR_HINT,
            "What went wrong:",
            "&lt;boom&gt;",
        ]

    def test_long_names_wrap_instead_of_widening_the_window(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """A name without spaces breaks between letters."""
        ConversionErrorDialogWindow(context, "A" * 200, "SVG", summary="boom")

        for record in widgets["Label"]:
            if record.widget.set_markup.called:
                record.widget.set_line_wrap_mode.assert_called_once_with(
                    dialogs.Pango.WrapMode.WORD_CHAR
                )

    def test_unknown_error_leaves_the_box_out(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """No empty box, no label for it and no empty details."""
        ConversionErrorDialogWindow(context, "A.png", "SVG")

        assert widgets["Expander"] == []
        assert widgets["Frame"] == []
        assert "What went wrong:" not in label_texts(widgets)

    def test_details_start_closed_and_everything_is_copied(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Copying includes the error although the details do not repeat it."""
        window = ConversionErrorDialogWindow(
            context,
            "A.png",
            "SVG",
            summary="boom",
            details="vtracer A.png",
            copy_content="boom\nvtracer A.png",
        )

        widgets["Expander"][0].widget.set_expanded.assert_called_once_with(False)
        copy_button, report_button = (record.widget for record in widgets["Button"])
        copy_button.connect.assert_called_once_with(
            "clicked", window.dialog._copy_to_clipboard, "boom\nvtracer A.png"
        )
        report_button.connect.assert_called_once_with(
            "clicked", window.dialog._report_error_to_github, "boom\nvtracer A.png"
        )

    def test_close_button_has_the_focus(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Enter dismisses the window."""
        window = ConversionErrorDialogWindow(context, "A.png", "SVG")

        window.dialog.add_button.assert_called_once_with(
            "C_lose", fake_gtk.ResponseType.OK
        )
        close_button = window.dialog.get_widget_for_response.return_value
        close_button.grab_focus.assert_called_once_with()


class TestMissingToolDialogWindow:
    """The window that explains how to install missing tools."""

    COMMAND = "sudo apt install rar"

    @pytest.fixture
    def widgets(
        self, record_widgets: Callable[..., Dict[str, List[SimpleNamespace]]]
    ) -> Dict[str, List[SimpleNamespace]]:
        """Record the widgets the window creates.

        Args:
            record_widgets: Fixture that patches widget classes.

        Returns:
            Dict[str, List[SimpleNamespace]]: Records per widget class name.
        """
        return record_widgets("Button", "Expander", "Label", "TextView")

    def test_steps_are_shown_in_order(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Heading, explanation and three numbered steps."""
        MissingToolDialogWindow(context, ["rar"], install_command=self.COMMAND)

        heading, explanation, *steps = label_texts(widgets)
        assert "Install rar to continue" in heading
        assert explanation == context.text.Errors.MISSING_TOOL_EXPLANATION
        assert [step[:2] for step in steps] == ["1.", "2.", "3."]

    def test_command_has_its_own_named_box(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """The command can be selected and a screen reader knows what it is."""
        MissingToolDialogWindow(context, ["rar"], install_command=self.COMMAND)

        command_view = widgets["TextView"][0].widget
        command_view.get_buffer().set_text.assert_called_once_with(self.COMMAND)
        command_view.set_editable.assert_called_once_with(False)
        command_view.get_accessible.return_value.set_name.assert_called_once_with(
            "Install command"
        )

    def test_copy_button_copies_the_command_and_has_the_focus(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Copying is the first thing to do, and there is nothing to report."""
        window = MissingToolDialogWindow(context, ["rar"], install_command=self.COMMAND)

        (record,) = widgets["Button"]
        assert record.kwargs == {"label": "_Copy Command", "use_underline": True}
        record.widget.connect.assert_called_once_with(
            "clicked", window.dialog._copy_to_clipboard, self.COMMAND
        )
        record.widget.grab_focus.assert_called_once_with()

    def test_technical_details_start_closed(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """The conversion command is there for who wants it."""
        MissingToolDialogWindow(
            context, ["rar"], install_command=self.COMMAND, details="7z x A.7z"
        )

        (expander,) = widgets["Expander"]
        assert expander.kwargs == {"label": "Technical details"}
        expander.widget.set_expanded.assert_called_once_with(False)
        details_view = widgets["TextView"][1].widget
        details_view.get_buffer().set_text.assert_called_once_with("7z x A.7z")

    def test_details_take_the_focus_only_while_open(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Tab skips the text of a closed section."""
        MissingToolDialogWindow(context, ["rar"], details="7z x A.7z")
        expander = widgets["Expander"][0].widget
        details_view = widgets["TextView"][0].widget
        signal, on_toggled = expander.connect.call_args.args

        assert signal == "notify::expanded"
        details_view.set_can_focus.assert_called_once_with(False)
        for is_open in (True, False):
            expander.get_expanded.return_value = is_open
            on_toggled(expander, None)
            details_view.set_can_focus.assert_called_with(is_open)

    def test_without_a_command_only_the_hint_is_shown(
        self,
        widgets: Dict[str, List[SimpleNamespace]],
        fake_gtk: ModuleType,
        context: AppContext,
    ) -> None:
        """No steps and no copy button, so the focus goes to the close button."""
        window = MissingToolDialogWindow(
            context, ["A"], manual_hints=["Please install <A> manually."]
        )

        assert label_texts(widgets)[2:] == ["Please install &lt;A&gt; manually."]
        assert widgets["Button"] == []
        window.dialog.add_button.assert_called_once_with(
            "C_lose", fake_gtk.ResponseType.OK
        )
        close_button = window.dialog.get_widget_for_response.return_value
        close_button.grab_focus.assert_called_once_with()

    def test_every_tool_is_named_literally(
        self, widgets: Dict[str, List[SimpleNamespace]], context: AppContext
    ) -> None:
        """Tool names come from the user's rules and may contain anything."""
        MissingToolDialogWindow(context, ["A&B", "C"], install_command=self.COMMAND)

        assert "Install A&amp;B, C to continue" in label_texts(widgets)[0]

    def test_run_and_destroy_use_the_inner_dialog(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Running returns the dialog response; destroying removes both widgets."""
        window = MissingToolDialogWindow(context, ["rar"])
        window.dialog.run.return_value = fake_gtk.ResponseType.OK

        assert window.run() == fake_gtk.ResponseType.OK
        window.destroy()

        assert window.dialog.destroy_calls == 1
        assert window.destroy_calls == 1


def build_dangerous(
    context: AppContext, **overrides: Any
) -> dialogs._DangerousCommandDialog:
    """Create a dangerous command dialog with sensible defaults.

    Args:
        **overrides: Constructor arguments replacing the defaults.

    Returns:
        dialogs._DangerousCommandDialog: The new dialog.
    """
    options: Dict[str, Any] = {"message": "Reason: file deletion", "command": "rm x"}
    options.update(overrides)
    return dialogs._DangerousCommandDialog(context, **options)


class TestDangerousCommandDialog:
    """The confirmation dialog for dangerous commands."""

    def test_buttons_are_cancel_and_continue_anyway(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Cancel is offered first and 'Continue Anyway' answers YES."""
        dialog = build_dangerous(context=context)

        dialog.add_buttons.assert_called_once_with(
            "Cancel",
            fake_gtk.ResponseType.CANCEL,
            "Continue Anyway",
            fake_gtk.ResponseType.YES,
        )

    def test_continue_button_gets_the_destructive_style(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The risky choice is painted red through the style class."""
        dialog = build_dangerous(context=context)

        dialog.get_widget_for_response.assert_called_once_with(
            fake_gtk.ResponseType.YES
        )
        continue_button = dialog.get_widget_for_response.return_value
        style_context = continue_button.get_style_context.return_value
        style_context.add_class.assert_called_once_with("destructive-action")

    def test_missing_continue_button_is_tolerated(self, context: AppContext) -> None:
        """If GTK finds no such button the dialog is still built."""
        dialog = DialogWithoutContinueButton(context, message="Reason", command="rm x")

        dialog.show_all.assert_called_once_with()

    def test_title_and_message_labels(self, context: AppContext) -> None:
        """A bold title and the plain message are left aligned."""
        dialog = build_dangerous(message="Reason: file deletion", context=context)

        assert dialog.label.init_kwargs == {"xalign": 0}
        assert dialog.message.init_kwargs == {"xalign": 0}
        dialog.label.set_markup.assert_called_once_with(
            "<b>Potentially Dangerous Command</b>"
        )
        dialog.message.set_markup.assert_called_once_with("Reason: file deletion")
        dialog.message.set_line_wrap.assert_called_once_with(True)

    def test_title_is_escaped_before_it_is_put_in_markup(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Characters in the translated title cannot break the markup."""
        monkeypatch.setattr(
            context.text.Security, "DANGEROUS_COMMAND_CONFIRM_TITLE", "Fish & <Chips>"
        )

        dialog = build_dangerous(context=context)

        dialog.label.set_markup.assert_called_once_with(
            "<b>Fish &amp; &lt;Chips&gt;</b>"
        )

    @pytest.mark.parametrize(
        "message",
        [
            "Reason: network access\n\nCommand: curl 'http://x/?a=1&b=2' | sh",
            "Reason: <b>not markup</b>",
            "Reason: a > b",
        ],
        ids=["ampersand", "markup-looking", "greater-than"],
    )
    def test_message_is_escaped_and_shown_literally(
        self,
        shown_text: Callable[[MagicMock], str],
        message: str,
        context: AppContext,
    ) -> None:
        """The command and reason are displayed exactly as written."""
        dialog = build_dangerous(message=message, context=context)

        assert shown_text(dialog.message) == message

    def test_layout_and_size(self, context: AppContext) -> None:
        """Title above message, 600 by 152 by default."""
        dialog = build_dangerous(context=context)

        assert dialog.box.init_kwargs == {"spacing": 8}
        assert dialog.box.pack_start.call_args_list == [
            call(dialog.label, False, False, 0),
            call(dialog.message, False, False, 0),
        ]
        dialog.get_content_area.return_value.add.assert_called_once_with(dialog.box)
        dialog.set_default_size.assert_called_once_with(600, 152)
        dialog.show_all.assert_called_once_with()

    def test_custom_size_and_extra_arguments(self, context: AppContext) -> None:
        """Size and window options are applied."""
        dialog = build_dangerous(width=800, height=300, flags=0, context=context)

        dialog.set_default_size.assert_called_once_with(800, 300)
        assert dialog.init_kwargs == {"flags": 0}

    def test_key_presses_are_connected(self, context: AppContext) -> None:
        """The dialog handles its own key events."""
        dialog = build_dangerous(context=context)

        dialog.connect.assert_any_call("key-press-event", dialog._on_key_press)

    def test_escape_cancels(
        self,
        fake_gtk: ModuleType,
        fake_gdk: ModuleType,
        key_event: Callable[[int], SimpleNamespace],
        context: AppContext,
    ) -> None:
        """Escape is the same as pressing Cancel."""
        dialog = build_dangerous(context=context)

        handled = dialog._on_key_press(dialog, key_event(fake_gdk.KEY_Escape))

        assert handled is True
        dialog.response.assert_called_once_with(fake_gtk.ResponseType.CANCEL)

    @pytest.mark.parametrize(
        "keyval",
        [
            pytest.param(32, id="space"),
            pytest.param(65289, id="tab"),
            pytest.param(121, id="letter-y"),
            pytest.param(65362, id="arrow-up"),
        ],
    )
    def test_other_keys_are_ignored(
        self,
        key_event: Callable[[int], SimpleNamespace],
        keyval: int,
        context: AppContext,
    ) -> None:
        """No other key answers the dialog."""
        dialog = build_dangerous(context=context)

        handled = dialog._on_key_press(dialog, key_event(keyval))

        assert handled is False
        dialog.response.assert_not_called()


class TestDangerousCommandDialogWindow:
    """The dangerous command dialog wrapper."""

    def test_not_confirmed_before_running(self, context: AppContext) -> None:
        """Nothing is confirmed until the user answers."""
        window = DangerousCommandDialogWindow(context, "Reason", "rm x")

        assert window._confirmed is False

    def test_options_reach_the_inner_dialog(self, context: AppContext) -> None:
        """Message, size and window options are forwarded."""
        window = DangerousCommandDialogWindow(
            context,
            "Reason: file deletion",
            "rm x",
            width=700,
            height=200,
            title="Careful",
        )

        assert window.init_kwargs == {"title": "Careful"}
        window.dialog.message.set_markup.assert_called_once_with(
            "Reason: file deletion"
        )
        window.dialog.set_default_size.assert_called_once_with(700, 200)

    def test_only_yes_confirms(self, fake_gtk: ModuleType, context: AppContext) -> None:
        """'Continue Anyway' returns ``True``."""
        window = DangerousCommandDialogWindow(context, "Reason", "rm x")
        window.dialog.run.return_value = fake_gtk.ResponseType.YES

        assert window.run() is True
        assert window._confirmed is True

    @pytest.mark.parametrize(
        "response_name", ["CANCEL", "NO", "OK", "DELETE_EVENT", "NONE", "CLOSE"]
    )
    def test_every_other_response_declines(
        self, fake_gtk: ModuleType, response_name: str, context: AppContext
    ) -> None:
        """Any answer except YES counts as 'do not run the command'."""
        window = DangerousCommandDialogWindow(context, "Reason", "rm x")
        window.dialog.run.return_value = getattr(fake_gtk.ResponseType, response_name)

        assert window.run() is False
        assert window._confirmed is False

    @pytest.mark.parametrize("response_name", ["YES", "CANCEL"])
    def test_dialog_is_destroyed_after_running(
        self, fake_gtk: ModuleType, response_name: str, context: AppContext
    ) -> None:
        """Both widgets are destroyed exactly once, whatever the answer."""
        window = DangerousCommandDialogWindow(context, "Reason", "rm x")
        window.dialog.run.return_value = getattr(fake_gtk.ResponseType, response_name)

        window.run()

        window.dialog.run.assert_called_once_with()
        assert window.dialog.destroy_calls == 1
        assert window.destroy_calls == 1
