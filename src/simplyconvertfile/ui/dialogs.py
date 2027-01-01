#!/usr/bin/python3
"""
Enhanced dialog components for file conversion UI.

This module provides specialized dialog windows for file conversion operations,
built on top of the base aui framework with improved error handling and user experience.
"""

import contextlib
import subprocess
from typing import Callable, Iterable, Optional, Sequence

from simplyconvertfile.context import AppContext

from .aui import DialogWindow
from .gi import Gdk, GLib, Gtk, Pango
from .keyboard import TypeAhead, close_on_shortcuts

ERROR_DETAILS_HEIGHT = 256
CLOSED_DETAILS_HEIGHT = 128


class _SelectDropdownDialog(Gtk.Dialog):
    """A dialog window with a dropdown menu for selecting options.

    This internal dialog provides a simple interface for users to select from
    a list of predefined choices using a dropdown combo box. It supports
    custom button labels and default selection.

    Attributes:
        box: Main vertical container for dialog elements.
        label: Label widget displaying the selection prompt.
        combo: ComboBoxText widget containing the selectable options.
    """

    def __init__(
        self,
        context: AppContext,
        label: str,
        choices: Iterable[str],
        default_choice: Optional[str],
        ok_button_label: Optional[str] = "",
        width: int = 360,
        height: int = 120,
        **kwargs,
    ):
        """Initialize the dropdown selection dialog.

        Args:
            context: Application services.
            label: Text to display above the dropdown menu.
            choices: Iterable of strings representing available options.
            default_choice: Default selected option (must be in choices).
            ok_button_label: Custom label for OK button (uses default if empty).
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.

        Returns:
            None
        """
        choices = list(choices)
        context.logger.debug(
            "Initializing dropdown selection dialog with {} choices", len(choices)
        )
        super().__init__(**kwargs)
        self.logger = context.logger
        self.text = context.text
        close_on_shortcuts(self)

        self.set_title(context.text.UI.APPLICATION_TITLE)
        ok_label = ok_button_label or context.text.UI.OK_BUTTON_LABEL

        self.add_buttons(
            context.text.UI.CANCEL_BUTTON_LABEL,
            Gtk.ResponseType.CANCEL,
            ok_label,
            Gtk.ResponseType.OK,
        )

        self.box = Gtk.VBox(spacing=8)
        self.label = Gtk.Label(xalign=0)
        self.label.set_markup(label)
        self.label.set_margin_top(8)
        self.label.set_margin_start(8)
        self.label.set_margin_end(8)

        self.combo = Gtk.ComboBoxText()
        self.combo.set_margin_start(8)
        self.combo.set_margin_end(8)
        self.combo.set_margin_bottom(8)

        for choice in choices:
            self.combo.append_text(choice)

        if default_choice and default_choice in choices:
            self.combo.set_active(choices.index(default_choice))
        elif choices:
            self.combo.set_active(0)

        self.type_ahead = TypeAhead(choices)
        self.combo.connect("key-press-event", self._on_combo_key_press)
        # The open list is a menu of its own, which gets the keys instead. GTK
        # consumes them before "key-press-event", so "event" is used.
        for menu in Gtk.Menu.get_for_attach_widget(self.combo):
            menu.connect("event", self._on_list_event)

        self.box.pack_start(self.label, False, False, 0)
        self.box.pack_start(self.combo, False, False, 0)
        self.get_content_area().add(self.box)
        self.set_default_size(width, height)
        self.show_all()

    def _on_combo_key_press(self, widget, event) -> bool:
        """Handle keyboard events on the combo box.

        Prevents Enter key from opening the dropdown and instead triggers
        the OK button response. Space key still opens the dropdown normally.

        Args:
            widget: The combo box widget.
            event: The key press event.

        Returns:
            bool: True to stop event propagation, False to allow default behavior.
        """
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.logger.debug("Enter key pressed in combo box, triggering OK response")
            self.response(Gtk.ResponseType.OK)
            return True

        position = self.type_ahead.find(event)
        if position is None:
            return False

        self.combo.set_active(position)
        return True

    def _on_list_event(self, menu: Gtk.Menu, event: Gdk.Event) -> bool:
        """Highlight the choice being typed while the list is open.

        Args:
            menu: The open list.
            event: Any event of the list.

        Returns:
            bool: True if it was a key used for the search.
        """
        if event.type != Gdk.EventType.KEY_PRESS:
            return False

        position = self.type_ahead.find(event)
        if position is None:
            return False

        menu.select_item(menu.get_children()[position])
        return True

    def get_selected(self) -> Optional[str]:
        """Get the currently selected choice from the dropdown.

        Returns:
            Optional[str]: The selected option text, or None if no selection.
        """
        selected = self.combo.get_active_text()
        self.logger.debug("Dropdown selection retrieved: {}", selected)
        return selected


