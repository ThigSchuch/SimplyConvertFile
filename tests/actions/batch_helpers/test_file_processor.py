"""Tests for the single-worker conversion runner used by batch conversions."""

import gc
import sys
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Iterator, List, Tuple
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.actions.batch_helpers import (
    BatchFileProcessor,
)
from simplyconvertfile.actions.batch_helpers import (
    file_processor as file_processor_module,
)
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter

WAIT_SECONDS = 5


def make_converter(succeeds: bool = True) -> MagicMock:
    """Build a converter double.

    Args:
        succeeds: Value the double's ``convert`` returns.

    Returns:
        MagicMock: Double shaped like ``Converter``.
    """
    converter = MagicMock(spec=Converter, name="converter")
    converter.convert.return_value = succeeds
    return converter


def make_blocking_converter() -> Tuple[MagicMock, threading.Event]:
    """Build a converter whose ``convert`` blocks until ``cancel`` is called.

    Returns:
        Tuple[MagicMock, threading.Event]: The converter double and an event
            that is set once ``convert`` has started running.
    """
    started = threading.Event()
    released = threading.Event()
    converter = make_converter(succeeds=False)

    def block() -> bool:
        started.set()
        released.wait(WAIT_SECONDS)
        return False

    converter.convert.side_effect = block
    converter.cancel.side_effect = released.set
    return converter, started


