"""Fixtures shared by the UI tests."""

import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, List, Set
from unittest.mock import MagicMock

import pytest
from testsupport import fake_gi


def _widget_builder(
    class_name: str, records: List[SimpleNamespace]
) -> Callable[..., MagicMock]:
    """Build a factory that stands in for a widget class and keeps what it made.

    Args:
        class_name: Name of the widget class, used to label the mocks.
        records: List that receives one record per created widget.

    Returns:
        Callable[..., MagicMock]: Function accepting any constructor arguments.
    """

    def build(*args: Any, **kwargs: Any) -> MagicMock:
        """Create a mock widget and remember how it was created."""
        widget = MagicMock(name=f"{class_name}#{len(records)}")
        records.append(SimpleNamespace(widget=widget, args=args, kwargs=kwargs))
        return widget

    return build


@pytest.fixture(autouse=True)
def _keep_wm_class_out_of_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undo the ``WM_CLASS`` variable that building any dialog window sets.

    Args:
        monkeypatch: Pytest fixture that restores the environment after the test.
    """
    monkeypatch.setenv("WM_CLASS", "")


@pytest.fixture
def fake_gtk() -> ModuleType:
    """Return the fake ``Gtk`` module the UI code runs against.

    Returns:
        ModuleType: The module registered as ``gi.repository.Gtk``.
    """
    return fake_gi.installed.Gtk


@pytest.fixture
def fake_gdk() -> ModuleType:
    """Return the fake ``Gdk`` module the UI code runs against.

    Returns:
        ModuleType: The module registered as ``gi.repository.Gdk``.
    """
    return fake_gi.installed.Gdk


@pytest.fixture
def fake_glib() -> ModuleType:
    """Return the fake ``GLib`` module the UI code runs against.

    Returns:
        ModuleType: The module registered as ``gi.repository.GLib``.
    """
    return fake_gi.installed.GLib


@pytest.fixture
def fake_pixbuf() -> ModuleType:
    """Return the fake ``GdkPixbuf`` module the UI code runs against.

    Returns:
        ModuleType: The module registered as ``gi.repository.GdkPixbuf``.
    """
    return fake_gi.installed.GdkPixbuf


@pytest.fixture
def key_event() -> Callable[[int], SimpleNamespace]:
    """Return a factory for the events GTK hands to ``key-press-event`` handlers.

    Returns:
        Callable[[int], SimpleNamespace]: Function taking a key code.
    """

    def make_event(keyval: int, state: int = 0) -> SimpleNamespace:
        """Build an event carrying the given key code."""
        return SimpleNamespace(keyval=keyval, state=state)

    return make_event


@pytest.fixture
def icon_file(tmp_path: Path) -> Path:
    """Create an icon file that exists on disk.

    Args:
        tmp_path: Per-test directory provided by pytest.

    Returns:
        Path: The new file; the fake pixbuf never reads its content.
    """
    path = tmp_path / "window-icon.png"
    path.write_bytes(b"not-a-real-png")
    return path


@pytest.fixture
def record_widgets(
    monkeypatch: pytest.MonkeyPatch, fake_gtk: ModuleType
) -> Callable[..., Dict[str, List[SimpleNamespace]]]:
    """Return a function that makes fake widget classes remember their instances.

    Widgets created inside a constructor and not stored on the dialog are
    otherwise out of reach. After recording, each created widget is a
    ``MagicMock`` kept together with the arguments it was created with.

    Args:
        monkeypatch: Pytest fixture used to patch the fake ``Gtk`` module.
        fake_gtk: The fake ``Gtk`` module.

    Returns:
        Callable[..., Dict[str, List[SimpleNamespace]]]: Function taking widget
            class names and returning, per name, the records ``widget``, ``args``
            and ``kwargs`` in creation order.
    """

    def record(*class_names: str) -> Dict[str, List[SimpleNamespace]]:
        """Start recording the named widget classes."""
        created: Dict[str, List[SimpleNamespace]] = {name: [] for name in class_names}
        for class_name in class_names:
            builder = _widget_builder(class_name, created[class_name])
            monkeypatch.setattr(fake_gtk, class_name, builder)
        return created

    return record


@pytest.fixture
def strict_attributes(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Return a function that makes chosen attributes raise like a real widget.

    The fake widgets answer every unknown attribute with a mock, which hides the
    ``AttributeError`` that a real GObject raises for names the code never set.

    Args:
        monkeypatch: Pytest fixture used to patch ``FakeWidget``.

    Returns:
        Callable[..., None]: Function taking the attribute names to forbid.
    """
    forbidden_names: Set[str] = set()
    original_getattr = fake_gi.FakeWidget.__dict__["__getattr__"]

    def strict_getattr(widget: fake_gi.FakeWidget, name: str) -> Any:
        """Raise for forbidden names, otherwise behave like the fake."""
        if name in forbidden_names:
            raise AttributeError(
                f"'{type(widget).__name__}' object has no attribute '{name}'"
            )
        return original_getattr(widget, name)

    monkeypatch.setattr(fake_gi.FakeWidget, "__getattr__", strict_getattr)

    def forbid(*names: str) -> None:
        """Make the given attribute names raise ``AttributeError``."""
        forbidden_names.update(names)

    return forbid


@pytest.fixture
def parse_markup() -> Callable[[str], ElementTree.Element]:
    """Return a function that parses Pango markup and fails on invalid input.

    Returns:
        Callable[[str], ElementTree.Element]: Function returning a ``root``
            element that wraps the markup, so top-level text is allowed.
    """

    def parse(markup: str) -> ElementTree.Element:
        """Parse the markup or fail the test with the offending text."""
        try:
            return ElementTree.fromstring(f"<root>{markup}</root>")
        except ElementTree.ParseError as error:
            pytest.fail(f"GTK would reject this markup ({error}): {markup!r}")

    return parse


@pytest.fixture
def shown_text(
    parse_markup: Callable[[str], ElementTree.Element],
) -> Callable[[MagicMock], str]:
    """Return a function that tells what text a label mock ends up displaying.

    Args:
        parse_markup: Fixture function that parses markup or fails the test.

    Returns:
        Callable[[MagicMock], str]: Function taking a label that received its
            text once, through ``set_text`` or ``set_markup``.
    """

    def show(label: MagicMock) -> str:
        """Return the plain text GTK would render for the label."""
        if label.set_text.called:
            return label.set_text.call_args.args[0]
        label.set_markup.assert_called_once()
        root = parse_markup(label.set_markup.call_args.args[0])
        return "".join(root.itertext())

    return show
