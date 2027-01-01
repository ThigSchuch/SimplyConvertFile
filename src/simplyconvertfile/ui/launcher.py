"""Start window where files are collected before they are converted."""

from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlparse
from urllib.request import url2pathname

import gi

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
NAME_COLUMN = 0
PATH_COLUMN = 1
REMOVE_COLUMN_WIDTH = 32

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
        self.rows: Dict[str, Gtk.TreeIter] = {}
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

            self.rows[file_path] = self.files.append([path.name, file_path])

        self.logger.debug("Launcher has {} file(s)", len(self.rows))
        self.status_label.set_text(
            self.text.UI.IGNORED_FILES_MESSAGE.format(count=ignored_count)
            if ignored_count
            else ""
        )
        self.status_label.set_visible(bool(ignored_count))
        self._on_file_count_changed()

    def remove_file(self, file_path: str) -> None:
        """Remove one file from the list.

        Args:
            file_path: Path as it was added.
        """
        self.files.remove(self.rows.pop(file_path))
        self._on_file_count_changed()

    def _on_file_count_changed(self) -> None:
        """Show the list or its placeholder, and allow converting if possible."""
        has_files = bool(self.rows)
        self.file_area.set_visible_child(
            self.scrolled_window if has_files else self.placeholder
        )
        self.convert_button.set_sensitive(has_files)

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
        self.placeholder = Gtk.Label(label=self.text.UI.DROP_FILES_PLACEHOLDER)

        self.scrolled_window = Gtk.ScrolledWindow()
        self.scrolled_window.add(self._build_file_list())

        self.file_area = Gtk.Stack()
        self.file_area.add(self.placeholder)
        self.file_area.add(self.scrolled_window)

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
        content.pack_start(self.file_area, True, True, 0)
        content.pack_start(self.status_label, False, False, 0)
        content.pack_start(buttons, False, False, 0)

        return content

    def _build_file_list(self) -> Gtk.TreeView:
        """Create the list, which only draws the rows that are in view.

        Returns:
            Gtk.TreeView: List with the file names and a remove icon.
        """
        self.files = Gtk.ListStore(str, str)

        name_column = Gtk.TreeViewColumn(
            self.text.UI.APPLICATION_TITLE,
            Gtk.CellRendererText(ellipsize=PANGO_ELLIPSIZE_MIDDLE),
            text=NAME_COLUMN,
        )
        name_column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        name_column.set_expand(True)

        self.remove_column = Gtk.TreeViewColumn(
            self.text.UI.REMOVE_FILE_TOOLTIP,
            Gtk.CellRendererPixbuf(icon_name="edit-delete-symbolic"),
        )
        self.remove_column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self.remove_column.set_fixed_width(REMOVE_COLUMN_WIDTH)

        self.file_list = Gtk.TreeView(model=self.files)
        self.file_list.append_column(name_column)
        self.file_list.append_column(self.remove_column)
        self.file_list.set_headers_visible(False)
        self.file_list.set_fixed_height_mode(True)
        self.file_list.set_search_column(NAME_COLUMN)
        self.file_list.set_has_tooltip(True)
        self.file_list.connect("query-tooltip", self._on_query_tooltip)
        self.file_list.connect("button-release-event", self._on_list_clicked)
        self.file_list.connect("key-press-event", self._on_list_key_pressed)

        return self.file_list

    def _on_query_tooltip(
        self,
        _file_list: Gtk.TreeView,
        x_position: int,
        y_position: int,
        is_keyboard: bool,
        tooltip: Gtk.Tooltip,
    ) -> bool:
        """Explain the remove icon, or show the whole path of a file.

        Returns:
            bool: True if there is something to show.
        """
        # Called first, because it makes the position relative to the rows.
        found, x_position, y_position, _files, row, _iterator = (
            self.file_list.get_tooltip_context(x_position, y_position, is_keyboard)
        )
        if not found:
            return False

        tooltip_text = self.files[row][PATH_COLUMN]
        if not is_keyboard and self._is_remove_icon(x_position, y_position):
            delete_key = Gtk.accelerator_get_label(Gdk.KEY_Delete, 0)
            tooltip_text = f"{self.text.UI.REMOVE_FILE_TOOLTIP} ({delete_key})"

        tooltip.set_text(tooltip_text)
        self.file_list.set_tooltip_row(tooltip, row)

        return True

    def _is_remove_icon(self, x_position: float, y_position: float) -> bool:
        """Tell whether a position in the list is on the remove icon of a file."""
        position = self.file_list.get_path_at_pos(int(x_position), int(y_position))
        return position is not None and position[1] == self.remove_column

    def _on_list_clicked(
        self, _file_list: Gtk.TreeView, event: Gdk.EventButton
    ) -> bool:
        """Remove the file whose icon was clicked.

        Returns:
            bool: True if the click was on an icon.
        """
        if event.button != Gdk.BUTTON_PRIMARY or not self._is_remove_icon(
            event.x, event.y
        ):
            return False

        row = self.file_list.get_path_at_pos(int(event.x), int(event.y))[0]
        self.remove_file(self.files[row][PATH_COLUMN])

        return True

    def _on_list_key_pressed(
        self, _file_list: Gtk.TreeView, event: Gdk.EventKey
    ) -> bool:
        """Remove the selected file with the Delete key.

        Returns:
            bool: True if a file was removed.
        """
        if event.keyval not in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            return False

        files, selected_row = self.file_list.get_selection().get_selected()
        if selected_row is None:
            return False

        self.remove_file(files[selected_row][PATH_COLUMN])

        return True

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
