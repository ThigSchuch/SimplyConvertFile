"""Tests for the batch progress state and its progress dialog."""

import time
from pathlib import Path
from typing import Any, Callable, Dict, List
from unittest.mock import MagicMock, call
from xml.etree import ElementTree

import pytest

from simplyconvertfile import ui
from simplyconvertfile.actions.batch_helpers import (
    BatchStateManager,
)
from simplyconvertfile.actions.batch_helpers.state_manager import BatchConversionState
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import Gtk

FILE_NAMES = ("one.mp4", "two.mp4", "three.mp4")


def progress_message(
    file_name: str, current: int, context: AppContext, total: int = 3
) -> str:
    """Build the progress text the manager is expected to show.

    Args:
        file_name: Name of the file being converted.
        current: One-based position of the file in the batch.
        total: Number of files in the batch.

    Returns:
        str: The formatted message for target format ``MP3``.
    """
    return context.text.Conversion.BATCH_CONVERSION_PROGRESS_MESSAGE.format(
        file=file_name, extension="MP3", current=current, total=total
    )


def is_valid_markup(markup: str) -> bool:
    """Tell whether text is well-formed markup, the way a label needs it.

    Args:
        markup: Text that will be given to ``Gtk.Label.set_markup``.

    Returns:
        bool: True when the text parses once wrapped in a root element.
    """
    try:
        ElementTree.fromstring(f"<markup>{markup}</markup>")
    except ElementTree.ParseError:
        return False
    return True


def make_button(label: str) -> Any:
    """Create a fake GTK button that reports a label.

    Args:
        label: Text the button's ``get_label`` returns.

    Returns:
        Any: A fake ``Gtk.Button`` instance.
    """
    button = Gtk.Button()
    button.get_label.return_value = label
    return button


def connected_handlers(window: MagicMock) -> Dict[str, Callable[..., Any]]:
    """Collect the handlers a dialog connected, keyed by signal name.

    Args:
        window: Dialog window whose ``dialog.connect`` calls are inspected.

    Returns:
        Dict[str, Callable[..., Any]]: Handler for every connected signal.
    """
    return {
        connect_call.args[0]: connect_call.args[1]
        for connect_call in window.dialog.connect.call_args_list
    }


@pytest.fixture
def files(tmp_path: Path) -> List[Path]:
    """Return the paths of a three-file batch (the files need not exist).

    Args:
        tmp_path: Per-test directory.

    Returns:
        List[Path]: Paths named ``one.mp4``, ``two.mp4`` and ``three.mp4``.
    """
    return [tmp_path / name for name in FILE_NAMES]


@pytest.fixture
def manager(files: List[Path], context: AppContext) -> BatchStateManager:
    """Return a manager for the three-file batch converting to MP3.

    Args:
        files: Paths of the batch.

    Returns:
        BatchStateManager: A fresh instance without a dialog.
    """
    return BatchStateManager(context, files, "MP3")


@pytest.fixture
def window() -> MagicMock:
    """Return a stand-in for the progress window passed to the timeout handler.

    Returns:
        MagicMock: Mock window.
    """
    return MagicMock(name="progress window")


@pytest.fixture
def dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the progress dialog class in the namespace of the manager.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for ``ProgressbarDialogWindow``.
    """
    dialog = MagicMock(name="ProgressbarDialogWindow")
    monkeypatch.setattr(ui, "ProgressbarDialogWindow", dialog)
    return dialog


@pytest.fixture
def dialog_manager(manager: BatchStateManager, dialog_class: MagicMock) -> Any:
    """Return a manager whose progress dialog was created.

    Args:
        manager: Manager without a dialog.
        dialog_class: Mock standing in for the dialog class.

    Returns:
        BatchStateManager: The manager after ``create_progress_dialog``.
    """
    manager.create_progress_dialog()
    return manager


@pytest.fixture
def pending_gtk_events(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Make three GTK events pending and count the main-loop iterations.

    Args:
        monkeypatch: Pytest fixture used to patch the fake GTK module.

    Returns:
        MagicMock: Mock called for every ``Gtk.main_iteration``.
    """
    remaining_events = 3

    def events_pending() -> bool:
        return remaining_events > 0

    def main_iteration() -> bool:
        nonlocal remaining_events
        remaining_events -= 1
        return True

    iteration = MagicMock(name="main_iteration", side_effect=main_iteration)
    monkeypatch.setattr(Gtk, "events_pending", events_pending)
    monkeypatch.setattr(Gtk, "main_iteration", iteration)
    return iteration


