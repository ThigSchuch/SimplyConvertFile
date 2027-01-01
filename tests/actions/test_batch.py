"""Tests for the batch conversion action."""

import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, call

import pytest
from converters.support import END_TO_END_STEMS, PID_ENV_VARIABLE, run_with_deadline

from simplyconvertfile.actions import BatchAction
from simplyconvertfile.actions.batch_helpers import BatchStateManager, FormatValidator
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter
from simplyconvertfile.ui import Gtk

SELECTIVE_CONVERT = f"""
for argument in "$@"; do target="$argument"; done
case "$1" in
  *bad*) echo "bad input" >&2; exit 1 ;;
  *slow*) echo $$ > "${PID_ENV_VARIABLE}"; exec sleep 30 ;;
esac
cp "$1" "$target"
"""


STAGES = [
    "_validate_files",
    "_select_target_format",
    "_setup_output_directory",
    "_perform_batch_conversion",
]


@pytest.fixture
def ui(
    notification_mock: MagicMock,
    error_dialog_class: MagicMock,
    info_dialog_class: MagicMock,
    select_dialog_class: MagicMock,
    choose_format: Callable[[Optional[str]], MagicMock],
    drive_progress_dialog: Callable[..., None],
) -> SimpleNamespace:
    """Bundle the doubles that stand in for the desktop during a batch.

    The format dialog answers ``PNG`` and the progress dialog is driven
    synchronously; tests change either through the returned attributes.

    Args:
        notification_mock: Mock replacing the notification service.
        error_dialog_class: Mock replacing the error dialog class.
        info_dialog_class: Mock replacing the info dialog class.
        select_dialog_class: Mock replacing the format dialog class.
        choose_format: Function scripting the format dialog.
        drive_progress_dialog: Installer of the synchronous progress driver.

    Returns:
        SimpleNamespace: ``notifications``, ``errors``, ``infos``, ``select``,
            ``choose`` and ``drive``.
    """
    choose_format("PNG")
    drive_progress_dialog()
    return SimpleNamespace(
        notifications=notification_mock,
        errors=error_dialog_class,
        infos=info_dialog_class,
        select=select_dialog_class,
        choose=choose_format,
        drive=drive_progress_dialog,
    )


@pytest.fixture
def make_photos(
    make_files: Callable[..., List[Path]], tmp_path: Path
) -> Callable[..., List[str]]:
    """Return a function that creates JPG files and returns their paths.

    Args:
        make_files: Foundation fixture that writes files.
        tmp_path: Per-test directory.

    Returns:
        Callable[..., List[str]]: Function taking the file names.
    """

    def create(*names: str) -> List[str]:
        """Write ``<tmp>/pictures/<name>`` for each name."""
        paths = make_files(tmp_path / "pictures", *names, content="pixels")
        return [str(path) for path in paths]

    return create


