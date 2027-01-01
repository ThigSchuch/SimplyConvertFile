"""In-memory stand-in for PyGObject so the UI layer imports without GTK.

The real GTK would open windows on the developer's desktop, so the whole test
session runs against these fakes. Widgets accept any constructor arguments and
return cached mocks for every method that is not defined explicitly, which lets
tests configure return values and assert on calls.
"""

import sys
import types
from typing import Any, Dict, List, Optional, Tuple, Type
from unittest.mock import MagicMock

REQUIRED_VERSIONS: List[Tuple[str, str]] = []

_class_level_mocks: List[Tuple[type, str]] = []


class _WidgetMeta(type):
    """Metaclass that turns unknown class attributes into cached mocks."""

    def __getattr__(cls, name: str) -> Any:
        """Return a cached mock for class-level calls such as ``Gtk.Clipboard.get``.

        Args:
            name: Attribute that was not found on the class.

        Returns:
            Any: A ``MagicMock`` stored on the class for later assertions.

        Raises:
            AttributeError: If the name is a dunder attribute.
        """
        if name.startswith("__"):
            raise AttributeError(name)
        mock = MagicMock(name=f"{cls.__name__}.{name}")
        setattr(cls, name, mock)
        _class_level_mocks.append((cls, name))
        return mock


class FakeWidget(metaclass=_WidgetMeta):
    """Base class for every fake GTK widget, window and dialog."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Store the constructor arguments so tests can inspect them.

        Args:
            *args: Positional arguments the real widget would receive.
            **kwargs: Keyword arguments the real widget would receive.
        """
        self.init_args = args
        self.init_kwargs = kwargs
        self.destroy_calls = 0

    def __getattr__(self, name: str) -> Any:
        """Return a cached mock for any method the fake does not define.

        Args:
            name: Attribute that was not found on the instance.

        Returns:
            Any: A ``MagicMock`` stored on the instance.

        Raises:
            AttributeError: If the name is a dunder attribute.
        """
        if name.startswith("__"):
            raise AttributeError(name)
        mock = MagicMock(name=f"{type(self).__name__}.{name}")
        setattr(self, name, mock)
        return mock

    def destroy(self) -> None:
        """Count destroy calls; also serves ``super().destroy()`` in subclasses."""
        self.destroy_calls += 1


class FakeListStore:
    """Table model that keeps its rows, with the row itself as the iterator."""

    def __init__(self, *column_types: type) -> None:
        """Start without rows.

        Args:
            *column_types: Type of each column.
        """
        self.column_types = column_types
        self.rows: List[List[Any]] = []

    def append(self, row: List[Any]) -> List[Any]:
        """Add a row and return the iterator that points at it."""
        self.rows.append(row)
        return row

    def remove(self, iterator: List[Any]) -> None:
        """Remove the row of an iterator."""
        self.rows = [row for row in self.rows if row is not iterator]

    def __getitem__(self, key: Any) -> List[Any]:
        """Return a row by its position or iterator."""
        return self.rows[key] if isinstance(key, int) else key


class _Constants:
    """Namespace for GTK enum members, filled with integer values."""


def _constants(name: str, **members: int) -> Type[_Constants]:
    """Build a constants namespace class.

    Args:
        name: Class name, for readable reprs in test failures.
        **members: Enum member names mapped to their integer values.

    Returns:
        Type[_Constants]: A class exposing the members as attributes.
    """
    return type(name, (_Constants,), members)


def _markup_escape_text(value: str, length: int = -1) -> str:
    """Escape text the way ``GLib.markup_escape_text`` does.

    Args:
        value: Text to escape.
        length: Ignored; kept for signature compatibility.

    Returns:
        str: Text that is safe inside Pango markup.
    """
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("'", "&apos;")
        .replace('"', "&quot;")
    )