class TestBatchConversionState:
    """The state record starts empty and holds plain values."""

    def test_defaults(self) -> None:
        """A new state is at the first file with nothing done or running."""
        state = BatchConversionState()

        assert state.current_index == 0
        assert state.successful_conversions == 0
        assert state.cancelled is False
        assert state.cancelling is False
        assert state.running is False

    def test_values_can_be_given_and_compared(self) -> None:
        """It is a dataclass, so equal values mean equal states."""
        state = BatchConversionState(current_index=5, successful_conversions=4)

        assert state == BatchConversionState(5, 4, False, False, False)
        assert state != BatchConversionState()

    def test_states_are_independent(self) -> None:
        """Changing one state does not affect another."""
        first_state = BatchConversionState()
        second_state = BatchConversionState()

        first_state.current_index = 2

        assert second_state.current_index == 0


class TestConstruction:
    """The constructor stores its inputs and starts in an idle state."""

    def test_stores_the_batch_and_starts_idle(
        self, manager: BatchStateManager, files: List[Path]
    ) -> None:
        """No dialog, callbacks or progress exist yet."""
        assert manager.valid_files == files
        assert manager.target_format == "MP3"
        assert manager.state == BatchConversionState()
        assert manager._progress_window is None
        assert manager._on_cancel_callback is None
        assert manager._on_progress_update_callback is None

    def test_class_constants(self) -> None:
        """The timing constants of the progress dialog."""
        assert BatchStateManager.CANCELLING_TIMEOUT_COUNTER == 0
        assert BatchStateManager.MAX_CANCELLING_TIMEOUTS == 50
        assert BatchStateManager.PROGRESS_UPDATE_TIMEOUT_MS == 10

    def test_instance_copies_the_constants(
        self, manager: BatchStateManager, files: List[Path]
    ) -> None:
        """The counters start from the class constants."""
        assert manager._cancelling_timeout_counter == 0
        assert manager._max_cancelling_timeouts == 50
        assert manager._progress_update_timeout_ms == 10

    def test_constants_are_read_when_the_manager_is_built(
        self, monkeypatch: pytest.MonkeyPatch, files: List[Path], context: AppContext
    ) -> None:
        """Changing a constant affects managers created afterwards."""
        monkeypatch.setattr(BatchStateManager, "MAX_CANCELLING_TIMEOUTS", 3)

        assert BatchStateManager(context, files, "MP3")._max_cancelling_timeouts == 3

    def test_managers_do_not_share_state(
        self, files: List[Path], context: AppContext
    ) -> None:
        """Every manager has its own progress record."""
        first_manager = BatchStateManager(context, files, "MP3")
        second_manager = BatchStateManager(context, files, "MP3")

        first_manager.move_to_next_file()

        assert second_manager.state.current_index == 0


class TestCallbacks:
    """The cancel and progress callbacks are stored for later use."""

    def test_cancel_callback_is_stored(self, manager: BatchStateManager) -> None:
        """The callback is kept on the manager."""
        callback = MagicMock(name="on_cancel")

        manager.set_cancel_callback(callback)

        assert manager._on_cancel_callback is callback
        callback.assert_not_called()

    def test_progress_callback_is_stored(self, manager: BatchStateManager) -> None:
        """The callback is kept on the manager."""
        callback = MagicMock(name="on_progress")

        manager.set_progress_update_callback(callback)

        assert manager._on_progress_update_callback is callback
        callback.assert_not_called()


