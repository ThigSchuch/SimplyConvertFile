"""Action UI - Basic GTK Based UI Toolkit.

Originally developed for Nemo Actions, adapted for standalone use.

@Author: Anaxímeno Brito <anaximenobrito@gmail.com>
@Url: https://github.com/anaximeno/aui
@Version: 0.5
@License: BSD 3-Clause License

Copyright (c) 2024, Anaxímeno Brito

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
this list of conditions and the following disclaimer in the documentation
and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""

import gettext

import gi

gi.require_version("GdkPixbuf", "2.0")
from pathlib import Path
from typing import Callable, Optional, Union

from gi.repository import GdkPixbuf
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui.gi import GLib, Gtk
from simplyconvertfile.ui.keyboard import close_on_shortcuts

_ = gettext.gettext


def _ensure_app_initialized(context: AppContext) -> None:
    """Ensure GTK application is initialized with icon and name.

    Args:
        context: Application services.
    """
    try:
        from .icons import _ensure_app_initialized as _init_app

        _init_app(context.logger, context.text)
    except ImportError:
        pass


# Package-relative path for resources
_PACKAGE_DIR = Path(__file__).parent.parent
_RESOURCES_DIR = _PACKAGE_DIR / "resources"


def get_app_icon_path() -> str:
    """Returns the path to the application icon.

    Resolves the icon.png file from the package resources directory.

    Returns:
        str: Path to the icon file.
    """
    icon_path = _RESOURCES_DIR / "icon.png"
    if icon_path.exists():
        return str(icon_path)
    # Fallback to package root (legacy location)
    fallback = _PACKAGE_DIR / "icon.png"
    if fallback.exists():
        return str(fallback)
    return ""


class DialogWindow(Gtk.Window):
    """Base dialog window wrapper for consistent dialog behavior.

    Provides a wrapper around GTK dialogs with consistent icon handling
    and lifecycle management. All dialog windows should inherit from this class.

    Attributes:
        dialog: The underlying GTK dialog widget.
        _icon_path: Path to the window icon file.
        _icon: Loaded GdkPixbuf icon image.
    """

    dialog: Gtk.Dialog

    def __init__(
        self, context: AppContext, *args, icon_path: Optional[str] = None, **kwargs
    ) -> None:
        """Initialize the dialog window.

        Args:
            context: Application services.
            *args: Variable arguments passed to Gtk.Window.
            icon_path: Path to the window icon file.
            **kwargs: Keyword arguments passed to Gtk.Window.

        Returns:
            None
        """
        _ensure_app_initialized(context)
        context.logger.debug("Initializing dialog window with icon_path: {}", icon_path)
        super().__init__(*args, **kwargs)
        self.logger = context.logger
        self.text = context.text
        self._icon_path = icon_path
        if self._icon_path is not None and Path(self._icon_path).exists():
            self._icon = GdkPixbuf.Pixbuf.new_from_file(self._icon_path)
            self.set_icon(self._icon)
            context.logger.debug("Dialog window icon loaded from: {}", icon_path)
        else:
            context.logger.debug("Dialog window icon not found or not specified")

    def run(self) -> Union[int, str, None]:
        """Run the dialog and return the response.

        Returns:
            Union[int, str, None]: Dialog response code or value.
        """
        self.logger.debug("Running dialog window")
        response = self.dialog.run()
        self.logger.debug("Dialog window response: {}", response)
        return response

    def destroy(self) -> None:
        """Destroy the dialog and clean up resources."""
        self.logger.debug("Destroying dialog window")
        self.dialog.destroy()
        super().destroy()


class _InfoDialog(Gtk.Dialog):
    """Internal information dialog with optional expandable details.

    A basic information display dialog that can show a message with
    optional expandable text section for additional details.
    """

    def __init__(
        self,
        context: AppContext,
        *args,
        message: str,
        title: Optional[str] = None,
        width: int,
        height: int,
        expander_label: str = "",
        expanded_text: str = "",
        **kwargs,
    ):
        """Initialize the information dialog.

        Args:
            context: Application services.
            *args: Variable arguments passed to Gtk.Dialog.
            message: Main message text to display (plain text).
            title: Dialog window title.
            width: Dialog width in pixels.
            height: Dialog height in pixels.
            expander_label: Label for expandable section (empty for no expander).
            expanded_text: Text to show when expander is expanded (plain text).
            **kwargs: Keyword arguments passed to Gtk.Dialog.

        Returns:
            None
        """
        super().__init__(*args, title=title, **kwargs)
        self.logger = context.logger
        self.text = context.text
        close_on_shortcuts(self)
        self.set_title(title or context.text.UI.APPLICATION_TITLE)
        self.add_buttons(_("OK"), Gtk.ResponseType.OK)
        self._box = Gtk.VBox()
        self.label = Gtk.Label()
        self.label.set_margin_top(8)
        self.label.set_margin_bottom(8)
        self.label.set_margin_start(8)
        self.label.set_margin_end(8)
        self.label.set_halign(Gtk.Align.CENTER)
        self.label.set_valign(Gtk.Align.CENTER)
        self.label.set_xalign(0.5)
        self.label.set_yalign(0.5)
        self.label.set_justify(Gtk.Justification.CENTER)
        self.label.set_selectable(True)
        self.label.set_markup(GLib.markup_escape_text(message))

        self._box.pack_start(self.label, True, True, 0)

        self.expander_label = None
        self.expanded_text = None

        if expander_label:
            self.expander = Gtk.Expander(label=expander_label)
            self.expanded_text_label = Gtk.Label()
            self.expanded_text_label.set_markup(GLib.markup_escape_text(expanded_text))
            self.expanded_text_label.set_halign(Gtk.Align.START)
            self.expanded_text_label.set_margin_top(8)
            self.expanded_text_label.set_margin_start(8)
            self.expander.add(self.expanded_text_label)
            self._box.pack_start(self.expander, True, True, 8)

        self._content_area = self.get_content_area()
        self._content_area.add(self._box)
        self.set_default_size(width, height)
        self.show_all()


class InfoDialogWindow(DialogWindow):
    """Information dialog window wrapper.

    Provides a user-friendly information display dialog with optional
    expandable details section for additional information.
    """

    def __init__(
        self,
        context: AppContext,
        message: str,
        title: Optional[str] = None,
        window_icon_path: Optional[str] = None,
        width: int = 360,
        height: int = 120,
        expander_label: str = "",
        expanded_text: str = "",
    ):
        """Initialize the information dialog window.

        Args:
            context: Application services.
            message: Main message text to display (plain text).
            title: Dialog window title.
            window_icon_path: Path to window icon file.
            width: Dialog width in pixels.
            height: Dialog height in pixels.
            expander_label: Label for expandable section.
            expanded_text: Text to show when expander is expanded.

        Returns:
            None
        """
        context.logger.debug("Creating info dialog window with title: {}", title)
        super().__init__(context, title=title, icon_path=window_icon_path)
        self.dialog = _InfoDialog(
            context,
            flags=0,
            transient_for=self,
            title=title,
            message=message,
            width=width,
            height=height,
            expander_label=expander_label,
            expanded_text=expanded_text,
        )


class _ProgressbarDialog(Gtk.Dialog):
    """Internal progress bar dialog with optional expandable details.

    Displays a progress bar with optional message and expandable text
    section for showing detailed progress information.
    """

    def __init__(
        self,
        context: AppContext,
        title: Optional[str] = None,
        message: Optional[str] = None,
        expander_label: str = "",
        expanded_text: str = "",
        width: int = 360,
        height: int = 120,
        **kwargs,
    ):
        """Initialize the progress bar dialog.

        Args:
            context: Application services.
            title: Dialog window title.
            message: Message text above the progress bar (plain text).
            expander_label: Label for expandable details section.
            expanded_text: Text to show when expander is expanded (plain text).
            width: Dialog width in pixels.
            height: Dialog height in pixels.
            **kwargs: Keyword arguments passed to Gtk.Dialog.

        Returns:
            None
        """
        super().__init__(title=title, **kwargs)
        self.logger = context.logger
        self.text = context.text
        close_on_shortcuts(self)
        self.set_title(title or context.text.UI.APPLICATION_TITLE)
        self.add_buttons(context.text.UI.CANCEL_BUTTON_LABEL, Gtk.ResponseType.CANCEL)
        self.box = Gtk.VBox(spacing=8)
        self.progressbar = Gtk.ProgressBar()
        self.progressbar.set_margin_top(8)
        self.progressbar.set_margin_bottom(8)
        self.progressbar.set_margin_start(8)
        self.progressbar.set_margin_end(8)

        self.message_label = None
        if message:
            self.message_label = Gtk.Label()
            self.message_label.set_markup(GLib.markup_escape_text(message))
            self.message_label.set_halign(Gtk.Align.CENTER)
            self.message_label.set_valign(Gtk.Align.CENTER)
            self.message_label.set_justify(Gtk.Justification.CENTER)
            self.message_label.set_margin_top(8)
            self.message_label.set_margin_bottom(0)
            self.message_label.set_margin_start(8)
            self.message_label.set_margin_end(8)
            self.message_box = Gtk.HBox()
            self.message_box.pack_start(self.message_label, True, False, 0)
            self.box.pack_start(self.message_box, False, False, 0)

        self.box.pack_start(self.progressbar, True, True, 0)

        self.expander = None
        self.expanded_text_label = None
        if expander_label:
            self.expander = Gtk.Expander(label=expander_label)
            self.expander.set_margin_top(0)
            self.expander.set_margin_bottom(8)
            self.expander.set_margin_start(8)
            self.expander.set_margin_end(8)
            self.expanded_text_label = Gtk.Label()
            self.expanded_text_label.set_markup(GLib.markup_escape_text(expanded_text))
            self.expanded_text_label.set_halign(Gtk.Align.START)
            self.expanded_text_label.set_margin_top(8)
            self.expanded_text_label.set_margin_start(8)
            self.expander.add(self.expanded_text_label)
            self.box.pack_start(self.expander, True, True, 0)

        self._content_area = self.get_content_area()
        self._content_area.add(self.box)
        self.set_default_size(width, height)
        self.show_all()
        # The bar takes the focus, so that a screen reader reads the message and
        # a stray Enter does not cancel the conversion that just started.
        if message:
            self.progressbar.get_accessible().set_name(message)
        self.progressbar.set_can_focus(True)
        self.progressbar.grab_focus()


class ProgressbarDialogWindow(DialogWindow):
    """Progress bar dialog window with timeout-based updates.

    Displays a progress bar that can be updated via a callback function
    called at regular intervals. Supports cancellation and expandable details.
    """

    def __init__(
        self,
        context: AppContext,
        timeout_callback: Callable,
        timeout_ms: int = 50,
        title: Optional[str] = None,
        message: Optional[str] = None,
        expander_label: str = "",
        expanded_text: str = "",
        window_icon_path: Optional[str] = None,
        width: int = 360,
        height: int = 120,
    ):
        """Initialize the progress bar dialog window.

        Args:
            context: Application services.
            timeout_callback: Function called periodically to update progress.
            timeout_ms: Milliseconds between callback invocations.
            title: Dialog window title.
            message: Message text above the progress bar.
            expander_label: Label for expandable details section.
            expanded_text: Text to show when expander is expanded.
            window_icon_path: Path to window icon file.
            width: Dialog width in pixels.
            height: Dialog height in pixels.

        Returns:
            None
        """
        context.logger.debug(
            "Creating progress bar dialog window with title: {}", title
        )
        super().__init__(context, title=title, icon_path=window_icon_path)
        self._timeout_ms = timeout_ms
        self._timeout_callback = timeout_callback
        self.dialog = _ProgressbarDialog(
            context,
            flags=0,
            transient_for=self,
            title=title,
            message=message,
            width=width,
            height=height,
            expander_label=expander_label,
            expanded_text=expanded_text,
        )
        self._timeout_id = None
        self._active = True

    @property
    def progressbar(self) -> Gtk.ProgressBar:
        """Get the progress bar widget for direct manipulation."""
        return self.dialog.progressbar

    def set_message(self, message: str) -> None:
        """Update the message text above the progress bar.

        Args:
            message: New message text (plain text).
        """
        self.logger.debug(
            "Progress dialog message updated: {}",
            message[:50] + "..." if len(message) > 50 else message,
        )
        if self.dialog.message_label is not None:
            self.dialog.message_label.set_markup(GLib.markup_escape_text(message))
            self.dialog.progressbar.get_accessible().set_name(message)

    def run(self) -> Union[int, str, None]:
        """Run the dialog with periodic callback updates."""
        self.logger.debug(
            "Running progress bar dialog with {}ms timeout", self._timeout_ms
        )
        self._active = True
        self._timeout_id = GLib.timeout_add(
            self._timeout_ms,
            self._handle_on_timeout,
            None,
        )
        response = super().run()
        self.logger.debug("Progress bar dialog finished with response: {}", response)
        return response

    def _handle_on_timeout(self, user_data) -> bool:
        """Handle timeout callback and determine continuation."""
        if self._active:
            res = self._timeout_callback(user_data, self)
            self._active = res if res is not None else True
            self.logger.debug(
                "Progress dialog timeout callback executed, continue: {}", self._active
            )
        return self._active

    def stop(self) -> None:
        """Stop the timeout callback and progress updates."""
        self.logger.debug("Stopping progress dialog timeout")
        self._active = False
        if self._timeout_id is not None:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = None

    def destroy(self) -> None:
        """Destroy the dialog and stop any running timeouts."""
        self.logger.debug("Destroying progress bar dialog")
        self.stop()
        super().destroy()