@pytest.fixture
def converter_factory(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the converter factory in the namespace of the processor.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for ``ConverterFactory``.
    """
    factory = MagicMock(name="ConverterFactory")
    factory.create_converter.return_value = make_converter()
    monkeypatch.setattr(file_processor_module, "ConverterFactory", factory)
    return factory


@pytest.fixture
def processor(context: AppContext) -> Iterator[BatchFileProcessor]:
    """Yield a processor and shut it down when the test ends.

    Yields:
        BatchFileProcessor: A fresh single-worker processor.
    """
    runner = BatchFileProcessor(context)
    yield runner
    runner.shutdown()


class TestConstruction:
    """The constructor sets up the pool and an idle state."""

    def test_class_constants(self) -> None:
        """One worker and a recognisable thread prefix are the defaults."""
        assert BatchFileProcessor.MAX_WORKERS == 1
        assert BatchFileProcessor.THREAD_NAME_PREFIX == "batch-convert"

    def test_defaults_to_a_single_worker(self, processor: BatchFileProcessor) -> None:
        """Without an argument the class constant decides the worker count."""
        assert processor.max_workers == BatchFileProcessor.MAX_WORKERS == 1

    def test_starts_idle(self, processor: BatchFileProcessor) -> None:
        """Nothing is running, complete or available before the first start."""
        assert processor.current_future is None
        assert processor.current_converter is None
        assert processor.is_conversion_complete() is False
        assert processor.get_conversion_result() is None

    @pytest.mark.parametrize("requested", [None, 1, 3], ids=["none", "one", "three"])
    def test_worker_count_is_passed_to_the_thread_pool(
        self, monkeypatch: pytest.MonkeyPatch, requested: Any, context: AppContext
    ) -> None:
        """The pool is built with the requested workers and the thread prefix."""
        executor_class = MagicMock(name="ThreadPoolExecutor")
        monkeypatch.setattr(file_processor_module, "ThreadPoolExecutor", executor_class)

        runner = BatchFileProcessor(context, max_workers=requested)

        expected_workers = 1 if requested is None else requested
        assert runner.max_workers == expected_workers
        executor_class.assert_called_once_with(
            max_workers=expected_workers, thread_name_prefix="batch-convert"
        )
        assert runner.executor is executor_class.return_value

    def test_worker_threads_carry_the_prefix(
        self, processor: BatchFileProcessor
    ) -> None:
        """Conversions run on threads named after the batch."""
        thread_name = processor.executor.submit(
            lambda: threading.current_thread().name
        ).result(timeout=WAIT_SECONDS)

        assert thread_name.startswith("batch-convert")


class TestStartConversion:
    """``start_conversion`` creates a converter and runs it in the background."""

    def test_converter_is_requested_for_batch_mode(
        self,
        processor: BatchFileProcessor,
        converter_factory: MagicMock,
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """The factory gets the file, the format, the output folder and the check."""
        cancel_check = MagicMock(return_value=False)
        file_path = tmp_path / "a.jpg"

        processor.start_conversion(file_path, "PNG", tmp_path / "out", cancel_check)

        converter_factory.create_converter.assert_called_once_with(
            context,
            file_path,
            "PNG",
            batch_mode=True,
            output_dir=tmp_path / "out",
            cancel_check=cancel_check,
        )
        processor.current_future.result(timeout=WAIT_SECONDS)

    def test_output_directory_and_cancel_check_are_optional(
        self,
        processor: BatchFileProcessor,
        converter_factory: MagicMock,
        context: AppContext,
    ) -> None:
        """Both optional arguments default to None."""
        processor.start_conversion(Path("a.jpg"), "PNG")

        converter_factory.create_converter.assert_called_once_with(
            context,
            Path("a.jpg"),
            "PNG",
            batch_mode=True,
            output_dir=None,
            cancel_check=None,
        )
        processor.current_future.result(timeout=WAIT_SECONDS)

    def test_successful_conversion_yields_true_and_the_converter(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """The future resolves to ``(True, converter)`` and ``convert`` ran once."""
        converter = converter_factory.create_converter.return_value

        processor.start_conversion(Path("a.jpg"), "PNG")

        assert processor.current_converter is converter
        assert processor.current_future.result(timeout=WAIT_SECONDS) == (
            True,
            converter,
        )
        converter.convert.assert_called_once_with()

    def test_failed_conversion_yields_false_and_the_converter(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """A conversion that returns False resolves to ``(False, converter)``."""
        converter = make_converter(succeeds=False)
        converter_factory.create_converter.return_value = converter

        processor.start_conversion(Path("a.jpg"), "PNG")

        assert processor.current_future.result(timeout=WAIT_SECONDS) == (
            False,
            converter,
        )

    def test_exception_inside_convert_yields_false_and_the_converter(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """An exception in the worker is turned into a failed result."""
        converter = make_converter()
        converter.convert.side_effect = RuntimeError("tool crashed")
        converter_factory.create_converter.return_value = converter

        processor.start_conversion(Path("a.jpg"), "PNG")

        assert processor.current_future.result(timeout=WAIT_SECONDS) == (
            False,
            converter,
        )

    def test_conversion_runs_on_a_worker_thread(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """``convert`` never runs on the calling (UI) thread."""
        thread_names: List[str] = []
        converter = make_converter()

        def record_thread() -> bool:
            thread_names.append(threading.current_thread().name)
            return True

        converter.convert.side_effect = record_thread
        converter_factory.create_converter.return_value = converter

        processor.start_conversion(Path("a.jpg"), "PNG")
        processor.current_future.result(timeout=WAIT_SECONDS)

        assert len(thread_names) == 1
        assert thread_names[0] != threading.current_thread().name
        assert thread_names[0].startswith("batch-convert")

    def test_unsupported_conversion_yields_a_completed_failed_future(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """Without a converter the caller still gets a finished ``(False, None)``."""
        converter_factory.create_converter.return_value = None

        processor.start_conversion(Path("a.jpg"), "PNG")

        assert processor.current_converter is None
        assert processor.current_future.result(timeout=WAIT_SECONDS) == (False, None)
        assert processor.is_conversion_complete() is True

    def test_starting_again_cancels_the_previous_conversion(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """The previous converter is cancelled and the new one takes its place."""
        first_converter, first_started = make_blocking_converter()
        second_converter = make_converter()
        converter_factory.create_converter.side_effect = [
            first_converter,
            second_converter,
        ]
        processor.start_conversion(Path("one.jpg"), "PNG")
        assert first_started.wait(WAIT_SECONDS)
        first_future = processor.current_future

        processor.start_conversion(Path("two.jpg"), "PNG")

        first_converter.cancel.assert_called_once_with()
        assert processor.current_converter is second_converter
        assert processor.current_future is not first_future
        assert processor.current_future.result(timeout=WAIT_SECONDS) == (
            True,
            second_converter,
        )
        assert first_future.result(timeout=WAIT_SECONDS) == (False, first_converter)


class TestCompletion:
    """``is_conversion_complete`` and ``get_conversion_result`` report progress."""

    def test_running_conversion_is_not_complete_and_has_no_result(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """While the worker is busy nothing is reported and state is kept."""
        converter, started = make_blocking_converter()
        converter_factory.create_converter.return_value = converter
        processor.start_conversion(Path("a.jpg"), "PNG")
        assert started.wait(WAIT_SECONDS)

        assert processor.is_conversion_complete() is False
        assert processor.get_conversion_result() is None

        assert processor.current_future is not None
        assert processor.current_converter is converter
        converter.cancel()

    def test_result_is_returned_once_and_state_is_reset(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """Fetching the result clears the future and converter."""
        converter = converter_factory.create_converter.return_value
        processor.start_conversion(Path("a.jpg"), "PNG")
        processor.current_future.result(timeout=WAIT_SECONDS)

        assert processor.is_conversion_complete() is True
        assert processor.get_conversion_result() == (True, converter)

        assert processor.current_future is None
        assert processor.current_converter is None
        assert processor.is_conversion_complete() is False
        assert processor.get_conversion_result() is None

    def test_result_of_a_failed_converter_creation(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """A missing converter is reported as ``(False, None)``."""
        converter_factory.create_converter.return_value = None
        processor.start_conversion(Path("a.jpg"), "PNG")
        processor.current_future.result(timeout=WAIT_SECONDS)

        assert processor.get_conversion_result() == (False, None)

    def test_future_with_an_exception_gives_a_failed_result(
        self, processor: BatchFileProcessor
    ) -> None:
        """If the future itself failed, the stored converter is returned."""
        converter = make_converter()
        failed_future: Future = Future()
        failed_future.set_exception(RuntimeError("pool failure"))
        processor.current_future = failed_future
        processor.current_converter = converter

        assert processor.get_conversion_result() == (False, converter)

        assert processor.current_future is None
        assert processor.current_converter is None

    def test_cancelled_future_gives_a_failed_result(
        self, processor: BatchFileProcessor
    ) -> None:
        """A future cancelled before it ran counts as complete and failed."""
        converter = make_converter()
        cancelled_future: Future = Future()
        cancelled_future.cancel()
        processor.current_future = cancelled_future
        processor.current_converter = converter

        assert processor.is_conversion_complete() is True
        assert processor.get_conversion_result() == (False, converter)

    def test_complete_future_without_a_converter_is_still_reported(
        self, processor: BatchFileProcessor
    ) -> None:
        """The converter may legitimately be missing from the result."""
        failed_future: Future = Future()
        failed_future.set_exception(RuntimeError("pool failure"))
        processor.current_future = failed_future

        assert processor.get_conversion_result() == (False, None)


class TestCancelCurrentConversion:
    """``cancel_current_conversion`` stops the converter and forgets the work."""

    def test_pending_future_and_converter_are_cancelled(
        self, processor: BatchFileProcessor
    ) -> None:
        """A queued conversion is cancelled and its converter told to stop."""
        released = threading.Event()
        blocker = processor.executor.submit(released.wait, WAIT_SECONDS)
        pending_future = processor.executor.submit(lambda: (True, None))
        converter = make_converter()
        processor.current_future = pending_future
        processor.current_converter = converter

        processor.cancel_current_conversion()

        converter.cancel.assert_called_once_with()
        assert pending_future.cancelled()
        assert processor.current_future is None
        assert processor.current_converter is None
        released.set()
        blocker.result(timeout=WAIT_SECONDS)

    def test_running_conversion_is_told_to_stop_and_forgotten(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """A running worker cannot be interrupted, but its converter is cancelled."""
        converter, started = make_blocking_converter()
        converter_factory.create_converter.return_value = converter
        processor.start_conversion(Path("a.jpg"), "PNG")
        assert started.wait(WAIT_SECONDS)
        running_future = processor.current_future

        processor.cancel_current_conversion()

        converter.cancel.assert_called_once_with()
        assert processor.current_future is None
        assert processor.current_converter is None
        assert running_future.result(timeout=WAIT_SECONDS) == (False, converter)
        assert not running_future.cancelled()

    def test_finished_future_is_left_alone(self, processor: BatchFileProcessor) -> None:
        """A future that already finished is not cancelled."""
        finished_future = MagicMock(spec=Future)
        finished_future.done.return_value = True
        processor.current_future = finished_future

        processor.cancel_current_conversion()

        finished_future.cancel.assert_not_called()
        assert processor.current_future is None

    def test_unfinished_future_is_cancelled(
        self, processor: BatchFileProcessor
    ) -> None:
        """A future that is not done gets a cancel request."""
        unfinished_future = MagicMock(spec=Future)
        unfinished_future.done.return_value = False
        processor.current_future = unfinished_future

        processor.cancel_current_conversion()

        unfinished_future.cancel.assert_called_once_with()

    def test_failure_of_the_converter_cancel_is_suppressed(
        self, processor: BatchFileProcessor
    ) -> None:
        """A converter that fails to cancel does not break the cleanup."""
        converter = make_converter()
        converter.cancel.side_effect = RuntimeError("cannot cancel")
        unfinished_future = MagicMock(spec=Future)
        unfinished_future.done.return_value = False
        processor.current_future = unfinished_future
        processor.current_converter = converter

        processor.cancel_current_conversion()

        unfinished_future.cancel.assert_called_once_with()
        assert processor.current_future is None
        assert processor.current_converter is None

    def test_nothing_running_is_a_no_op(self, processor: BatchFileProcessor) -> None:
        """Cancelling an idle processor is harmless and repeatable."""
        processor.cancel_current_conversion()
        processor.cancel_current_conversion()

        assert processor.current_future is None
        assert processor.current_converter is None


class TestShutdown:
    """``shutdown`` cancels work and closes the pool."""

    def test_cancels_the_running_conversion_and_closes_the_pool(
        self, processor: BatchFileProcessor, converter_factory: MagicMock
    ) -> None:
        """The running converter is cancelled and no more work is accepted."""
        converter, started = make_blocking_converter()
        converter_factory.create_converter.return_value = converter
        processor.start_conversion(Path("a.jpg"), "PNG")
        assert started.wait(WAIT_SECONDS)

        processor.shutdown()

        converter.cancel.assert_called_once_with()
        assert processor.current_future is None
        assert processor.current_converter is None
        with pytest.raises(RuntimeError):
            processor.executor.submit(lambda: None)

    def test_shutdown_waits_for_the_pool(self, context: AppContext) -> None:
        """The pool is shut down with ``wait=True`` so no thread is left behind."""
        runner = BatchFileProcessor(context)
        runner.executor = MagicMock(name="executor")

        runner.shutdown()

        runner.executor.shutdown.assert_called_once_with(wait=True)

    def test_shutdown_can_be_repeated(self, processor: BatchFileProcessor) -> None:
        """Closing an already closed processor does not fail."""
        processor.shutdown()
        processor.shutdown()

        assert processor.current_future is None


class TestFinalizer:
    """``__del__`` releases the pool when the processor is collected."""

    def test_pool_is_shut_down_without_waiting(self, context: AppContext) -> None:
        """Garbage collection must never block on running conversions."""
        runner = BatchFileProcessor(context)
        real_executor = runner.executor
        runner.executor = MagicMock(name="executor")

        runner.__del__()

        runner.executor.shutdown.assert_called_once_with(wait=False)
        real_executor.shutdown(wait=False)

    def test_failed_construction_does_not_raise_from_the_finalizer(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """A constructor that fails early must not leave a failing ``__del__``."""
        unraisable: List[Any] = []
        monkeypatch.setattr(sys, "unraisablehook", unraisable.append)
        failed = False

        try:
            BatchFileProcessor(context, max_workers=0)
        except ValueError:
            failed = True
        gc.collect()

        assert failed
        assert [str(report.exc_value) for report in unraisable] == []

    def test_finalizer_tolerates_a_missing_executor(self) -> None:
        """``__del__`` on an instance whose ``__init__`` never finished is safe."""
        unfinished = BatchFileProcessor.__new__(BatchFileProcessor)

        try:
            unfinished.__del__()
        finally:
            unfinished.executor = MagicMock(name="executor")
