"""Keyboard behaviour shared by the application windows."""

import time
from typing import List, Optional

from .gi import Gdk, Gtk

TYPE_AHEAD_TIMEOUT_SECONDS = 1.0
CLOSE_KEYS = "wq"

# Some themes draw no focus indicator, so the application brings its own.
FOCUS_CSS = b"""
*:focus {
    outline-style: solid;
    outline-width: 2px;
    outline-offset: -2px;
    outline-color: @theme_selected_bg_color;
}
/* The notebook holds the focus, so its current tab is the one outlined. */
notebook:focus > header tab:checked {
    box-shadow: inset 0 0 0 2px @theme_selected_bg_color;
}
entry:focus, spinbutton:focus {
    box-shadow: inset 0 0 0 2px @theme_selected_bg_color;
}
"""


def show_focus_outline() -> None:
    """Outline the focused control in every window of the application."""
    provider = Gtk.CssProvider()
    provider.load_from_data(FOCUS_CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def close_on_shortcuts(window: Gtk.Window) -> None:
    """Make Ctrl+W and Ctrl+Q close a window the way Alt+F4 does.

    Args:
        window: Window or dialog that gets the shortcuts.
    """
    window.connect("key-press-event", _on_close_shortcut)


def _on_close_shortcut(window: Gtk.Window, event: Gdk.EventKey) -> bool:
    """Close the window if the key press is one of the shortcuts."""
    if not event.state & Gdk.ModifierType.CONTROL_MASK:
        return False

    character = chr(Gdk.keyval_to_unicode(event.keyval)).lower()
    if character not in CLOSE_KEYS:
        return False

    window.close()

    return True


class TypeAhead:
    """Finds the choice that starts with the letters typed in quick succession."""

    def __init__(self, choices: List[str]) -> None:
        """Start with nothing typed.

        Args:
            choices: Texts to search, in the order they are shown.
        """
        self.choices = [choice.lower() for choice in choices]
        self.typed = ""
        self.typed_at = 0.0

    def find(self, event: Gdk.EventKey) -> Optional[int]:
        """Add the typed character and search for it.

        Args:
            event: The key press.

        Returns:
            Optional[int]: Position of the matching choice, or None if the key is
                not a character or nothing matches.
        """
        if event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            return None

        character = chr(Gdk.keyval_to_unicode(event.keyval)).lower()
        if not character.isprintable() or character.isspace():
            return None

        now = time.monotonic()
        if now - self.typed_at > TYPE_AHEAD_TIMEOUT_SECONDS:
            self.typed = ""
        self.typed_at = now

        # Letters that lead nowhere start a new search with the last one.
        for typed in (self.typed + character, character):
            for position, choice in enumerate(self.choices):
                if choice.startswith(typed):
                    self.typed = typed
                    return position

        return None