class TestCreateProgressDialog:
    """``create_progress_dialog`` builds the dialog for the first file."""

    def test_dialog_gets_the_first_file_message_callback_and_period(
        self, manager: BatchStateManager, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The dialog starts at ``1 of 3`` and calls back every 10 ms."""
        manager.create_progress_dialog()

        dialog_class.assert_called_once_with(
            context,
            message=progress_message("one.mp4", current=1, context=context),
            timeout_callback=manager._handle_progress_timeout,
            timeout_ms=10,
        )
        assert progress_message("one.mp4", 1, context=context) == (
            "Converting 1 of 3 files to MP3\none.mp4"
        )

    def test_message_names_only_the_first_file_of_a_longer_batch(
        self, tmp_path: Path, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The total comes from the batch size and the file from its start."""
        paths = [tmp_path / "ação ünï.mp4"] + [
            tmp_path / f"extra {number}.mp4" for number in range(11)
        ]

        BatchStateManager(context, paths, "MP3").create_progress_dialog()

        assert dialog_class.call_args.kwargs["message"] == progress_message(
            "ação ünï.mp4", current=1, total=12, context=context
        )

    def test_progress_bar_starts_empty_and_the_window_is_kept(
        self, manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """The bar is reset to zero and the window stored for later updates."""
        manager.create_progress_dialog()

        window = dialog_class.return_value
        window.progressbar.set_fraction.assert_called_once_with(0.0)
        assert manager._progress_window is window

    def test_pulse_step_matches_the_timer_period(
        self, manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """Each 10 ms tick moves the pulse by a hundredth of the bar."""
        manager.create_progress_dialog()

        window = dialog_class.return_value
        window.progressbar.set_pulse_step.assert_called_once_with(manager.PULSE_STEP)
        assert manager.PULSE_STEP == 0.01

    def test_cancel_signals_are_connected(
        self, manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """Both the response and the window-close signals are handled."""
        manager.create_progress_dialog()

        handlers = connected_handlers(dialog_class.return_value)
        assert sorted(handlers) == ["delete-event", "response"]

    @pytest.mark.parametrize(
        "file_name",
        ["Rock & Roll.mp4", "AT&T report.mp4"],
        ids=["spaced-ampersand", "ampersand-in-a-word"],
    )
    def test_message_is_valid_markup_for_names_with_an_ampersand(
        self, tmp_path: Path, file_name: str, context: AppContext
    ) -> None:
        """The label is set with markup, so a bare ``&`` in a name must be escaped."""
        manager = BatchStateManager(context, [tmp_path / file_name], "MP3")

        manager.create_progress_dialog()

        label = manager._progress_window.dialog.message_label
        assert is_valid_markup(label.set_markup.call_args.args[0])


class TestDialogEventHandlers:
    """The connected handlers turn a cancel request into state changes."""

    @pytest.fixture
    def handlers(
        self,
        dialog_manager: BatchStateManager,
        dialog_class: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> Dict[str, Callable[..., Any]]:
        """Return the connected handlers with the cancel UI update mocked.

        Args:
            dialog_manager: Manager with a created dialog.
            dialog_class: Mock standing in for the dialog class.
            monkeypatch: Pytest fixture used to patch the manager.

        Returns:
            Dict[str, Callable[..., Any]]: Handlers keyed by signal name.
        """
        monkeypatch.setattr(dialog_manager, "_handle_cancellation_ui", MagicMock())
        return connected_handlers(dialog_class.return_value)

    @pytest.mark.parametrize(
        "response",
        [Gtk.ResponseType.CANCEL, Gtk.ResponseType.DELETE_EVENT],
        ids=["cancel-button", "window-closed"],
    )
    def test_cancelling_responses_mark_the_batch_cancelled(
        self,
        dialog_manager: BatchStateManager,
        handlers: Dict[str, Callable[..., Any]],
        response: int,
    ) -> None:
        """Cancel or close flags the state, stops running and updates the UI."""
        callback = MagicMock(name="on_cancel")
        dialog_manager.set_cancel_callback(callback)
        dialog_manager.state.running = True

        handlers["response"](MagicMock(), response)

        assert dialog_manager.state.cancelled is True
        assert dialog_manager.state.cancelling is True
        assert dialog_manager.state.running is False
        callback.assert_called_once_with()
        dialog_manager._handle_cancellation_ui.assert_called_once_with()

    @pytest.mark.parametrize(
        "response",
        [
            Gtk.ResponseType.OK,
            Gtk.ResponseType.NONE,
            Gtk.ResponseType.ACCEPT,
            Gtk.ResponseType.CLOSE,
        ],
        ids=["ok", "none", "accept", "close"],
    )
    def test_other_responses_change_nothing(
        self,
        dialog_manager: BatchStateManager,
        handlers: Dict[str, Callable[..., Any]],
        response: int,
    ) -> None:
        """Only cancel and close requests stop the batch."""
        callback = MagicMock(name="on_cancel")
        dialog_manager.set_cancel_callback(callback)
        dialog_manager.state.running = True

        handlers["response"](MagicMock(), response)

        assert dialog_manager.state == BatchConversionState(running=True)
        callback.assert_not_called()
        dialog_manager._handle_cancellation_ui.assert_not_called()

    def test_cancelling_without_a_callback_still_updates_the_state(
        self,
        dialog_manager: BatchStateManager,
        handlers: Dict[str, Callable[..., Any]],
    ) -> None:
        """The cancel callback is optional."""
        handlers["response"](MagicMock(), Gtk.ResponseType.CANCEL)

        assert dialog_manager.state.cancelled is True
        dialog_manager._handle_cancellation_ui.assert_called_once_with()

    def test_window_close_event_cancels_and_lets_the_window_close(
        self,
        dialog_manager: BatchStateManager,
        handlers: Dict[str, Callable[..., Any]],
    ) -> None:
        """The delete event flags the cancellation and does not block closing."""
        callback = MagicMock(name="on_cancel")
        dialog_manager.set_cancel_callback(callback)
        dialog_manager.state.running = True

        result = handlers["delete-event"](MagicMock(), MagicMock())

        assert result is False
        assert dialog_manager.state.cancelled is True
        assert dialog_manager.state.cancelling is True
        assert dialog_manager.state.running is False
        callback.assert_called_once_with()
        dialog_manager._handle_cancellation_ui.assert_called_once_with()

    def test_window_close_event_works_without_a_callback(
        self,
        dialog_manager: BatchStateManager,
        handlers: Dict[str, Callable[..., Any]],
    ) -> None:
        """The cancel callback is optional here too."""
        assert handlers["delete-event"](MagicMock(), MagicMock()) is False
        assert dialog_manager.state.cancelled is True

    def test_handlers_are_not_connected_without_a_dialog(
        self, manager: BatchStateManager
    ) -> None:
        """Setting up handlers before the dialog exists does nothing."""
        manager._setup_dialog_event_handlers()

        assert manager._progress_window is None


class TestRunProgressDialog:
    """``run_progress_dialog`` shows the dialog and closes it afterwards."""

    def test_dialog_is_run_then_destroyed(
        self, dialog_manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """The blocking ``run`` is followed by ``destroy``."""
        window = dialog_class.return_value
        window.reset_mock()

        dialog_manager.run_progress_dialog()

        assert window.method_calls == [call.run(), call.destroy()]

    def test_without_a_dialog_nothing_happens(self, manager: BatchStateManager) -> None:
        """Running before the dialog exists is a no-op."""
        manager.run_progress_dialog()

        assert manager._progress_window is None


class TestHandleProgressTimeout:
    """``_handle_progress_timeout`` routes each GTK tick by the current state."""

    def test_cancelling_takes_precedence(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """While cancelling, only the cancellation wait is handled."""
        manager.state.cancelling = True
        manager.state.cancelled = True
        manager.state.running = True
        wait = MagicMock(return_value=True)
        active = MagicMock()
        monkeypatch.setattr(manager, "_handle_cancellation_timeout", wait)
        monkeypatch.setattr(manager, "_handle_active_conversion", active)

        assert manager._handle_progress_timeout(None, window) is True

        wait.assert_called_once_with()
        active.assert_not_called()

    def test_cancellation_wait_result_is_returned(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """When the wait gives up, the timeout stops."""
        manager.state.cancelling = True
        monkeypatch.setattr(
            manager, "_handle_cancellation_timeout", MagicMock(return_value=False)
        )

        assert manager._handle_progress_timeout(None, window) is False

    def test_cancelled_batch_stops_the_timeout_and_clears_running(
        self, manager: BatchStateManager, window: MagicMock
    ) -> None:
        """Cancelled but not cancelling: stop, and make sure nothing keeps running."""
        manager.state.cancelled = True
        manager.state.running = True

        assert manager._handle_progress_timeout(None, window) is False

        assert manager.state.running is False

    def test_idle_manager_stops_the_timeout(
        self, manager: BatchStateManager, window: MagicMock
    ) -> None:
        """A manager that was never started has nothing to update."""
        assert manager._handle_progress_timeout(None, window) is False

        window.progressbar.set_fraction.assert_not_called()

    def test_missing_target_format_stops_the_timeout(
        self, files: List[Path], window: MagicMock, context: AppContext
    ) -> None:
        """Without a target format there is nothing to convert."""
        manager = BatchStateManager(context, files, "")
        manager.state.running = True

        assert manager._handle_progress_timeout(None, window) is False

    @pytest.mark.parametrize("current_index", [0, 1, 2])
    def test_running_with_files_left_updates_the_progress(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        current_index: int,
    ) -> None:
        """While files remain, the active conversion is serviced."""
        manager.state.running = True
        manager.state.current_index = current_index
        active = MagicMock(return_value=True)
        monkeypatch.setattr(manager, "_handle_active_conversion", active)

        assert manager._handle_progress_timeout(None, window) is True

        active.assert_called_once_with(window)

    @pytest.mark.parametrize("current_index", [3, 4])
    def test_running_with_no_files_left_completes_the_batch(
        self, manager: BatchStateManager, window: MagicMock, current_index: int
    ) -> None:
        """Once every file is done the dialog is told to close."""
        manager.state.running = True
        manager.state.current_index = current_index

        assert manager._handle_progress_timeout(None, window) is False

        assert manager.state.running is False
        window.dialog.emit.assert_called_once_with("response", Gtk.ResponseType.OK)


class TestHandleCancellationTimeout:
    """``_handle_cancellation_timeout`` waits a limited time for the worker."""

    def test_waits_pulsing_until_the_limit_then_emits_cancel(
        self, dialog_manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """Forty-nine waits pulse the bar; the fiftieth gives up."""
        window = dialog_class.return_value

        results = [dialog_manager._handle_cancellation_timeout() for tick in range(49)]

        assert results == [True] * 49
        assert window.progressbar.pulse.call_count == 49
        window.dialog.emit.assert_not_called()
        assert dialog_manager._handle_cancellation_timeout() is False
        window.dialog.emit.assert_called_once_with("response", Gtk.ResponseType.CANCEL)
        assert window.progressbar.pulse.call_count == 49

    def test_limit_comes_from_the_manager(
        self,
        monkeypatch: pytest.MonkeyPatch,
        files: List[Path],
        dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """A smaller limit gives up sooner."""
        monkeypatch.setattr(BatchStateManager, "MAX_CANCELLING_TIMEOUTS", 3)
        manager = BatchStateManager(context, files, "MP3")
        manager.create_progress_dialog()

        assert manager._handle_cancellation_timeout() is True
        assert manager._handle_cancellation_timeout() is True
        assert manager._handle_cancellation_timeout() is False
        assert manager._cancelling_timeout_counter == 3

    def test_keeps_giving_up_after_the_limit(
        self, dialog_manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """Every later tick still reports that waiting is over."""
        dialog_manager._cancelling_timeout_counter = 49

        assert dialog_manager._handle_cancellation_timeout() is False
        assert dialog_manager._handle_cancellation_timeout() is False

    def test_without_a_dialog_the_wait_still_counts(
        self, manager: BatchStateManager
    ) -> None:
        """No window means nothing to pulse or emit, but the timeout still ends."""
        assert manager._handle_cancellation_timeout() is True
        manager._cancelling_timeout_counter = 49
        assert manager._handle_cancellation_timeout() is False


class TestHandleActiveConversion:
    """``_handle_active_conversion`` refreshes the dialog and notifies the action."""

    def test_updates_then_pulses_then_calls_back(
        self, manager: BatchStateManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The three steps happen in order and the timeout keeps running."""
        events: List[str] = []
        window = MagicMock(name="window")
        window.progressbar.pulse.side_effect = lambda: events.append("pulse")
        monkeypatch.setattr(
            manager,
            "_update_progress_display",
            lambda progress_window: events.append("update"),
        )
        manager.set_progress_update_callback(lambda: events.append("callback"))

        assert manager._handle_active_conversion(window) is True

        assert events == ["update", "pulse", "callback"]

    def test_without_a_callback_the_bar_is_not_pulsed(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The display is still refreshed and the timeout still continues."""
        update = MagicMock()
        monkeypatch.setattr(manager, "_update_progress_display", update)

        assert manager._handle_active_conversion(window) is True

        update.assert_called_once_with(window)
        window.progressbar.pulse.assert_not_called()

    def test_cancellation_during_the_update_propagates_before_the_callback(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The error raised by the update is not swallowed and skips the callback."""
        callback = MagicMock(name="on_progress")
        manager.set_progress_update_callback(callback)
        monkeypatch.setattr(
            manager,
            "_update_progress_display",
            MagicMock(side_effect=RuntimeError("cancelled")),
        )

        with pytest.raises(RuntimeError, match="cancelled"):
            manager._handle_active_conversion(window)

        callback.assert_not_called()


class TestHandleAllFilesCompleted:
    """``_handle_all_files_completed`` closes the dialog with an OK response."""

    def test_stops_running_and_emits_ok(
        self, manager: BatchStateManager, window: MagicMock
    ) -> None:
        """The dialog is told to finish and the timeout stops."""
        manager.state.running = True

        assert manager._handle_all_files_completed(window) is False

        assert manager.state.running is False
        window.dialog.emit.assert_called_once_with("response", Gtk.ResponseType.OK)


class TestUpdateProgressDisplay:
    """``_update_progress_display`` shows the fraction and the current file."""

    @pytest.mark.parametrize("current_index", [0, 1, 2])
    def test_shows_the_fraction_and_the_current_file(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        current_index: int,
        context: AppContext,
    ) -> None:
        """The bar is at the share of finished files; the label names the next."""
        manager.state.current_index = current_index

        manager._update_progress_display(window)

        window.progressbar.set_fraction.assert_called_once_with(current_index / 3)
        window.set_message.assert_called_once_with(
            progress_message(
                FILE_NAMES[current_index], current=current_index + 1, context=context
            )
        )

    def test_label_changes_only_with_the_file(
        self, manager: BatchStateManager, window: MagicMock
    ) -> None:
        """Ticks during one file do not lay out the window again."""
        for _ in range(3):
            manager._update_progress_display(window)
        window.set_message.assert_called_once()

        manager.move_to_next_file()
        manager._update_progress_display(window)

        assert window.set_message.call_count == 2

    def test_pending_gtk_events_are_processed(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        pending_gtk_events: MagicMock,
    ) -> None:
        """The GTK main loop is run while events are pending."""
        manager._update_progress_display(window)

        assert pending_gtk_events.call_count == 3

    def test_a_tick_does_not_block_the_thread_that_runs_the_gtk_loop(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The tick returns at once, so the interface stays responsive."""
        sleep_spy = MagicMock(name="sleep")
        monkeypatch.setattr(time, "sleep", sleep_spy)

        manager._update_progress_display(window)

        sleep_spy.assert_not_called()

    def test_cancelled_batch_raises_after_refreshing(
        self,
        manager: BatchStateManager,
        window: MagicMock,
        context: AppContext,
    ) -> None:
        """A cancellation seen after the pause is raised as an exception."""
        manager.state.cancelled = True

        with pytest.raises(Exception, match="Batch conversion cancelled") as raised:
            manager._update_progress_display(window)

        assert (
            str(raised.value)
            == context.text.Operations.BATCH_CONVERSION_CANCELLED_MESSAGE
        )
        window.set_message.assert_called_once()

    @pytest.mark.parametrize(
        "file_name",
        ["Rock & Roll.mp4", "AT&T report.mp4"],
        ids=["spaced-ampersand", "ampersand-in-a-word"],
    )
    def test_message_is_valid_markup_for_names_with_an_ampersand(
        self, tmp_path: Path, file_name: str, context: AppContext
    ) -> None:
        """Later updates set markup too, so they must escape the file name."""
        manager = BatchStateManager(context, [tmp_path / file_name], "MP3")
        manager.create_progress_dialog()
        label = manager._progress_window.dialog.message_label

        manager._update_progress_display(manager._progress_window)

        assert is_valid_markup(label.set_markup.call_args.args[0])


class TestHandleCancellationUi:
    """``_handle_cancellation_ui`` relabels and disables the Cancel button."""

    def test_without_a_dialog_nothing_is_processed(
        self, manager: BatchStateManager, pending_gtk_events: MagicMock
    ) -> None:
        """No window means no buttons and no event processing."""
        manager._handle_cancellation_ui()

        pending_gtk_events.assert_not_called()

    def test_cancel_button_is_relabelled_and_disabled(
        self,
        dialog_manager: BatchStateManager,
        dialog_class: MagicMock,
        pending_gtk_events: MagicMock,
        context: AppContext,
    ) -> None:
        """Only the Cancel button changes, to ``Cancelling...`` and insensitive."""
        cancel_button = make_button(context.text.UI.CANCEL_BUTTON_LABEL)
        other_button = make_button(context.text.UI.OK_BUTTON_LABEL)
        action_area = dialog_class.return_value.dialog.get_action_area.return_value
        action_area.get_children.return_value = [other_button, cancel_button]

        dialog_manager._handle_cancellation_ui()

        cancel_button.set_label.assert_called_once_with(
            context.text.UI.CANCELLING_BUTTON_LABEL
        )
        cancel_button.set_sensitive.assert_called_once_with(False)
        other_button.set_label.assert_not_called()
        other_button.set_sensitive.assert_not_called()
        assert pending_gtk_events.call_count == 3

    def test_only_the_first_matching_button_is_changed(
        self,
        dialog_manager: BatchStateManager,
        dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """The search stops at the first Cancel button."""
        first_button = make_button(context.text.UI.CANCEL_BUTTON_LABEL)
        second_button = make_button(context.text.UI.CANCEL_BUTTON_LABEL)
        action_area = dialog_class.return_value.dialog.get_action_area.return_value
        action_area.get_children.return_value = [first_button, second_button]

        dialog_manager._handle_cancellation_ui()

        first_button.set_label.assert_called_once()
        second_button.set_label.assert_not_called()

    def test_children_that_are_not_buttons_are_skipped(
        self,
        dialog_manager: BatchStateManager,
        dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """Labels and other widgets in the action area are ignored."""
        label_widget = Gtk.Label()
        label_widget.get_label.return_value = context.text.UI.CANCEL_BUTTON_LABEL
        cancel_button = make_button(context.text.UI.CANCEL_BUTTON_LABEL)
        action_area = dialog_class.return_value.dialog.get_action_area.return_value
        action_area.get_children.return_value = [label_widget, cancel_button]

        dialog_manager._handle_cancellation_ui()

        label_widget.set_label.assert_not_called()
        cancel_button.set_label.assert_called_once()

    def test_buttons_with_another_label_are_left_alone(
        self, dialog_manager: BatchStateManager, dialog_class: MagicMock
    ) -> None:
        """Without a Cancel-labelled button nothing is modified."""
        other_button = make_button("Something else")
        action_area = dialog_class.return_value.dialog.get_action_area.return_value
        action_area.get_children.return_value = [other_button]

        dialog_manager._handle_cancellation_ui()

        other_button.set_label.assert_not_called()
        other_button.set_sensitive.assert_not_called()

    def test_missing_action_area_still_processes_events(
        self,
        dialog_manager: BatchStateManager,
        dialog_class: MagicMock,
        pending_gtk_events: MagicMock,
    ) -> None:
        """A dialog without an action area is tolerated."""
        dialog_class.return_value.dialog.get_action_area.return_value = None

        dialog_manager._handle_cancellation_ui()

        assert pending_gtk_events.call_count == 3


class TestProgressHelpers:
    """The small helpers move through the batch and report its state."""

    def test_is_cancelled_follows_the_state(self, manager: BatchStateManager) -> None:
        """The flag is read from the state record."""
        assert manager.is_cancelled() is False

        manager.state.cancelled = True

        assert manager.is_cancelled() is True

    def test_increment_success_count_adds_one_each_time(
        self, manager: BatchStateManager
    ) -> None:
        """Every success is counted."""
        manager.increment_success_count()
        manager.increment_success_count()

        assert manager.state.successful_conversions == 2

    def test_move_to_next_file_advances_the_index(
        self, manager: BatchStateManager
    ) -> None:
        """The index grows by one per call, even past the end."""
        for step in range(4):
            manager.move_to_next_file()

        assert manager.state.current_index == 4

    def test_current_file_follows_the_index_and_ends_with_none(
        self, manager: BatchStateManager, files: List[Path]
    ) -> None:
        """Files come out in order, then None once the batch is done."""
        seen = []
        while manager.get_current_file() is not None:
            seen.append(manager.get_current_file())
            manager.move_to_next_file()

        assert seen == files
        assert manager.get_current_file() is None

    @pytest.mark.parametrize(
        ("current_index", "expected"),
        [(0, False), (1, False), (2, False), (3, True), (4, True)],
    )
    def test_is_complete_once_the_index_reaches_the_end(
        self, manager: BatchStateManager, current_index: int, expected: bool
    ) -> None:
        """The batch is complete from the moment the index equals its length."""
        manager.state.current_index = current_index

        assert manager.is_complete() is expected

    def test_empty_batch_is_complete_from_the_start(self, context: AppContext) -> None:
        """With no files there is nothing to wait for."""
        manager = BatchStateManager(context, [], "MP3")

        assert manager.is_complete() is True
        assert manager.get_current_file() is None
