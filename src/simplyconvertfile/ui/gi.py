import contextlib
import importlib
import sys
from typing import Iterator

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")


@contextlib.contextmanager
def _readable_arguments() -> Iterator[None]:
    """Hide the program arguments from GTK while they are not valid UTF-8.

    GTK reads them as it is imported, and fails on such a file name.
    """
    arguments = sys.argv
    try:
        "".join(arguments).encode("utf-8")
    except UnicodeEncodeError:
        sys.argv = [arguments[0].encode("utf-8", "replace").decode("utf-8")]
        try:
            yield
        finally:
            sys.argv = arguments
    else:
        yield


with _readable_arguments():
    Gdk = importlib.import_module("gi.repository.Gdk")
    GLib = importlib.import_module("gi.repository.GLib")
    Gtk = importlib.import_module("gi.repository.Gtk")
    Pango = importlib.import_module("gi.repository.Pango")
