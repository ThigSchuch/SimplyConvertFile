"""Start window where files are collected before they are converted."""

from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlparse
from urllib.request import url2pathname

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import GdkPixbuf

from simplyconvertfile import APP_URL
from simplyconvertfile.context import AppContext

from .aui import get_app_icon_path
from .gi import Gdk, Gtk
from .icons import _ensure_app_initialized
from .keyboard import close_on_shortcuts
from .settings_editor import SettingsEditorDialog

WINDOW_WIDTH = 480
WINDOW_HEIGHT = 360
SPACING = 8
ABOUT_LOGO_SIZE = 96
PANGO_ELLIPSIZE_MIDDLE = 2

FilePicker = Callable[[Gtk.Window], Optional[List[str]]]


class LauncherWindow:
    """Window that accepts dropped or picked files and starts the conversion."""

    def __init__(
        self, context: AppContext, extensions: Sequence[str], pick_files: FilePicker
    ) -> None:
        """Build the window.

        Args:
            context: Application services.
            extensions: Supported extensions, lowercase and without dots.
            pick_files: Opens a file picker over the given window.
        """
        _ensure_app_initialized(context.logger, context.text)

        self.context = context
        self.logger = context.logger
        self.text = context.text
        self.pick_files = pick_files
        self.suffixes = tuple(f".{extension}" for extension in extensions)
        self.rows: Dict[str, Gtk.ListBoxRow] = {}
        self.confirmed = False

        self.window = Gtk.Window(title=self.text.UI.APPLICATION_TITLE)
        self.window.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)
        close_on_shortcuts(self.window)
        self.window.set_titlebar(self._build_header_bar())
        self.window.add(self._build_content())

        self.window.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.window.drag_dest_add_uri_targets()
        self.window.connect("drag-data-received", self._on_drag_data_received)
        self.window.connect("destroy", Gtk.main_quit)

    def run(self) -> Optional[List[str]]:
        """Show the window until the user converts or closes it.

        Returns:
            Optional[List[str]]: Files to convert, or None if the window was closed.
        """
        self.window.show_all()
        Gtk.main()

        while Gtk.events_pending():
            Gtk.main_iteration()

        return list(self.rows) if self.confirmed else None

    def add_files(self, file_paths: Iterable[str]) -> None:
        """Add supported files to the list, skipping repeated ones.

        Args:
            file_paths: Paths that were dropped or picked.
        """
        ignored_count = 0

        for file_path in file_paths:
            if file_path in self.rows:
                continue

            path = Path(file_path)
            if not path.is_file() or not path.name.lower().endswith(self.suffixes):
                ignored_count += 1
                continue

            self.rows[file_path] = self._build_row(file_path)
            self.file_list.add(self.rows[file_path])

        self.logger.debug("Launcher has {} file(s)", len(self.rows))
        self.status_label.set_text(
            self.text.UI.IGNORED_FILES_MESSAGE.format(count=ignored_count)
            if ignored_count
            else ""
        )
        self.status_label.set_visible(bool(ignored_count))
        self.convert_button.set_sensitive(bool(self.rows))
        self.file_list.show_all()

    def remove_file(self, file_path: str) -> None:
        """Remove one file from the list.

        Args:
            file_path: Path as it was added.
        """
        self.file_list.remove(self.rows.pop(file_path))
        self.convert_button.set_sensitive(bool(self.rows))

    def _build_header_bar(self) -> Gtk.HeaderBar:
        """Create the title bar with the three dots menu.

        Returns:
            Gtk.HeaderBar: The title bar.
        """
        header_bar = Gtk.HeaderBar(title=self.text.UI.APPLICATION_TITLE)
        header_bar.set_show_close_button(True)

        about_item = Gtk.MenuItem(label=self.text.UI.ABOUT_MENU_LABEL)
        about_item.connect("activate", self._on_about_activated)

        settings_item = Gtk.MenuItem(label=self.text.UI.SETTINGS_MENU_LABEL)
        settings_item.connect("activate", self._on_edit_settings_activated)

        menu = Gtk.Menu()
        menu.append(settings_item)
        menu.append(about_item)
        menu.show_all()

        menu_button = Gtk.MenuButton()
        menu_button.add(
            Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.BUTTON)
        )
        menu_button.set_tooltip_text(self.text.UI.MENU_TOOLTIP)
        menu_button.set_popup(menu)
        header_bar.pack_end(menu_button)

        return header_bar

    def _build_content(self) -> Gtk.Box:
        """Create the file list, status line and buttons.

        Returns:
            Gtk.Box: The window content.
        """
        placeholder = Gtk.Label(label=self.text.UI.DROP_FILES_PLACEHOLDER)
        placeholder.show()

        self.file_list = Gtk.ListBox()
        self.file_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.file_list.set_placeholder(placeholder)

        scrolled_window = Gtk.ScrolledWindow()
        scrolled_window.add(self.file_list)

        self.status_label = Gtk.Label()
        self.status_label.set_no_show_all(True)

        add_button = Gtk.Button(label=self.text.UI.ADD_FILES_BUTTON_LABEL)
        add_button.connect("clicked", self._on_add_clicked)

        self.convert_button = Gtk.Button(label=self.text.UI.CONVERT_BUTTON_LABEL)
        self.convert_button.set_sensitive(False)
        self.convert_button.connect("clicked", self._on_convert_clicked)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING)
        buttons.pack_start(add_button, False, False, 0)
        buttons.pack_end(self.convert_button, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING)
        content.set_border_width(SPACING)
        content.pack_start(scrolled_window, True, True, 0)
        content.pack_start(self.status_label, False, False, 0)
        content.pack_start(buttons, False, False, 0)

        return content

    def _build_row(self, file_path: str) -> Gtk.ListBoxRow:
        """Create the list row of one file.

        Args:
            file_path: Path of the file.

        Returns:
            Gtk.ListBoxRow: Row with the file name and a remove button.
        """
        label = Gtk.Label(label=Path(file_path).name, xalign=0)
        label.set_ellipsize(PANGO_ELLIPSIZE_MIDDLE)
        label.set_tooltip_text(file_path)

        remove_button = Gtk.Button.new_from_icon_name(
            "edit-delete-symbolic", Gtk.IconSize.BUTTON
        )
        remove_button.set_tooltip_text(self.text.UI.REMOVE_FILE_TOOLTIP)
        file_name = Path(file_path).name
        remove_button.get_accessible().set_name(
            f"{self.text.UI.REMOVE_FILE_TOOLTIP}: {file_name}"
        )
        remove_button.connect("clicked", lambda _button: self.remove_file(file_path))

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING)
        box.pack_start(label, True, True, 0)
        box.pack_end(remove_button, False, False, 0)

        row = Gtk.ListBoxRow()
        row.add(box)
        row.get_accessible().set_name(file_name)

        return row

    def _on_edit_settings_activated(self, _item: Gtk.MenuItem) -> None:
        """Open the user settings editor.

        Args:
            _item: Activated menu item.
        """
        SettingsEditorDialog(self.context, self.window).run()

        # A custom rule added there can bring a new kind of file.
        self.suffixes = tuple(
            f".{name.lower()}" for name in self.context.formats.get_source_formats()
        )

    def _on_about_activated(self, _item: Gtk.MenuItem) -> None:
        """Show the About dialog until it is closed.

        Args:
            _item: Activated menu item.
        """
        # Imported here because reading the package metadata is slow.
        from simplyconvertfile import __version__

        dialog = Gtk.AboutDialog(transient_for=self.window, modal=True)
        close_on_shortcuts(dialog)
        dialog.set_program_name(self.text.UI.APPLICATION_TITLE)
        dialog.set_version(__version__)
        dialog.set_comments(self.text.CLI.APPLICATION_DESCRIPTION)
        dialog.set_website(APP_URL)
        dialog.set_website_label(APP_URL)
        dialog.set_license_type(Gtk.License.GPL_3_0)

        icon_path = get_app_icon_path()
        if icon_path:
            dialog.set_logo(
                GdkPixbuf.Pixbuf.new_from_file_at_size(
                    icon_path, ABOUT_LOGO_SIZE, ABOUT_LOGO_SIZE
                )
            )

        dialog.run()
        dialog.destroy()

    def _on_add_clicked(self, _button: Gtk.Button) -> None:
        """Add the files chosen in the file picker.

        Args:
            _button: Clicked button.
        """
        self.add_files(self.pick_files(self.window) or [])

    def _on_convert_clicked(self, _button: Gtk.Button) -> None:
        """Close the window and keep the files for conversion.

        Args:
            _button: Clicked button.
        """
        self.confirmed = True
        self.window.destroy()

    def _on_drag_data_received(
        self,
        _widget: Gtk.Widget,
        _drag_context: Gdk.DragContext,
        _x_position: int,
        _y_position: int,
        selection: Gtk.SelectionData,
        _info: int,
        _time: int,
    ) -> None:
        """Add the local files that were dropped on the window.

        Args:
            selection: Dropped data.
        """
        uris = (urlparse(uri) for uri in selection.get_uris())
        self.add_files(url2pathname(uri.path) for uri in uris if uri.scheme == "file")