def _build_gtk() -> types.ModuleType:
    """Create the fake ``gi.repository.Gtk`` module.

    Returns:
        types.ModuleType: Module exposing widget classes, enums and main-loop stubs.
    """
    gtk = types.ModuleType("gi.repository.Gtk")
    widget_names = [
        "Window",
        "Dialog",
        "MessageDialog",
        "Label",
        "VBox",
        "HBox",
        "Box",
        "Entry",
        "Expander",
        "ProgressBar",
        "ComboBoxText",
        "Button",
        "ScrolledWindow",
        "RadioButton",
        "Clipboard",
        "FileChooserDialog",
        "FileFilter",
        "HeaderBar",
        "AboutDialog",
        "TextView",
        "CheckButton",
        "SpinButton",
        "Notebook",
        "Grid",
        "Frame",
        "CssProvider",
        "Menu",
        "MenuItem",
        "MenuButton",
        "Image",
        "Stack",
        "TreeView",
        "TreeViewColumn",
        "TreeIter",
        "Tooltip",
        "CellRendererText",
        "CellRendererPixbuf",
        "SelectionData",
        "Widget",
        "StyleContext",
    ]
    for widget_name in widget_names:
        setattr(gtk, widget_name, type(widget_name, (FakeWidget,), {}))

    gtk.ResponseType = _constants(
        "ResponseType",
        NONE=-1,
        REJECT=-2,
        ACCEPT=-3,
        DELETE_EVENT=-4,
        OK=-5,
        CANCEL=-6,
        CLOSE=-7,
        YES=-8,
        NO=-9,
        APPLY=-10,
        HELP=-11,
    )
    gtk.Align = _constants("Align", FILL=0, START=1, END=2, CENTER=3)
    gtk.Justification = _constants("Justification", LEFT=0, RIGHT=1, CENTER=2, FILL=3)
    gtk.Orientation = _constants("Orientation", HORIZONTAL=0, VERTICAL=1)
    gtk.MessageType = _constants(
        "MessageType", INFO=0, WARNING=1, QUESTION=2, ERROR=3, OTHER=4
    )
    gtk.ButtonsType = _constants(
        "ButtonsType", NONE=0, OK=1, CLOSE=2, CANCEL=3, YES_NO=4, OK_CANCEL=5
    )
    gtk.PolicyType = _constants("PolicyType", ALWAYS=0, AUTOMATIC=1, NEVER=2)
    gtk.FileChooserAction = _constants("FileChooserAction", OPEN=0, SAVE=1)

    gtk.License = _constants("License", GPL_3_0=3)
    gtk.STYLE_PROVIDER_PRIORITY_APPLICATION = 600
    gtk.DestDefaults = _constants("DestDefaults", ALL=7)
    gtk.IconSize = _constants("IconSize", BUTTON=4)
    gtk.TreeViewColumnSizing = _constants("TreeViewColumnSizing", FIXED=2)
    gtk.WrapMode = _constants("WrapMode", WORD_CHAR=3)
    gtk.ListStore = FakeListStore
    gtk.accelerator_get_label = lambda keyval, modifiers: "Delete"

    gtk.main = lambda: None
    gtk.main_quit = lambda *args: None
    gtk.events_pending = lambda: False
    gtk.main_iteration = lambda: True
    return gtk


def _build_gdk() -> types.ModuleType:
    """Create the fake ``gi.repository.Gdk`` module.

    Returns:
        types.ModuleType: Module exposing the key codes and clipboard selection.
    """
    gdk = types.ModuleType("gi.repository.Gdk")
    gdk.DragAction = _constants("DragAction", COPY=2)
    gdk.DragContext = type("DragContext", (), {})
    gdk.Event = type("Event", (), {})
    gdk.EventKey = type("EventKey", (), {})
    gdk.KEY_Return = 65293
    gdk.KEY_KP_Enter = 65421
    gdk.KEY_Escape = 65307
    gdk.KEY_Delete = 65535
    gdk.KEY_KP_Delete = 65439
    gdk.BUTTON_PRIMARY = 1
    gdk.EventButton = type("EventButton", (), {})
    gdk.ModifierType = _constants("ModifierType", CONTROL_MASK=4, MOD1_MASK=8)
    gdk.keyval_to_unicode = lambda keyval: keyval if keyval < 256 else 0
    gdk.Screen = MagicMock(name="Gdk.Screen")
    gdk.EventType = _constants("EventType", KEY_PRESS=8)
    gdk.SELECTION_CLIPBOARD = object()
    return gdk


