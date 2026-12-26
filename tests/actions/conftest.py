"""Fixtures shared by the tests of the actions package."""

import time
from types import SimpleNamespace
from typing import Callable, Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.actions import base as base_module
from simplyconvertfile.actions.batch_helpers import (
    BatchStateManager,
)
from simplyconvertfile.actions.batch_helpers import (
    state_manager as state_manager_module,
)
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import Gtk
from simplyconvertfile.ui.notifications import NotificationService

MAX_PROGRESS_TICKS = 5000


@pytest.fixture(autouse=True)
def usage_tracker_mock(
    context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> MagicMock:
    """Replace the usage tracker methods so no test reads or writes real history.

    Args:
        context: Application services holding the tracker.
        monkeypatch: Pytest fixture used to patch the tracker instance.

    Returns:
        MagicMock: Tracker double that reports no usage history.
    """
    tracker = MagicMock(name="usage_tracker")
    tracker.get_most_used_format.return_value = None
    monkeypatch.setattr(
        context.usage, "get_most_used_format", tracker.get_most_used_format
    )
    monkeypatch.setattr(context.usage, "record_conversion", tracker.record_conversion)
    return tracker


@pytest.fixture
def error_dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``ErrorDialogWindow`` where the base action uses it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="ErrorDialogWindow")
    monkeypatch.setattr(base_module, "ErrorDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def info_dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``InfoDialogWindow`` where the base action uses it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="InfoDialogWindow")
    monkeypatch.setattr(base_module, "InfoDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def select_dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``SelectDropdownDialogWindow`` where the base action uses it.

    The dialog answers OK by default; use ``choose_format`` to script it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="SelectDropdownDialogWindow")
    dialog_class.return_value.run.return_value = Gtk.ResponseType.OK
    monkeypatch.setattr(base_module, "SelectDropdownDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def choose_format(
    select_dialog_class: MagicMock,
) -> Callable[[Optional[str]], MagicMock]:
    """Return a function that scripts the answer of the format dialog.

    Args:
        select_dialog_class: Mock standing in for the dialog class.

    Returns:
        Callable[[Optional[str]], MagicMock]: Function taking the format the user
            picks, or None for a cancelled dialog, and returning the dialog mock.
    """

    def choose(target_format: Optional[str]) -> MagicMock:
        dialog = select_dialog_class.return_value
        if target_format is None:
            dialog.run.return_value = Gtk.ResponseType.CANCEL
            dialog.get_selected.return_value = None
        else:
            dialog.run.return_value = Gtk.ResponseType.OK
            dialog.get_selected.return_value = target_format
        return dialog

    return choose


@pytest.fixture
def notification_mock(
    context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> MagicMock:
    """Replace the ``notify_*`` methods of the notification service with mocks.

    Args:
        context: Application services holding the notification service.
        monkeypatch: Pytest fixture used to patch the service instance.

    Returns:
        MagicMock: Mock whose children record the calls to each ``notify_*`` method.
    """
    service = MagicMock(name="notification")
    for method_name in dir(NotificationService):
        if method_name.startswith("notify_"):
            monkeypatch.setattr(
                context.notification, method_name, getattr(service, method_name)
            )
    return service


@pytest.fixture
def drive_progress_dialog(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., MagicMock]:
    """Replace the blocking GTK progress dialog loop with a synchronous driver.

    The real ``run_progress_dialog`` blocks inside ``Gtk.Dialog.run`` while GLib
    calls ``_handle_progress_timeout`` every few milliseconds. The driver calls
    it in a loop until it asks to stop, so a whole ``BatchAction.run`` can be
    simulated.

    Args:
        monkeypatch: Pytest fixture used to patch the state manager.

    Returns:
        Callable[..., MagicMock]: Function that installs the driver. It takes an
            optional ``on_tick(manager, tick)`` hook, called before every
            timeout, that returns True to simulate the dialog being closed. It
            returns the mock that replaced ``time.sleep`` in the state manager.
    """

    def install(
        on_tick: Optional[Callable[[BatchStateManager, int], bool]] = None,
    ) -> MagicMock:
        sleep_spy = MagicMock(name="sleep")
        monkeypatch.setattr(
            state_manager_module, "time", SimpleNamespace(sleep=sleep_spy)
        )

        def drive(manager: BatchStateManager) -> None:
            window = manager._progress_window
            for tick in range(1, MAX_PROGRESS_TICKS + 1):
                if on_tick is not None and on_tick(manager, tick):
                    break
                if not manager._handle_progress_timeout(None, window):
                    break
                time.sleep(0.001)
            else:
                raise AssertionError("the progress loop never finished")
            window.destroy()

        monkeypatch.setattr(BatchStateManager, "run_progress_dialog", drive)
        return sleep_spy

    return install
