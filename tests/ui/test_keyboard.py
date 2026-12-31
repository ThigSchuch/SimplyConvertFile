"""Tests for the keyboard behaviour shared by the windows."""

from types import ModuleType
from typing import Callable
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import keyboard
from simplyconvertfile.ui.dialogs import _SelectDropdownDialog


def _type(type_ahead: keyboard.TypeAhead, text: str, key_event: Callable) -> object:
    """Type the letters and return what the last one found."""
    found = None
    for character in text:
        found = type_ahead.find(key_event(ord(character)))
    return found


@pytest.mark.parametrize(
    ("typed", "position"),
    [("p", 1), ("pn", 2), ("PN", 2), ("jp", 0), ("pj", 0), ("x", None)],
)
def test_typed_letters_find_a_choice(
    key_event: Callable, typed: str, position: object
) -> None:
    """Letters typed together narrow the search."""
    type_ahead = keyboard.TypeAhead(["JPG", "PDF", "PNG"])

    assert _type(type_ahead, typed, key_event) == position


def test_the_search_starts_over_after_a_pause(
    key_event: Callable, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later letter is not added to the earlier ones."""
    clock = iter([10.0, 10.0 + 2 * keyboard.TYPE_AHEAD_TIMEOUT_SECONDS])
    monkeypatch.setattr(keyboard.time, "monotonic", lambda: next(clock))
    type_ahead = keyboard.TypeAhead(["PNG", "NEF"])

    type_ahead.find(key_event(ord("p")))

    assert type_ahead.find(key_event(ord("n"))) == 1


@pytest.mark.parametrize("letter", ["w", "q", "W"])
def test_ctrl_w_and_ctrl_q_close_the_window(
    key_event: Callable, fake_gdk: ModuleType, letter: str
) -> None:
    """Both shortcuts close like Alt+F4."""
    window = MagicMock()
    event = key_event(ord(letter), fake_gdk.ModifierType.CONTROL_MASK)

    assert keyboard._on_close_shortcut(window, event)
    window.close.assert_called_once_with()


@pytest.mark.parametrize(("letter", "control"), [("w", False), ("c", True)])
def test_other_keys_do_not_close_the_window(
    key_event: Callable, fake_gdk: ModuleType, letter: str, control: bool
) -> None:
    """Plain letters and other shortcuts are left alone."""
    window = MagicMock()
    state = fake_gdk.ModifierType.CONTROL_MASK if control else 0

    assert not keyboard._on_close_shortcut(window, key_event(ord(letter), state))
    window.close.assert_not_called()


def test_typing_in_the_open_list_highlights_the_choice(
    context: AppContext, key_event: Callable, fake_gdk: ModuleType
) -> None:
    """The open list follows the letters like the closed one."""
    dialog = _SelectDropdownDialog(context, "A", ["JPG", "PNG"], None)
    menu = MagicMock()
    menu.get_children.return_value = ["first", "second"]
    event = key_event(ord("p"))
    event.type = fake_gdk.EventType.KEY_PRESS

    assert dialog._on_list_event(menu, event)
    menu.select_item.assert_called_once_with("second")


def test_dialogs_have_a_title_for_screen_readers(context: AppContext) -> None:
    """An untitled window is announced without saying what it is."""
    dialog = _SelectDropdownDialog(context, "A", ["JPG"], None)

    dialog.set_title.assert_called_once_with(context.text.UI.APPLICATION_TITLE)