def _build_glib() -> types.ModuleType:
    """Create the fake ``gi.repository.GLib`` module.

    Returns:
        types.ModuleType: Module whose scheduling functions are mocks.
    """
    glib = types.ModuleType("gi.repository.GLib")
    glib.idle_add = MagicMock(name="GLib.idle_add", return_value=1)
    glib.timeout_add = MagicMock(name="GLib.timeout_add", return_value=2)
    glib.source_remove = MagicMock(name="GLib.source_remove")
    glib.set_application_name = MagicMock(name="GLib.set_application_name")
    glib.set_prgname = MagicMock(name="GLib.set_prgname")
    glib.markup_escape_text = _markup_escape_text
    return glib


def _build_pango() -> types.ModuleType:
    """Create the fake ``gi.repository.Pango`` module.

    Returns:
        types.ModuleType: Module exposing the enums the application uses.
    """
    pango = types.ModuleType("gi.repository.Pango")
    pango.WrapMode = _constants("WrapMode", WORD=0, CHAR=1, WORD_CHAR=2)
    return pango


def _build_gdk_pixbuf() -> types.ModuleType:
    """Create the fake ``gi.repository.GdkPixbuf`` module.

    Returns:
        types.ModuleType: Module whose ``Pixbuf`` is a mock.
    """
    pixbuf_module = types.ModuleType("gi.repository.GdkPixbuf")
    pixbuf_module.Pixbuf = MagicMock(name="GdkPixbuf.Pixbuf")
    return pixbuf_module


class FakeGi:
    """Handle on the installed fake modules."""

    def __init__(self) -> None:
        """Build the fake modules without registering them."""
        self.Gtk = _build_gtk()
        self.Gdk = _build_gdk()
        self.GLib = _build_glib()
        self.GdkPixbuf = _build_gdk_pixbuf()
        self.Pango = _build_pango()

        self.repository = types.ModuleType("gi.repository")
        self.repository.Gtk = self.Gtk
        self.repository.Gdk = self.Gdk
        self.repository.GLib = self.GLib
        self.repository.GdkPixbuf = self.GdkPixbuf
        self.repository.Pango = self.Pango

        self.gi = types.ModuleType("gi")
        self.gi.require_version = self._require_version
        self.gi.repository = self.repository

    @staticmethod
    def _require_version(name: str, version: str) -> None:
        """Record the requested typelib version instead of loading it.

        Args:
            name: Library name, for example ``"Gtk"``.
            version: Requested version, for example ``"3.0"``.
        """
        REQUIRED_VERSIONS.append((name, version))

    def register(self) -> None:
        """Place the fake modules in ``sys.modules`` under their real names."""
        modules: Dict[str, types.ModuleType] = {
            "gi": self.gi,
            "gi.repository": self.repository,
            "gi.repository.Gtk": self.Gtk,
            "gi.repository.Gdk": self.Gdk,
            "gi.repository.GLib": self.GLib,
            "gi.repository.GdkPixbuf": self.GdkPixbuf,
            "gi.repository.Pango": self.Pango,
        }
        sys.modules.update(modules)

    def reset(self) -> None:
        """Forget recorded calls so one test cannot leak into the next."""
        for cls, name in _class_level_mocks:
            if name in vars(cls):
                delattr(cls, name)
        _class_level_mocks.clear()
        for mock_name in (
            "idle_add",
            "timeout_add",
            "source_remove",
            "set_application_name",
            "set_prgname",
        ):
            getattr(self.GLib, mock_name).reset_mock()
        self.GdkPixbuf.Pixbuf.reset_mock()


installed: Optional[FakeGi] = None


def install() -> FakeGi:
    """Build the fake GTK stack and register it as ``gi``.

    Returns:
        FakeGi: The handle that was registered; also stored in ``installed``.
    """
    global installed
    installed = FakeGi()
    installed.register()
    return installed