class SelectDropdownDialogWindow(DialogWindow):
    """Dialog window wrapper for dropdown selection.

    Provides a user-friendly interface for selecting from multiple options
    with proper error handling and consistent styling. Wraps the internal
    _SelectDropdownDialog for enhanced functionality.

    Attributes:
        dialog: Internal _SelectDropdownDialog instance.
    """

    def __init__(
        self,
        context: AppContext,
        label: str,
        choices: Iterable[str],
        default_choice: Optional[str] = None,
        ok_button_label: Optional[str] = None,
        width: int = 360,
        height: int = 120,
        **kwargs,
    ):
        """Initialize the dropdown selection dialog window.

        Args:
            context: Application services.
            label: Text to display above the dropdown menu.
            choices: Iterable of strings representing available options.
            default_choice: Default selected option (must be in choices).
            ok_button_label: Custom label for OK button.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to DialogWindow constructor.

        Returns:
            None
        """
        context.logger.debug("Creating dropdown selection dialog window")
        super().__init__(context, **kwargs)
        self.dialog = _SelectDropdownDialog(
            context,
            label=label,
            choices=choices,
            default_choice=default_choice,
            ok_button_label=ok_button_label,
            width=width,
            height=height,
        )

    def get_selected(self) -> Optional[str]:
        """Get the currently selected choice from the dropdown.

        Returns:
            Optional[str]: The selected option text, or None if no selection.
        """
        selected = self.dialog.get_selected()
        self.logger.debug("Dialog window selection retrieved: {}", selected)
        return selected


