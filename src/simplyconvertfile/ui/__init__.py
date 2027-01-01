"""Windows and notifications, loaded when they are first used.

Loading GTK takes longer than converting a small file, and a conversion from the
command line never needs it.
"""

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .aui import DialogWindow, InfoDialogWindow, ProgressbarDialogWindow
    from .dialogs import (
        ConversionErrorDialogWindow,
        DangerousCommandDialogWindow,
        ErrorDialogWindow,
        MissingToolDialogWindow,
        SelectDropdownDialogWindow,
    )
    from .gi import Gdk, GLib, Gtk
    from .notifications import NotificationService

_MODULES = {
    "ConversionErrorDialogWindow": ".dialogs",
    "DangerousCommandDialogWindow": ".dialogs",
    "DialogWindow": ".aui",
    "ErrorDialogWindow": ".dialogs",
    "Gdk": ".gi",
    "GLib": ".gi",
    "Gtk": ".gi",
    "InfoDialogWindow": ".aui",
    "MissingToolDialogWindow": ".dialogs",
    "NotificationService": ".notifications",
    "ProgressbarDialogWindow": ".aui",
    "SelectDropdownDialogWindow": ".dialogs",
}

__all__ = [
    "ConversionErrorDialogWindow",
    "DangerousCommandDialogWindow",
    "DialogWindow",
    "ErrorDialogWindow",
    "Gdk",
    "GLib",
    "Gtk",
    "InfoDialogWindow",
    "MissingToolDialogWindow",
    "NotificationService",
    "ProgressbarDialogWindow",
    "SelectDropdownDialogWindow",
]


def __getattr__(name: str) -> object:
    """Load a name of this package on first use.

    Args:
        name: Attribute that was not found in the module.

    Returns:
        object: The class or GTK module.

    Raises:
        AttributeError: If the package does not have the name.
    """
    if name not in _MODULES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    value = getattr(importlib.import_module(_MODULES[name], __name__), name)
    globals()[name] = value

    return value