@pytest.fixture
def fake_convert(
    fake_bin: Callable[[str, str], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Install a ``convert`` that copies files, fails for ``bad`` and hangs for ``slow``.

    Args:
        fake_bin: Foundation fixture that writes executables into a ``PATH`` folder.
        tmp_path: Per-test directory.
        monkeypatch: Pytest fixture used to export the log locations.

    Returns:
        Path: File where the hanging tool writes its process id.
    """
    pid_path = tmp_path / "fake-tool.pid"
    monkeypatch.setenv(PID_ENV_VARIABLE, str(pid_path))
    fake_bin("convert", SELECTIVE_CONVERT)
    return pid_path


def pictures_dir(tmp_path: Path) -> Path:
    """Return the folder that ``make_photos`` fills.

    Args:
        tmp_path: Per-test directory.

    Returns:
        Path: The folder holding the source files.
    """
    return tmp_path / "pictures"


def names_in(folder: Path, suffix: str) -> List[str]:
    """List the names of the files with one suffix in a folder.

    Args:
        folder: Folder to look in.
        suffix: Extension including the dot.

    Returns:
        List[str]: Sorted file names.
    """
    return sorted(path.name for path in folder.glob(f"*{suffix}"))


def cancel_when(
    condition: Callable[[BatchStateManager], bool],
) -> Callable[[BatchStateManager, int], bool]:
    """Build a tick hook that clicks Cancel the first time a condition holds.

    Args:
        condition: Predicate over the state manager.

    Returns:
        Callable[[BatchStateManager, int], bool]: Hook for ``drive_progress_dialog``.
    """
    clicked: List[bool] = []

    def on_tick(manager: BatchStateManager, tick: int) -> bool:
        if not clicked and condition(manager):
            clicked.append(True)
            handlers = {
                connect_call.args[0]: connect_call.args[1]
                for connect_call in manager._progress_window.dialog.connect.call_args_list
            }
            handlers["response"](MagicMock(), Gtk.ResponseType.CANCEL)
        return False

    return on_tick


def process_is_gone(pid: int, timeout: float = 3.0) -> bool:
    """Wait for a process to disappear.

    Args:
        pid: Process id to watch.
        timeout: Longest time to wait.

    Returns:
        bool: True once the process no longer exists.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


class TestInit:
    """State of a new action."""

    def test_paths_are_converted_and_not_validated(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Strings become paths; nothing is checked until ``run``."""
        action = BatchAction(context, [str(tmp_path / "missing.jpg")])

        assert action.file_paths == [tmp_path / "missing.jpg"]
        assert action.valid_files == []
        assert action.target_format is None
        assert action.state_manager is None
        assert action.output_manager is None


class TestRunStopsEarly:
    """Situations in which nothing is converted."""

    def test_no_files_stops_silently(
        self, ui: SimpleNamespace, context: AppContext
    ) -> None:
        """An empty selection is not an error."""
        assert BatchAction(context, []).run() is False

        ui.infos.assert_not_called()
        ui.errors.assert_not_called()
        ui.select.assert_not_called()

    def test_only_invalid_files_show_the_validation_errors(
        self, ui: SimpleNamespace, tmp_path: Path, context: AppContext
    ) -> None:
        """The user is told how many files were rejected."""
        action = BatchAction(
            context, [str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")]
        )

        assert action.run() is False

        ui.infos.assert_called_once()
        message = ui.infos.call_args.kwargs["message"]
        assert message.startswith("Found 2 validation error(s)")
        ui.select.assert_not_called()
        ui.notifications.notify_batch_started.assert_not_called()

    def test_selection_without_common_formats_shows_the_no_options_error(
        self,
        ui: SimpleNamespace,
        make_photos: Callable[..., List[str]],
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """The error names the source format and nothing is converted."""
        monkeypatch.setattr(
            FormatValidator, "get_common_formats", lambda self, formats: ()
        )

        assert BatchAction(context, make_photos("a.jpg")).run() is False

        ui.infos.assert_called_once()
        assert "No converters available for JPG files" in (
            ui.infos.call_args.kwargs["message"]
        )
        ui.select.assert_not_called()

    def test_cancelled_format_selection_converts_nothing(
        self,
        ui: SimpleNamespace,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """Closing the format dialog ends the run before the batch starts."""
        ui.choose(None)

        assert BatchAction(context, make_photos("a.jpg", "b.jpg")).run() is False

        ui.notifications.notify_batch_started.assert_not_called()

    def test_format_dialog_offers_the_targets_of_the_files(
        self,
        ui: SimpleNamespace,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """The dropdown lists targets common to every selected file."""
        ui.choose(None)

        BatchAction(context, make_photos("a.jpg", "b.jpg")).run()

        choices = ui.select.call_args.kwargs["choices"]
        assert "PNG" in choices
        assert "MP3" not in choices

    @pytest.mark.parametrize("names", [("a.jpg", "b.png"), ("b.png", "a.jpg")])
    def test_the_first_file_decides_the_preselected_format(
        self,
        ui: SimpleNamespace,
        make_photos: Callable[..., List[str]],
        monkeypatch: pytest.MonkeyPatch,
        names: Tuple[str, str],
        context: AppContext,
    ) -> None:
        """The same files always lead to the same suggestion."""
        action = BatchAction(context, make_photos(*names))
        select_format = MagicMock(return_value=None)
        monkeypatch.setattr(action, "_select_format", select_format)

        action.run()

        assert select_format.call_args.args[0] == names[0][-3:].upper()


class TestRunHandlesExceptions:
    """Unexpected errors never escape ``run``."""

    @pytest.mark.parametrize("stage", STAGES)
    def test_exception_in_a_stage_shows_the_unexpected_error_dialog(
        self,
        ui: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        stage: str,
        context: AppContext,
    ) -> None:
        """The failure is reported with its traceback and ``run`` returns False."""
        action = BatchAction(context, [])
        for earlier in STAGES[: STAGES.index(stage)]:
            monkeypatch.setattr(action, earlier, MagicMock(return_value=True))
        monkeypatch.setattr(action, stage, MagicMock(side_effect=RuntimeError("boom")))

        assert action.run() is False

        ui.errors.assert_called_once()
        assert ui.errors.call_args.kwargs["message"] == (
            context.text.Errors.UNEXPECTED_ERROR_MESSAGE
        )
        assert "boom" in ui.errors.call_args.kwargs["error_details"]

    def test_worker_pool_is_shut_down_after_any_outcome(
        self, ui: SimpleNamespace, context: AppContext
    ) -> None:
        """The thread pool does not outlive the run, even when it stops early."""
        action = BatchAction(context, [])
        action.file_processor.shutdown = MagicMock(wraps=action.file_processor.shutdown)

        action.run()

        action.file_processor.shutdown.assert_called_once_with()


@pytest.mark.integration
class TestRunConverts:
    """Whole batches against a fake ``convert`` tool."""

    def test_small_batch_converts_next_to_the_sources(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Every file gets its output beside it and nothing is reported."""
        paths = make_photos("one.jpg", "two.jpg", "three.jpg")

        assert BatchAction(context, paths).run() is True

        folder = pictures_dir(tmp_path)
        assert names_in(folder, ".png") == ["one.png", "three.png", "two.png"]
        assert (folder / "one.png").read_text() == "pixels"
        assert names_in(folder, ".jpg") == ["one.jpg", "three.jpg", "two.jpg"]
        ui.errors.assert_not_called()
        ui.infos.assert_not_called()

    def test_notifications_follow_the_progress_of_the_batch(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """Start, a start/success pair per file, then a summary."""
        BatchAction(context, make_photos("one.jpg", "two.jpg")).run()

        assert ui.notifications.mock_calls == [
            call.notify_batch_started(extension="PNG", total=2),
            call.notify_batch_step_start(file_name="one.jpg", extension="PNG"),
            call.notify_batch_step_success(file_name="one.jpg", extension="PNG"),
            call.notify_batch_step_start(file_name="two.jpg", extension="PNG"),
            call.notify_batch_step_success(file_name="two.jpg", extension="PNG"),
            call.notify_batch_finished(extension="PNG", completed=2, total=2),
        ]

    def test_large_batch_goes_into_an_output_folder(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Above the threshold the results are collected in one folder."""
        override_settings(directory_creation_threshold=2, output_directory_name="out")
        paths = make_photos("a.jpg", "b.jpg", "c.jpg")

        assert BatchAction(context, paths).run() is True

        folder = pictures_dir(tmp_path)
        assert names_in(folder / "out", ".png") == ["a.png", "b.png", "c.png"]
        assert names_in(folder, ".png") == []

    def test_batch_at_the_threshold_stays_beside_the_sources(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """The threshold itself does not create a folder."""
        override_settings(directory_creation_threshold=2, output_directory_name="out")

        BatchAction(context, make_photos("a.jpg", "b.jpg")).run()

        assert not (pictures_dir(tmp_path) / "out").exists()
        assert names_in(pictures_dir(tmp_path), ".png") == ["a.png", "b.png"]

    def test_second_batch_gets_a_fresh_output_folder(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Earlier results are never mixed with new ones."""
        override_settings(directory_creation_threshold=1, output_directory_name="out")
        paths = make_photos("a.jpg", "b.jpg")

        BatchAction(context, paths).run()
        BatchAction(context, paths).run()

        folder = pictures_dir(tmp_path)
        assert names_in(folder / "out", ".png") == ["a.png", "b.png"]
        assert names_in(folder / "out_1", ".png") == ["a.png", "b.png"]

    def test_invalid_files_are_skipped_and_reported_once(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """The valid files still convert after the validation dialog."""
        paths = make_photos("good.jpg") + [str(tmp_path / "missing.jpg")]

        assert BatchAction(context, paths).run() is True

        ui.infos.assert_called_once()
        assert ui.infos.call_args.kwargs["message"].startswith(
            "Found 1 validation error(s)"
        )
        assert names_in(pictures_dir(tmp_path), ".png") == ["good.png"]
        ui.notifications.notify_batch_finished.assert_called_once_with(
            extension="PNG", completed=1, total=1
        )

    def test_awkward_file_names_all_convert(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Spaces, quotes and non-ASCII names survive a whole batch."""
        stems = list(END_TO_END_STEMS.values())

        assert BatchAction(
            context, make_photos(*[f"{stem}.jpg" for stem in stems])
        ).run()

        assert names_in(pictures_dir(tmp_path), ".png") == sorted(
            f"{stem}.png" for stem in stems
        )
        ui.errors.assert_not_called()


@pytest.mark.integration
class TestRunWithFailures:
    """Files that fail do not stop the batch."""

    def test_failing_file_is_reported_after_the_others_finish(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """One summary dialog lists the failure; the rest convert."""
        paths = make_photos("first.jpg", "bad.jpg", "last.jpg")

        assert BatchAction(context, paths).run() is True

        assert names_in(pictures_dir(tmp_path), ".png") == ["first.png", "last.png"]
        ui.errors.assert_called_once()
        assert ui.errors.call_args.kwargs["message"] == (
            context.text.Operations.BATCH_CONVERSION_COMPLETED_WITH_ERRORS_MESSAGE.format(
                error_count=1
            )
        )
        details = ui.errors.call_args.kwargs["error_details"]
        assert "File: bad.jpg" in details
        assert "bad input" in details
        assert "first.jpg" not in details

    def test_failure_notifications_and_summary_count_only_successes(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """The failed file gets a failure notification and is not counted."""
        BatchAction(context, make_photos("first.jpg", "bad.jpg", "last.jpg")).run()

        ui.notifications.notify_batch_step_failure.assert_called_once_with(
            file_name="bad.jpg", extension="PNG"
        )
        ui.notifications.notify_batch_finished.assert_called_once_with(
            extension="PNG", completed=2, total=3
        )

    def test_every_failure_is_listed(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """The summary counts all failed files."""
        assert BatchAction(context, make_photos("bad1.jpg", "bad2.jpg")).run() is True

        message = ui.errors.call_args.kwargs["message"]
        assert message.endswith("2 error(s).")
        details = ui.errors.call_args.kwargs["error_details"]
        assert "File: bad1.jpg" in details and "File: bad2.jpg" in details

    def test_failed_file_leaves_no_output(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Nothing is written for a file that failed."""
        BatchAction(context, make_photos("bad.jpg")).run()

        assert names_in(pictures_dir(tmp_path), ".png") == []

    def test_output_folder_is_removed_when_every_file_failed(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """A batch that produced nothing does not leave an empty folder behind."""
        override_settings(directory_creation_threshold=1, output_directory_name="out")

        BatchAction(context, make_photos("bad1.jpg", "bad2.jpg")).run()

        assert not (pictures_dir(tmp_path) / "out").exists()


@pytest.mark.integration
class TestCancellation:
    """The user clicks Cancel while a batch runs."""

    def test_cancelling_during_a_conversion_stops_it(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """The running tool is killed and the batch ends quickly."""
        ui.drive(cancel_when(lambda manager: fake_convert.exists()))
        action = BatchAction(context, make_photos("slow1.jpg", "slow2.jpg"))

        outcome = run_with_deadline(action.run, seconds=20)

        assert outcome.finished
        assert outcome.error is None
        assert outcome.value is True
        assert names_in(pictures_dir(tmp_path), ".png") == []
        assert process_is_gone(int(fake_convert.read_text()))

    def test_cancelled_batch_reports_the_progress_made(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Files finished before the click are kept and counted."""
        ui.drive(
            cancel_when(
                lambda manager: manager.state.current_index == 1
                and fake_convert.exists()
            )
        )
        action = BatchAction(context, make_photos("a.jpg", "slow.jpg", "c.jpg"))

        outcome = run_with_deadline(action.run, seconds=20)

        assert outcome.finished and outcome.value is True
        assert names_in(pictures_dir(tmp_path), ".png") == ["a.png"]
        assert (
            ui.notifications.notify_cancelled_conversion.call_args_list.count(
                call(extension="PNG", completed=1, total=3, is_batch=True)
            )
            == 1
        )
        ui.notifications.notify_batch_finished.assert_not_called()

    def test_cancelled_batch_shows_no_error_summary(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        context: AppContext,
    ) -> None:
        """Files that failed before the click are not reported after it."""
        ui.drive(
            cancel_when(
                lambda manager: manager.state.current_index == 1
                and fake_convert.exists()
            )
        )
        action = BatchAction(context, make_photos("bad.jpg", "slow.jpg"))

        outcome = run_with_deadline(action.run, seconds=20)

        assert outcome.finished
        ui.errors.assert_not_called()
        ui.notifications.notify_batch_step_failure.assert_called_once_with(
            file_name="bad.jpg", extension="PNG"
        )

    def test_empty_output_folder_is_removed_after_cancelling(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Nothing was produced, so no folder is left behind."""
        override_settings(directory_creation_threshold=1, output_directory_name="out")
        ui.drive(cancel_when(lambda manager: fake_convert.exists()))
        action = BatchAction(context, make_photos("slow1.jpg", "slow2.jpg"))

        outcome = run_with_deadline(action.run, seconds=20)

        assert outcome.finished
        assert not (pictures_dir(tmp_path) / "out").exists()

    def test_output_folder_with_results_is_kept_after_cancelling(
        self,
        ui: SimpleNamespace,
        fake_convert: Path,
        make_photos: Callable[..., List[str]],
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
        context: AppContext,
    ) -> None:
        """Converted files are never deleted by the cleanup."""
        override_settings(directory_creation_threshold=1, output_directory_name="out")
        ui.drive(
            cancel_when(
                lambda manager: manager.state.current_index == 1
                and fake_convert.exists()
            )
        )
        action = BatchAction(context, make_photos("a.jpg", "slow.jpg"))

        outcome = run_with_deadline(action.run, seconds=20)

        assert outcome.finished
        assert names_in(pictures_dir(tmp_path) / "out", ".png") == ["a.png"]


@pytest.fixture
def ready_action(tmp_path: Path, context: AppContext) -> BatchAction:
    """Return an action with a state manager for two files, as a run leaves it.

    Args:
        tmp_path: Per-test directory.

    Returns:
        BatchAction: Action with ``valid_files``, ``target_format`` and state set.
    """
    action = BatchAction(context, [])
    action.valid_files = [tmp_path / "a.jpg", tmp_path / "b.jpg"]
    action.target_format = "PNG"
    action.state_manager = BatchStateManager(context, action.valid_files, "PNG")
    return action


class TestGuards:
    """Steps that do nothing when there is nothing to do."""

    def test_format_selection_needs_valid_files(
        self, ui: SimpleNamespace, context: AppContext
    ) -> None:
        """Without valid files no dialog is shown."""
        assert BatchAction(context, [])._select_target_format() is False

        ui.select.assert_not_called()

    def test_output_directory_needs_valid_files(self, context: AppContext) -> None:
        """Without valid files no folder is prepared."""
        action = BatchAction(context, [])

        assert action._setup_output_directory() is False
        assert action.output_manager is None

    @pytest.mark.parametrize("missing", ["files", "format"])
    def test_conversion_needs_files_and_a_format(
        self, ui: SimpleNamespace, tmp_path: Path, missing: str, context: AppContext
    ) -> None:
        """Nothing starts, and nobody is notified, when either is missing."""
        action = BatchAction(context, [])
        action.valid_files = [] if missing == "files" else [tmp_path / "a.jpg"]
        action.target_format = None if missing == "format" else "PNG"

        action._perform_batch_conversion()

        assert action.state_manager is None
        ui.notifications.notify_batch_started.assert_not_called()

    def test_result_after_the_last_file_is_ignored(
        self, ready_action: BatchAction
    ) -> None:
        """A late callback cannot count a file that does not exist."""
        ready_action.state_manager.state.current_index = 2

        ready_action._process_conversion_result(True, None)

        assert ready_action.state_manager.state.successful_conversions == 0
        assert ready_action.state_manager.state.current_index == 2

    def test_next_conversion_needs_a_current_file(
        self, ready_action: BatchAction, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Once every file is done nothing new is started."""
        ready_action.state_manager.state.current_index = 2
        monkeypatch.setattr(
            ready_action.file_processor, "start_conversion", MagicMock()
        )

        ready_action._start_next_conversion()

        ready_action.file_processor.start_conversion.assert_not_called()

    def test_finished_conversion_without_a_result_is_ignored(
        self, ready_action: BatchAction, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A completed future that yields nothing records no error."""
        monkeypatch.setattr(
            ready_action.file_processor, "is_conversion_complete", lambda: True
        )
        monkeypatch.setattr(
            ready_action.file_processor, "get_conversion_result", lambda: None
        )

        ready_action._handle_progress_update()

        assert ready_action.error_handler.has_errors() is False
        assert ready_action.state_manager.state.current_index == 0

    def test_summary_needs_a_state_manager(
        self, ui: SimpleNamespace, context: AppContext
    ) -> None:
        """No batch ran, so nothing is announced."""
        BatchAction(context, [])._show_completion_results()

        assert ui.notifications.mock_calls == []

    def test_cleanup_without_an_output_manager_does_nothing(
        self, context: AppContext
    ) -> None:
        """Small batches have no folder to remove."""
        BatchAction(context, [])._cleanup_empty_output_directory()


class TestResultProcessing:
    """Handling of individual conversion results."""

    @pytest.fixture
    def action(self, tmp_path: Path, context: AppContext) -> BatchAction:
        """Return an action with a ready state manager for two files.

        Args:
            tmp_path: Per-test directory.

        Returns:
            BatchAction: Action prepared as ``_perform_batch_conversion`` leaves it.
        """
        action = BatchAction(context, [])
        action.valid_files = [tmp_path / "a.jpg", tmp_path / "b.jpg"]
        action.target_format = "PNG"
        action.state_manager = BatchStateManager(context, action.valid_files, "PNG")
        return action

    def test_error_is_recorded_with_the_converter_details(
        self, action: BatchAction, notification_mock: MagicMock, tmp_path: Path
    ) -> None:
        """The message and command come from the converter."""
        converter = MagicMock(spec=Converter)
        converter.get_last_error.return_value = "boom"
        converter.get_last_command.return_value = "convert a b"
        converter.file = tmp_path / "a.jpg"
        converter.format = "PNG"

        action._record_conversion_error(tmp_path / "a.jpg", converter)

        formatted = action.error_handler.get_formatted_errors()
        assert "File: a.jpg" in formatted
        assert "Error: boom" in formatted
        assert "convert a b" in formatted
        notification_mock.notify_batch_step_failure.assert_called_once_with(
            file_name="a.jpg", extension="PNG"
        )

    @pytest.mark.parametrize("last_error", [None, "", "   \n"])
    def test_missing_error_text_gets_a_default_message(
        self, action: BatchAction, tmp_path: Path, last_error: Optional[str]
    ) -> None:
        """A silent failure is still described."""
        converter = MagicMock(spec=Converter)
        converter.get_last_error.return_value = last_error
        converter.get_last_command.return_value = None
        converter.file = tmp_path / "a.jpg"
        converter.format = "PNG"

        action._record_conversion_error(tmp_path / "a.jpg", converter)

        assert "Error: Conversion failed" in action.error_handler.get_formatted_errors()

    def test_failure_without_a_converter_is_recorded(
        self, action: BatchAction, tmp_path: Path
    ) -> None:
        """A file the factory could not handle is reported too."""
        action._record_conversion_error(tmp_path / "a.jpg", None)

        assert action.error_handler.get_error_count() == 1
        assert "Error: Conversion failed" in action.error_handler.get_formatted_errors()

    def test_no_failure_notification_once_cancelled(
        self, action: BatchAction, notification_mock: MagicMock, tmp_path: Path
    ) -> None:
        """A conversion killed by the user is not announced as a failure."""
        action.state_manager.state.cancelled = True

        action._record_conversion_error(tmp_path / "a.jpg", None)

        notification_mock.notify_batch_step_failure.assert_not_called()

    def test_success_counts_and_moves_to_the_next_file(
        self,
        action: BatchAction,
        notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The counter and the position advance together."""
        monkeypatch.setattr(action, "_start_next_conversion", MagicMock())

        action._process_conversion_result(True, MagicMock(spec=Converter))

        assert action.state_manager.state.successful_conversions == 1
        assert action.state_manager.state.current_index == 1
        action._start_next_conversion.assert_called_once_with()

    def test_last_result_does_not_start_another_conversion(
        self, action: BatchAction, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The batch ends after the final file."""
        monkeypatch.setattr(action, "_start_next_conversion", MagicMock())
        action.state_manager.state.current_index = 1

        action._process_conversion_result(False, None)

        assert action.state_manager.is_complete()
        action._start_next_conversion.assert_not_called()

    def test_results_without_a_state_manager_are_ignored(
        self, context: AppContext
    ) -> None:
        """Late callbacks after the batch ended do nothing."""
        action = BatchAction(context, [])

        action._process_conversion_result(True, None)
        action._handle_progress_update()
        action._start_next_conversion()

        assert action.error_handler.has_errors() is False

    def test_progress_update_starts_the_next_conversion_when_idle(
        self, action: BatchAction, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With no conversion running the next file is started."""
        monkeypatch.setattr(action, "_start_next_conversion", MagicMock())

        action._handle_progress_update()

        action._start_next_conversion.assert_called_once_with()

    def test_cancellation_is_forwarded_to_the_file_processor(
        self, action: BatchAction, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Clicking Cancel stops the conversion in progress."""
        monkeypatch.setattr(
            action.file_processor, "cancel_current_conversion", MagicMock()
        )

        action._handle_cancellation()

        action.file_processor.cancel_current_conversion.assert_called_once_with()