class _DetailsDialog(Gtk.Dialog):
    """Base of the windows that explain a problem and offer something to copy.

    Attributes:
        box: Main vertical container for dialog elements.
        copy_confirmation: Label that says the text was copied, hidden until then.
            Only exists after ``_add_copy_confirmation``.
    """

    def __init__(self, context: AppContext, width: int, height: int, **kwargs):
        """Create the empty window.

        Args:
            context: Application services.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.
        """
        super().__init__(**kwargs)
        self.logger = context.logger
        self.text = context.text
        close_on_shortcuts(self)

        self.set_title(context.text.UI.APPLICATION_TITLE)
        self.set_modal(True)
        self.set_default_size(width, height)

        self.box = Gtk.VBox(spacing=8)
        self.get_content_area().pack_start(self.box, True, True, 0)

        self.connect("response", self._on_response)

    def _add_label(self, markup: str) -> Gtk.Label:
        """Add a left aligned label that wraps.

        Args:
            markup: Pango markup to show.

        Returns:
            Gtk.Label: The new label.
        """
        label = self._create_label(markup)
        self.box.pack_start(label, False, False, 0)

        return label

    @staticmethod
    def _create_label(markup: str) -> Gtk.Label:
        """Create a left aligned label that wraps, even inside a long file name.

        Args:
            markup: Pango markup to show.

        Returns:
            Gtk.Label: The new label.
        """
        label = Gtk.Label()
        label.set_markup(markup)
        label.set_margin_top(8)
        label.set_margin_start(8)
        label.set_margin_end(8)
        label.set_xalign(0)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)

        return label

    def _add_heading(self, heading: str) -> None:
        """Add the larger first line of the window.

        Args:
            heading: Plain text of the line.
        """
        self._add_label(
            f"<span weight='bold' size='large'>{GLib.markup_escape_text(heading)}</span>"
        )

    def _add_action_button(
        self, label: str, handler: Callable[[Gtk.Button, str], None], content: str
    ) -> Gtk.Button:
        """Add a button that leaves the window open.

        Args:
            label: Button text, with ``_`` before its Alt shortcut letter.
            handler: Called with the button and the content on a click.
            content: Text the handler works on.

        Returns:
            Gtk.Button: The new button.
        """
        button = Gtk.Button(label=label, use_underline=True)
        button.connect("clicked", handler, content)
        self.get_action_area().pack_start(button, False, False, 0)
        button.show()

        return button

    def _create_text_view(self, content: str, accessible_name: str) -> Gtk.TextView:
        """Create a wrapped text the user can select but not change.

        Args:
            content: Text to show.
            accessible_name: What a screen reader calls the text.

        Returns:
            Gtk.TextView: The new text view.
        """
        text_view = Gtk.TextView()
        text_buffer = text_view.get_buffer()
        text_buffer.set_text(content)
        # The cursor is left at the end, where a screen reader would start.
        text_buffer.place_cursor(text_buffer.get_start_iter())
        text_view.get_accessible().set_name(accessible_name)
        text_view.set_editable(False)
        text_view.set_accepts_tab(False)
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_view.set_left_margin(8)
        text_view.set_right_margin(8)
        text_view.set_top_margin(8)
        text_view.set_bottom_margin(8)

        return text_view

    def _add_details(self, details: str, expanded: bool, min_height: int) -> None:
        """Add the technical details in a section that can be closed.

        Args:
            details: Text of the section.
            expanded: Whether the section starts open.
            min_height: Smallest height of the open section in pixels.
        """
        section_label = self.text.UI.TECHNICAL_DETAILS_LABEL

        expander = Gtk.Expander(label=section_label)
        expander.set_expanded(expanded)
        expander.set_margin_start(8)
        expander.set_margin_end(8)
        expander.set_margin_bottom(8)

        # A label would lay out the whole text at once, which freezes the window
        # for a long batch of errors. A text view does only the visible part.
        details_view = self._create_text_view(details, section_label)

        scrolled_window = Gtk.ScrolledWindow()
        scrolled_window.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled_window.set_min_content_height(min_height)
        scrolled_window.set_margin_top(8)
        scrolled_window.set_can_focus(False)
        scrolled_window.set_vexpand(True)
        scrolled_window.add(details_view)

        # Tab would otherwise reach the text while the section is closed.
        details_view.set_can_focus(expanded)
        expander.connect(
            "notify::expanded",
            lambda *_: details_view.set_can_focus(expander.get_expanded()),
        )

        expander.add(scrolled_window)
        self.box.pack_start(expander, True, True, 0)

    def _add_copy_confirmation(self, message: str) -> None:
        """Add the label that appears once something was copied.

        Args:
            message: Text of the label.
        """
        self.copy_confirmation = Gtk.Label(label=message)
        self.copy_confirmation.set_xalign(0)
        self.copy_confirmation.set_line_wrap(True)
        self.copy_confirmation.set_margin_start(8)
        self.copy_confirmation.set_margin_end(8)
        self.copy_confirmation.set_no_show_all(True)
        self.box.pack_start(self.copy_confirmation, False, False, 0)

    def _copy_to_clipboard(self, button: Gtk.Button, content: str) -> None:
        """Copy a text to the system clipboard and say so.

        Args:
            button: The button that was clicked (unused).
            content: Text to copy.
        """
        self.logger.debug("Copying to clipboard ({} chars)", len(content))
        try:
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(content, -1)
            clipboard.store()
        except Exception:
            self.logger.warning("Advanced clipboard copy failed, using basic copy")
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(content, -1)

        self.copy_confirmation.show()
        self._announce(self.copy_confirmation)

    def _announce(self, label: Gtk.Label) -> None:
        """Have a screen reader read a label that has just appeared.

        Args:
            label: The label to read.
        """
        try:
            label.get_accessible().emit("announcement", label.get_text())
        except TypeError:
            self.logger.debug("This version of ATK has no announcements")

    def _add_error_buttons(self, error_details: str) -> None:
        """Add the buttons that copy and report an error.

        Args:
            error_details: Text to copy.
        """
        self._add_copy_confirmation(self.text.UI.ERROR_DETAILS_COPIED_MESSAGE)
        self._add_action_button(
            self.text.UI.COPY_ERROR_BUTTON_LABEL,
            self._copy_to_clipboard,
            error_details,
        )
        self._add_action_button(
            self.text.UI.REPORT_ERROR_BUTTON_LABEL,
            self._report_error_to_github,
            error_details,
        )

    def _report_error_to_github(self, button, error_details: str) -> None:
        """Open GitHub issues page for error reporting.

        Attempts to open the GitHub issues page for this project using
        the system's default browser. Falls back to copying the URL
        to clipboard if browser opening fails.

        Args:
            button: The button that triggered this action (unused).
            error_details: Error details (unused, kept for consistency).

        Returns:
            None
        """
        github_url = "https://github.com/ThigSchuch/SimplyConvertFile/issues"
        self.logger.debug("Opening GitHub issues page for error reporting")

        try:
            subprocess.Popen(
                ["xdg-open", github_url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.logger.debug("GitHub issues page opened successfully")
        except (FileNotFoundError, subprocess.SubprocessError):
            self.logger.warning("xdg-open failed, trying webbrowser module")
            try:
                import webbrowser

                if not webbrowser.open(github_url):
                    raise RuntimeError("no web browser was started")
                self.logger.debug("GitHub issues page opened via webbrowser")
            except Exception:
                self.logger.warning("Browser opening failed, copying URL to clipboard")
                with contextlib.suppress(Exception):
                    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                    clipboard.set_text(github_url, -1)
                    clipboard.store()
                    self.logger.debug("GitHub URL copied to clipboard as fallback")

    def _on_response(self, dialog, response_id) -> None:
        """Handle dialog response events.

        Processes dialog button clicks and manages dialog lifecycle.
        Currently only handles OK button responses.

        Args:
            dialog: The dialog widget that emitted the response.
            response_id: GTK response identifier.

        Returns:
            None
        """
        self.logger.debug("Error dialog response: {}", response_id)
        if response_id == Gtk.ResponseType.OK:
            self.logger.debug("Error dialog OK button clicked, destroying dialog")
            self.destroy()


class _ErrorDialog(_DetailsDialog):
    """Error dialog with a details section and buttons to copy and report it.

    Attributes:
        label: Label widget displaying the main error message.
    """

    def __init__(
        self,
        context: AppContext,
        message: str,
        error_details: str = "",
        width: int = 400,
        height: int = 152,
        **kwargs,
    ):
        """Initialize the enhanced error dialog.

        Args:
            context: Application services.
            message: Main error message to display (plain text).
            error_details: Detailed error information for expandable section.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.

        Returns:
            None
        """
        context.logger.debug(
            "Initializing error dialog with message: {}",
            message[:50] + "..." if len(message) > 50 else message,
        )
        super().__init__(context, width, height, **kwargs)

        self.label = self._add_label(
            f"<span weight='bold'>{GLib.markup_escape_text(message)}</span>"
        )

        if error_details:
            self._add_details(
                error_details, expanded=True, min_height=ERROR_DETAILS_HEIGHT
            )
            self._add_error_buttons(error_details)

        self.add_button(self.text.UI.OK_BUTTON_LABEL, Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()
        self.get_widget_for_response(Gtk.ResponseType.OK).grab_focus()


class ErrorDialogWindow(DialogWindow):
    """Dialog window wrapper for error display.

    Provides enhanced error reporting with expandable details,
    copy-to-clipboard functionality, and consistent styling.
    Wraps the internal _ErrorDialog for enhanced functionality.

    Attributes:
        dialog: Internal _ErrorDialog instance.
    """

    def __init__(
        self,
        context: AppContext,
        message: str,
        error_details: str = "",
        width: int = 600,
        height: int = 400,
        **kwargs,
    ):
        """Initialize the error dialog window.

        Args:
            context: Application services.
            message: Main error message to display (plain text).
            error_details: Detailed error information for expandable section.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to DialogWindow constructor.

        Returns:
            None
        """
        context.logger.debug("Creating error dialog window")
        super().__init__(context, **kwargs)
        self.dialog = _ErrorDialog(
            context,
            message=message,
            error_details=error_details,
            width=width,
            height=height,
        )


class _ConversionErrorDialog(_DetailsDialog):
    """Says which file could not be converted, why, and what to try."""

    def __init__(
        self,
        context: AppContext,
        file_name: str,
        target_format: str,
        summary: str,
        details: str,
        copy_content: str,
        width: int,
        height: int,
        **kwargs,
    ):
        """Initialize the dialog.

        Args:
            context: Application services.
            file_name: Name of the file that was not converted.
            target_format: Format it should have been converted to.
            summary: The few lines that explain the error, empty if unknown.
            details: What the window does not show above, empty if nothing.
            copy_content: Whole report, for the copy button.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.
        """
        super().__init__(context, width, height, **kwargs)
        messages = self.text.Errors

        self._add_heading(
            messages.CONVERSION_ERROR_HEADING.format(format=target_format)
        )
        for paragraph in (
            messages.CONVERSION_ERROR_FILE.format(file=file_name),
            messages.CONVERSION_ERROR_HINT,
        ):
            self._add_label(GLib.markup_escape_text(paragraph))

        if summary:
            self._add_summary(summary)

        if details:
            self._add_details(details, expanded=False, min_height=CLOSED_DETAILS_HEIGHT)
        self._add_error_buttons(copy_content)

        self.add_button(self.text.UI.CLOSE_BUTTON_LABEL, Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()
        self.get_widget_for_response(Gtk.ResponseType.OK).grab_focus()

    def _add_summary(self, summary: str) -> None:
        """Add the explanation of the error in a box of its own.

        It is a label because a screen reader reads those as the window opens.

        Args:
            summary: The few lines that explain the error.
        """
        self._add_label(
            GLib.markup_escape_text(self.text.Errors.CONVERSION_ERROR_SUMMARY_LABEL)
        )

        summary_label = self._create_label(GLib.markup_escape_text(summary))
        summary_label.set_margin_bottom(8)

        summary_frame = Gtk.Frame()
        summary_frame.set_margin_start(8)
        summary_frame.set_margin_end(8)
        summary_frame.add(summary_label)
        self.box.pack_start(summary_frame, False, False, 0)


class ConversionErrorDialogWindow(DialogWindow):
    """Dialog window wrapper for a file that could not be converted.

    Attributes:
        dialog: Internal _ConversionErrorDialog instance.
    """

    def __init__(
        self,
        context: AppContext,
        file_name: str,
        target_format: str,
        summary: str = "",
        details: str = "",
        copy_content: str = "",
        width: int = 600,
        height: int = 152,
        **kwargs,
    ):
        """Initialize the conversion error window.

        Args:
            context: Application services.
            file_name: Name of the file that was not converted.
            target_format: Format it should have been converted to.
            summary: The few lines that explain the error, empty if unknown.
            details: What the window does not show above, empty if nothing.
            copy_content: Whole report, for the copy button.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to DialogWindow constructor.
        """
        context.logger.debug("Creating conversion error window")
        super().__init__(context, **kwargs)
        self.dialog = _ConversionErrorDialog(
            context,
            file_name=file_name,
            target_format=target_format,
            summary=summary,
            details=details,
            copy_content=copy_content,
            width=width,
            height=height,
        )


class _MissingToolDialog(_DetailsDialog):
    """Explains step by step how to install the tools a conversion needs."""

    def __init__(
        self,
        context: AppContext,
        tools: Sequence[str],
        install_command: str,
        manual_hints: Sequence[str],
        details: str,
        width: int,
        height: int,
        **kwargs,
    ):
        """Initialize the dialog.

        Args:
            context: Application services.
            tools: Names of the missing tools.
            install_command: Command that installs them, empty if none is known.
            manual_hints: One message per tool without an install command.
            details: Text of the technical details section.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.
        """
        super().__init__(context, width, height, **kwargs)
        messages = self.text.Errors

        heading = messages.MISSING_TOOL_HEADING.format(tools=", ".join(tools))
        self._add_heading(heading)
        for paragraph in (messages.MISSING_TOOL_EXPLANATION, *manual_hints):
            self._add_label(GLib.markup_escape_text(paragraph))

        copy_button = None
        if install_command:
            self._add_steps(install_command)
            copy_button = self._add_action_button(
                self.text.UI.COPY_COMMAND_BUTTON_LABEL,
                self._copy_to_clipboard,
                install_command,
            )
            copy_button.get_accessible().set_description(install_command)

        self._add_details(details, expanded=False, min_height=CLOSED_DETAILS_HEIGHT)

        self.add_button(self.text.UI.CLOSE_BUTTON_LABEL, Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()

        first_button = copy_button or self.get_widget_for_response(Gtk.ResponseType.OK)
        first_button.grab_focus()

    def _add_steps(self, install_command: str) -> None:
        """Add the numbered steps, with the command in a box of its own.

        Args:
            install_command: Command that installs the missing tools.
        """
        messages = self.text.Errors

        self._add_label(GLib.markup_escape_text(messages.MISSING_TOOL_COPY_STEP))

        command_view = self._create_text_view(
            install_command, messages.INSTALL_COMMAND_NAME
        )
        command_view.set_monospace(True)

        command_frame = Gtk.Frame()
        command_frame.set_margin_start(8)
        command_frame.set_margin_end(8)
        command_frame.add(command_view)
        self.box.pack_start(command_frame, False, False, 0)

        self._add_copy_confirmation(self.text.UI.INSTALL_COMMAND_COPIED_MESSAGE)

        for step in (messages.MISSING_TOOL_RUN_STEP, messages.MISSING_TOOL_RETRY_STEP):
            self._add_label(GLib.markup_escape_text(step))


class MissingToolDialogWindow(DialogWindow):
    """Dialog window wrapper for missing tools.

    Attributes:
        dialog: Internal _MissingToolDialog instance.
    """

    def __init__(
        self,
        context: AppContext,
        tools: Sequence[str],
        install_command: str = "",
        manual_hints: Sequence[str] = (),
        details: str = "",
        width: int = 600,
        height: int = 152,
        **kwargs,
    ):
        """Initialize the missing tool window.

        Args:
            context: Application services.
            tools: Names of the missing tools.
            install_command: Command that installs them, empty if none is known.
            manual_hints: One message per tool without an install command.
            details: Text of the technical details section.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to DialogWindow constructor.
        """
        context.logger.debug("Creating missing tool window for: {}", tools)
        super().__init__(context, **kwargs)
        self.dialog = _MissingToolDialog(
            context,
            tools=tools,
            install_command=install_command,
            manual_hints=manual_hints,
            details=details,
            width=width,
            height=height,
        )


class _DangerousCommandDialog(Gtk.Dialog):
    """Confirmation dialog for potentially dangerous commands.

    Displays the flagged command and reason, allowing the user to either
    cancel the operation (default) or continue anyway.

    Attributes:
        box: Main vertical container for dialog elements.
    """

    def __init__(
        self,
        context: AppContext,
        message: str,
        command: str,
        width: int = 600,
        height: int = 152,
        **kwargs,
    ):
        """Initialize the dangerous command confirmation dialog.

        Args:
            context: Application services.
            message: Formatted message containing the reason and command details.
            command: The raw command string (for display in details).
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to Gtk.Dialog constructor.

        Returns:
            None
        """
        context.logger.debug("Initializing dangerous command confirmation dialog")
        super().__init__(**kwargs)
        self.logger = context.logger
        self.text = context.text
        close_on_shortcuts(self)

        self.add_buttons(
            context.text.UI.CANCEL_BUTTON_LABEL,
            Gtk.ResponseType.CANCEL,
            context.text.Security.CONTINUE_ANYWAY_BUTTON_LABEL,
            Gtk.ResponseType.YES,
        )

        self.set_title(context.text.Security.DANGEROUS_COMMAND_CONFIRM_TITLE)

        # Style "Continue Anyway" button as destructive (red background)
        continue_button = self.get_widget_for_response(Gtk.ResponseType.YES)
        if continue_button:
            continue_button.get_style_context().add_class("destructive-action")

        self.box = Gtk.VBox(spacing=8)

        self.label = Gtk.Label(xalign=0)
        self.label.set_markup(
            f"<b>{GLib.markup_escape_text(context.text.Security.DANGEROUS_COMMAND_CONFIRM_TITLE)}</b>"
        )
        self.label.set_margin_top(8)
        self.label.set_margin_start(8)
        self.label.set_margin_end(8)

        self.message = Gtk.Label(xalign=0)
        self.message.set_markup(GLib.markup_escape_text(message))
        self.message.set_margin_start(8)
        self.message.set_margin_end(8)
        self.message.set_margin_bottom(8)
        self.message.set_line_wrap(True)

        self.box.pack_start(self.label, False, False, 0)
        self.box.pack_start(self.message, False, False, 0)
        self.get_content_area().add(self.box)
        self.set_default_size(width, height)
        self.show_all()

        self.connect("key-press-event", self._on_key_press)

    def _on_key_press(self, widget, event) -> bool:
        """Handle keyboard events.

        Escape triggers Cancel.

        Args:
            widget: The dialog widget.
            event: The key press event.

        Returns:
            bool: True to stop event propagation, False otherwise.
        """
        if event.keyval == Gdk.KEY_Escape:
            self.response(Gtk.ResponseType.CANCEL)
            return True
        return False


class DangerousCommandDialogWindow(DialogWindow):
    """Dialog window wrapper for dangerous command confirmation.

    Shows a confirmation dialog when a potentially dangerous command is
    detected, allowing the user to cancel or continue.

    Attributes:
        dialog: Internal _DangerousCommandDialog instance.
        _confirmed: Whether the user chose to continue.
    """

    def __init__(
        self,
        context: AppContext,
        message: str,
        command: str,
        width: int = 600,
        height: int = 152,
        **kwargs,
    ):
        """Initialize the dangerous command dialog window.

        Args:
            context: Application services.
            message: Formatted message with reason and command details.
            command: The raw command string.
            width: Dialog window width in pixels.
            height: Dialog window height in pixels.
            **kwargs: Additional arguments passed to DialogWindow constructor.

        Returns:
            None
        """
        context.logger.debug("Creating dangerous command dialog window")
        super().__init__(context, **kwargs)
        self.dialog = _DangerousCommandDialog(
            context,
            message=message,
            command=command,
            width=width,
            height=height,
        )
        self._confirmed = False

    def run(self) -> bool:
        """Run the dialog and return whether the user confirmed.

        Returns:
            bool: True if user clicked "Continue Anyway", False if cancelled.
        """
        response = self.dialog.run()
        self._confirmed = response == Gtk.ResponseType.YES
        self.logger.debug(
            "Dangerous command dialog response: confirmed={}", self._confirmed
        )
        self.destroy()
        return self._confirmed
