"""Tests for the base converter: setup, command building and the convert workflow."""

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock

import pytest
from converters.support import (
    END_TO_END_STEMS,
    FakeToolbox,
    ProgressWindowController,
    run_with_deadline,
)

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter
from simplyconvertfile.converters.helpers import conversion_manager as manager_module
from simplyconvertfile.converters.helpers import error_manager as error_manager_module

MakeConverter = Callable[..., Converter]

END_TO_END = pytest.mark.parametrize(
    "stem", list(END_TO_END_STEMS.values()), ids=list(END_TO_END_STEMS)
)


@pytest.fixture
def make_converter(tmp_path: Path, context: AppContext) -> MakeConverter:
    """Return a function that writes a source file and wraps it in a converter.

    Args:
        tmp_path: Per-test directory provided by pytest.

    Returns:
        MakeConverter: Function taking the file name and target format.
    """

    def create(
        filename: str = "photo.jpg",
        target_format: str = "PNG",
        batch_mode: bool = True,
        output_dir: Optional[Path] = None,
        **kwargs: Any,
    ) -> Converter:
        """Create ``<tmp>/in/<filename>`` and a converter for it."""
        source = tmp_path / "in" / filename
        source.parent.mkdir(exist_ok=True)
        source.write_text("source content")
        return Converter(
            context,
            source,
            target_format,
            batch_mode=batch_mode,
            output_dir=output_dir,
            **kwargs,
        )

    return create


@pytest.fixture
def temp_leftovers(temp_sandbox: Path) -> Callable[[], List[Path]]:
    """Return a function listing what is left in the converter temp folder.

    Args:
        temp_sandbox: Folder that receives every ``TempFileManager`` artifact.

    Returns:
        Callable[[], List[Path]]: Function returning the entries, sorted.
    """

    def list_entries() -> List[Path]:
        """List the entries, or nothing when the folder was never created."""
        return sorted(temp_sandbox.iterdir()) if temp_sandbox.exists() else []

    return list_entries


@pytest.fixture
def no_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
) -> None:
    """Make every external tool count as missing and pin the package manager.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to change the environment.
    """
    empty_dir = tmp_path / "empty-path"
    empty_dir.mkdir()
    monkeypatch.setenv("PATH", str(empty_dir))
    monkeypatch.setattr(context.dependencies, "_detected_manager", "apt")


@pytest.fixture
def failure_dialog(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the dialog the error manager shows after a failed conversion.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="ErrorDialogWindow")
    monkeypatch.setattr(error_manager_module, "ErrorDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def missing_tool_dialog(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the dialog the conversion manager shows for a missing tool.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="ErrorDialogWindow")
    monkeypatch.setattr(manager_module, "ErrorDialogWindow", dialog_class)
    return dialog_class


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


class TestConstruction:
    """State the converter derives from its arguments."""

    def test_target_format_is_uppercased(self, make_converter: MakeConverter) -> None:
        """Formats are upper case everywhere else in the code."""
        assert make_converter(target_format="png").format == "PNG"

    def test_timeout_defaults_to_thirty_seconds(
        self, make_converter: MakeConverter
    ) -> None:
        """Without an option the documented default applies."""
        assert make_converter().timeout_ms == 30000

    def test_timeout_option_is_kept(self, make_converter: MakeConverter) -> None:
        """``timeout_ms`` overrides the default."""
        assert make_converter(timeout_ms=1234).timeout_ms == 1234

    def test_target_sits_next_to_the_source(
        self, make_converter: MakeConverter, tmp_path: Path
    ) -> None:
        """The extension is replaced and the folder stays."""
        assert make_converter().target_file == tmp_path / "in" / "photo.png"

    def test_target_goes_to_the_output_directory(
        self, make_converter: MakeConverter, tmp_path: Path
    ) -> None:
        """Batch conversions write into the chosen folder."""
        output_dir = tmp_path / "converted"

        converter = make_converter(output_dir=output_dir)

        assert converter.target_file == output_dir / "photo.png"

    def test_compound_extension_is_replaced_as_a_whole(
        self, make_converter: MakeConverter, tmp_path: Path
    ) -> None:
        """``backup.tar.bz2`` becomes ``backup.tar.xz``, not ``backup.tar.tar.xz``."""
        converter = make_converter("backup.tar.bz2", "TAR.XZ")

        assert converter.target_file == tmp_path / "in" / "backup.tar.xz"

    def test_existing_target_is_never_overwritten(
        self, make_converter: MakeConverter, tmp_path: Path, make_files: Callable
    ) -> None:
        """A taken name gets the next free ``(n)`` counter."""
        make_files(tmp_path / "in", "photo.png", "photo (1).png")

        converter = make_converter()

        assert converter.target_file == tmp_path / "in" / "photo (2).png"

    def test_command_comes_from_the_shipped_template(
        self, make_converter: MakeConverter
    ) -> None:
        """The command is ready right after construction."""
        converter = make_converter()

        argv = converter.steps[0].argv
        assert argv[0] == "convert"
        assert argv[1] == str(converter.file)
        assert argv[-1] == str(converter.target_file)

    def test_command_writes_to_the_unique_target_name(
        self, make_converter: MakeConverter, tmp_path: Path, make_files: Callable
    ) -> None:
        """The command must not point at the file that already exists."""
        make_files(tmp_path / "in", "photo.png")

        converter = make_converter()

        assert converter.steps[0].argv[-1] == str(tmp_path / "in" / "photo (1).png")

    def test_missing_template_leaves_the_command_empty(
        self,
        make_converter: MakeConverter,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """Without a template there is nothing to run."""
        override_settings(image_rules={"default": None, "by_target": {}})

        converter = make_converter()

        assert converter.steps == []
        assert converter.command_line is None

    def test_command_line_joins_the_steps(
        self,
        make_converter: MakeConverter,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """The whole command can be shown as one line."""
        override_settings(
            image_rules={
                "default": ["tool_a '{input}'", "tool_b '{output}' | tool_c"],
                "by_target": {},
            }
        )

        converter = make_converter()

        assert converter.command_line == (
            f"tool_a {converter.file} && tool_b {converter.target_file} | tool_c"
        )

    def test_repr_names_the_source_and_the_target(
        self, make_converter: MakeConverter
    ) -> None:
        """The representation shows the conversion."""
        converter = make_converter()

        assert (
            repr(converter) == f"Converter({converter.file} -> {converter.target_file})"
        )


class TestConverterType:
    """Selection of the ``<type>_rules`` section."""

    @pytest.mark.parametrize(
        ("filename", "target_format", "expected_type"),
        [
            ("photo.jpg", "PNG", "image"),
            ("song.mp3", "WAV", "audio"),
            ("clip.mp4", "AVI", "video"),
            ("report.docx", "PDF", "office"),
            ("notes.md", "HTML", "markup"),
            ("backup.tar.bz2", "ZIP", "archive"),
            ("book.mobi", "DOCX", "special"),
        ],
    )
    def test_type_follows_the_formats(
        self,
        make_converter: MakeConverter,
        filename: str,
        target_format: str,
        expected_type: str,
    ) -> None:
        """Group and special rules decide the type."""
        converter = make_converter(filename, target_format)

        assert converter.get_converter_type() == expected_type

    def test_special_rule_beats_the_format_group(
        self,
        make_converter: MakeConverter,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """A user rule for the pair takes over from the group default."""
        override_settings(
            special_rules=[
                {"from": "JPG", "to": "PNG", "command": "tool '{input}' '{output}'"}
            ]
        )

        converter = make_converter("photo.jpg", "PNG")

        assert converter.get_converter_type() == "special"
        assert converter.steps[0].argv[0] == "tool"


class TestAccessors:
    """Error and command accessors delegate to the error manager."""

    def test_nothing_is_recorded_before_a_conversion(
        self, make_converter: MakeConverter
    ) -> None:
        """A fresh converter has no error and no last command."""
        converter = make_converter()

        assert converter.get_last_error() is None
        assert converter.get_last_command() is None

    def test_recorded_error_and_command_are_returned(
        self, make_converter: MakeConverter
    ) -> None:
        """The accessors read what the error manager stored."""
        converter = make_converter()

        converter.error_manager.set_error("it broke", "convert a b")

        assert converter.get_last_error() == "it broke"
        assert converter.get_last_command() == "convert a b"


class TestValidTargetFile:
    """``valid_target_file`` renames the target when it is taken."""

    def test_free_name_is_kept(self, make_converter: MakeConverter) -> None:
        """Nothing changes when the target does not exist."""
        converter = make_converter()
        before = converter.target_file

        converter.valid_target_file()

        assert converter.target_file == before

    def test_taken_name_gets_the_next_free_counter(
        self, make_converter: MakeConverter, make_files: Callable
    ) -> None:
        """The counter skips names that already exist."""
        converter = make_converter()
        make_files(converter.target_file.parent, "photo.png", "photo (1).png")
        converter.target_file = converter.target_file.parent / "photo.png"

        converter.valid_target_file()

        assert converter.target_file.name == "photo (2).png"


@pytest.mark.integration
class TestConvertInBatchMode:
    """The full workflow without dialogs, against fake command-line tools."""

    def test_successful_conversion_writes_the_target(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """The tool runs once and the output appears next to the source."""
        fake_toolbox.copy_tool("convert")
        converter = make_converter()

        succeeded = converter.convert()

        assert succeeded is True
        assert converter.target_file.read_text() == "source content"
        assert converter.file.read_text() == "source content"
        calls = fake_toolbox.calls_to("convert")
        assert len(calls) == 1
        assert calls[0][0] == str(converter.file)
        assert calls[0][-1] == str(converter.target_file)
        assert converter.get_last_error() is None

    def test_existing_output_is_left_untouched(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        tmp_path: Path,
    ) -> None:
        """The new file takes the next free name."""
        fake_toolbox.copy_tool("convert")
        existing = tmp_path / "in" / "photo.png"
        existing.parent.mkdir()
        existing.write_text("older result")
        converter = make_converter()

        assert converter.convert() is True

        assert existing.read_text() == "older result"
        assert (tmp_path / "in" / "photo (1).png").read_text() == "source content"

    def test_output_directory_receives_the_file(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """Batch output goes to the requested folder."""
        fake_toolbox.copy_tool("convert")
        output_dir = tmp_path / "converted"
        output_dir.mkdir()
        converter = make_converter(output_dir=output_dir)

        assert converter.convert() is True

        assert (output_dir / "photo.png").read_text() == "source content"
        assert not (tmp_path / "in" / "photo.png").exists()

    @END_TO_END
    def test_awkward_file_names_convert(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, stem: str
    ) -> None:
        """Spaces, quotes, parentheses and non-ASCII text survive the shell."""
        fake_toolbox.copy_tool("convert")
        converter = make_converter(f"{stem}.jpg")

        succeeded = converter.convert()

        assert succeeded is True, converter.get_last_error()
        assert converter.target_file.name == f"{stem}.png"
        assert converter.target_file.read_text() == "source content"

    def test_office_conversion_moves_the_result_and_cleans_up(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """A multi-step conversion produces the output and removes its temp folder."""
        fake_toolbox.libreoffice()
        converter = make_converter("report.docx", "PDF")

        succeeded = converter.convert()

        assert succeeded is True, converter.get_last_error()
        assert converter.target_file.read_text() == "source content"
        assert temp_leftovers() == []

    @END_TO_END
    def test_awkward_file_names_convert_through_libreoffice(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        temp_leftovers: Callable[[], List[Path]],
        stem: str,
    ) -> None:
        """The multi-step office conversion also works for awkward names."""
        fake_toolbox.libreoffice()
        converter = make_converter(f"{stem}.docx", "PDF")

        succeeded = converter.convert()

        assert succeeded is True, converter.get_last_error()
        assert converter.target_file.name == f"{stem}.pdf"
        assert converter.target_file.read_text() == "source content"
        assert temp_leftovers() == []

    def test_failing_tool_fails_the_conversion(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """The tool's message is kept and the partial output is removed."""
        fake_toolbox.failing_tool("convert", "boom", leave_partial_output=True)
        converter = make_converter()

        succeeded = converter.convert()

        assert succeeded is False
        assert "boom" in converter.get_last_error()
        assert "convert" in converter.get_last_command()
        assert not converter.target_file.exists()

    def test_failing_multi_step_conversion_leaves_no_temp_files(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """The temp folder is removed even when a step fails."""
        fake_toolbox.failing_tool("libreoffice", "lo failed")
        converter = make_converter("report.docx", "PDF")

        succeeded = converter.convert()

        assert succeeded is False
        assert "lo failed" in converter.get_last_error()
        assert temp_leftovers() == []

    def test_tool_that_exits_cleanly_without_output_is_a_failure(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """LibreOffice may exit 0 without writing a file; nothing must be moved."""
        fake_toolbox.libreoffice(create_output=False)
        fake_toolbox.mover()
        converter = make_converter("report.docx", "PDF")

        succeeded = converter.convert()

        assert succeeded is False
        assert fake_toolbox.calls_to("mv") == []
        assert not converter.target_file.exists()
        assert temp_leftovers() == []

    def test_missing_tool_fails_without_running_anything(
        self, make_converter: MakeConverter, no_tools: None
    ) -> None:
        """The error names the tool that is not installed."""
        converter = make_converter()

        succeeded = converter.convert()

        assert succeeded is False
        assert "convert" in converter.get_last_error()
        assert not converter.target_file.exists()

    def test_missing_tool_still_removes_the_temp_files(
        self,
        make_converter: MakeConverter,
        no_tools: None,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """Temp resources created for the command are released on this path too."""
        converter = make_converter("report.docx", "PDF")

        assert converter.convert() is False

        assert temp_leftovers() == []

    def test_convert_can_run_again_after_a_failure(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """A second call works once the tool is fixed."""
        fake_toolbox.failing_tool("convert", "boom")
        converter = make_converter()
        assert converter.convert() is False

        fake_toolbox.copy_tool("convert")

        assert converter.convert() is True
        assert converter.target_file.read_text() == "source content"


@pytest.mark.integration
class TestMultiFileOutput:
    """A multi-frame source ends up in a folder named after the file."""

    def test_numbered_files_are_gathered_into_a_folder(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """The folder becomes the target and holds every frame."""
        fake_toolbox.numbered_tool("convert", 3)
        converter = make_converter("anim.gif", "PNG")

        assert converter.convert() is True

        folder = tmp_path / "in" / "anim"
        assert converter.target_file == folder
        assert sorted(path.name for path in folder.iterdir()) == [
            "anim-0.png",
            "anim-1.png",
            "anim-2.png",
        ]
        assert sorted(path.name for path in (tmp_path / "in").iterdir()) == [
            "anim",
            "anim.gif",
        ]

    def test_folder_goes_to_the_output_directory(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """Batch output keeps the frames out of the source folder."""
        fake_toolbox.numbered_tool("convert", 2)
        output_dir = tmp_path / "converted"
        output_dir.mkdir()
        converter = make_converter("anim.gif", "PNG", output_dir=output_dir)

        assert converter.convert() is True

        assert converter.target_file == output_dir / "anim"
        assert len(list((output_dir / "anim").iterdir())) == 2
        assert sorted(path.name for path in (tmp_path / "in").iterdir()) == ["anim.gif"]

    def test_existing_folder_is_not_mixed_with_the_new_frames(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """Converting twice keeps the first result."""
        fake_toolbox.numbered_tool("convert", 2)
        converter = make_converter("anim.gif", "PNG")
        assert converter.convert() is True
        second = make_converter("anim.gif", "PNG")

        assert second.convert() is True

        assert second.target_file == tmp_path / "in" / "anim (1)"
        assert len(list((tmp_path / "in" / "anim").iterdir())) == 2
        assert len(list((tmp_path / "in" / "anim (1)").iterdir())) == 2

    def test_single_file_result_is_not_put_in_a_folder(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """A one-frame source still gives the file that was asked for."""
        fake_toolbox.copy_tool("convert")
        converter = make_converter("still.gif", "PNG")

        assert converter.convert() is True

        assert converter.target_file == tmp_path / "in" / "still.png"
        assert converter.target_file.is_file()

    def test_failed_conversion_does_not_gather_anything(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox, tmp_path: Path
    ) -> None:
        """Nothing is moved when the tool reports an error."""
        fake_toolbox.failing_tool("convert", "boom")
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "anim-0.png").write_text("someone else's file")
        converter = make_converter("anim.gif", "PNG")

        assert converter.convert() is False

        assert (tmp_path / "in" / "anim-0.png").read_text() == "someone else's file"
        assert not (tmp_path / "in" / "anim").exists()


class TestConvertInteractively:
    """The workflow with progress window and dialogs."""

    def test_success_uses_the_progress_window(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        progress_window: ProgressWindowController,
    ) -> None:
        """The window opens, the file is written and the window is closed."""
        fake_toolbox.copy_tool("convert")
        converter = make_converter(batch_mode=False)

        succeeded = converter.convert()

        assert succeeded is True
        assert converter.target_file.read_text() == "source content"
        assert len(progress_window.windows) == 1
        assert progress_window.window.destroyed is True

    def test_failure_shows_one_error_dialog_with_the_details(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        progress_window: ProgressWindowController,
        failure_dialog: MagicMock,
    ) -> None:
        """The dialog names the file, the conversion, the error and the command."""
        fake_toolbox.failing_tool("convert", "boom")
        converter = make_converter(batch_mode=False)

        succeeded = converter.convert()

        assert succeeded is False
        failure_dialog.assert_called_once()
        details = failure_dialog.call_args.kwargs["error_details"]
        assert "File: photo.jpg" in details
        assert "JPG → PNG" in details or "JPEG → PNG" in details
        assert "boom" in details
        assert "convert" in details
        failure_dialog.return_value.run.assert_called_once_with()

    def test_failure_sends_a_notification(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        progress_window: ProgressWindowController,
        failure_dialog: MagicMock,
        send_notification_mock: MagicMock,
    ) -> None:
        """The user is told even when the dialog is dismissed."""
        fake_toolbox.failing_tool("convert", "boom")

        make_converter(batch_mode=False).convert()

        send_notification_mock.assert_called_once()

    def test_batch_failure_shows_no_dialog_and_no_notification(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        failure_dialog: MagicMock,
        send_notification_mock: MagicMock,
    ) -> None:
        """Batch mode collects errors instead of interrupting the user."""
        fake_toolbox.failing_tool("convert", "boom")

        make_converter(batch_mode=True).convert()

        failure_dialog.assert_not_called()
        send_notification_mock.assert_not_called()

    def test_missing_tool_shows_the_install_dialog_instead_of_a_progress_window(
        self,
        make_converter: MakeConverter,
        no_tools: None,
        progress_window: ProgressWindowController,
        missing_tool_dialog: MagicMock,
    ) -> None:
        """The user learns which tool to install; nothing starts."""
        converter = make_converter(batch_mode=False)

        succeeded = converter.convert()

        assert succeeded is False
        missing_tool_dialog.assert_called_once()
        message = missing_tool_dialog.call_args.kwargs["message"]
        assert "convert" in message
        assert progress_window.windows == []


@pytest.mark.integration
class TestCancellation:
    """Stopping a conversion that is running."""

    def test_cancel_check_option_stops_a_running_tool(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """The batch action's check ends the tool and removes the partial file."""
        fake_toolbox.slow_tool("convert")
        cancelled = threading.Event()
        timer = threading.Timer(0.3, cancelled.set)
        timer.daemon = True
        timer.start()
        converter = make_converter(cancel_check=cancelled.is_set)

        outcome = run_with_deadline(converter.convert, seconds=10)

        assert outcome.finished
        assert outcome.value is False
        assert not converter.target_file.exists()
        pid = fake_toolbox.read_pid()
        assert pid is not None
        assert process_is_gone(pid)
        timer.cancel()

    def test_cancel_method_stops_a_running_tool(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """``cancel()`` called from another thread ends the running conversion."""
        fake_toolbox.slow_tool("convert")
        converter = make_converter()
        results: List[bool] = []
        worker = threading.Thread(
            target=lambda: results.append(converter.convert()), daemon=True
        )
        worker.start()
        assert fake_toolbox.read_pid() is not None

        converter.cancel()
        worker.join(5)

        assert not worker.is_alive()
        assert results == [False]
        assert not converter.target_file.exists()

    def test_cancel_method_kills_the_tool_process(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """No orphaned process keeps running after ``cancel()``."""
        fake_toolbox.slow_tool("convert")
        converter = make_converter()
        worker = threading.Thread(target=converter.convert, daemon=True)
        worker.start()
        pid = fake_toolbox.read_pid()
        assert pid is not None

        converter.cancel()

        assert process_is_gone(pid)

    def test_cancelling_an_idle_converter_does_not_raise(
        self, make_converter: MakeConverter
    ) -> None:
        """Calling ``cancel()`` before or after a run is harmless."""
        make_converter().cancel()

    def test_cancellation_sends_the_cancelled_notification(
        self,
        make_converter: MakeConverter,
        fake_toolbox: FakeToolbox,
        progress_window: ProgressWindowController,
        send_notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """The user is told which conversion was cancelled."""
        fake_toolbox.slow_tool("convert")
        cancelled = threading.Event()
        timer = threading.Timer(0.3, cancelled.set)
        timer.daemon = True
        timer.start()
        converter = make_converter(batch_mode=False, cancel_check=cancelled.is_set)

        outcome = run_with_deadline(converter.convert, seconds=10)

        assert outcome.finished
        assert outcome.value is False
        send_notification_mock.assert_called_once()
        assert send_notification_mock.call_args.args[0] == (
            context.text.Notifications.SINGLE_CONVERSION_CANCELLED_TITLE
        )
        timer.cancel()


class ImageConverter(Converter):
    """Subclass whose name selects the template section when no rule applies."""


class TestConverterTypeFallback:
    """Type chosen when neither a rule nor a format group decides it."""

    def test_subclass_name_selects_the_template_section(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """``ImageConverter`` uses the image templates for unknown formats."""
        converter = ImageConverter(
            context, tmp_path / "data.foo", "BAR", batch_mode=True
        )

        assert converter.get_converter_type() == "image"
        assert converter.steps[0].argv[0] == "convert"

    def test_plain_converter_has_no_template_for_unknown_formats(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Nothing is guessed when no information is available."""
        converter = Converter(context, tmp_path / "data.foo", "BAR", batch_mode=True)

        assert converter.steps == []

    def test_converter_without_a_command_fails_cleanly(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Converting with nothing to run reports an error instead of raising."""
        source = tmp_path / "data.foo"
        source.write_text("x")
        converter = Converter(context, source, "BAR", batch_mode=True)

        succeeded = converter.convert()

        assert succeeded is False
        assert converter.get_last_error()
        assert not converter.target_file.exists()


@pytest.mark.integration
class TestErrorReporting:
    """Which error text the user gets."""

    def test_second_failure_reports_its_own_error(
        self, make_converter: MakeConverter, fake_toolbox: FakeToolbox
    ) -> None:
        """A message from an earlier run must not hide the current one."""
        fake_toolbox.failing_tool("convert", "first problem")
        converter = make_converter()
        assert converter.convert() is False
        fake_toolbox.failing_tool("convert", "second problem")

        assert converter.convert() is False

        assert "second problem" in converter.get_last_error()

    def test_interactive_dialog_names_every_missing_tool(
        self,
        make_converter: MakeConverter,
        override_settings: Callable[..., Dict[str, Any]],
        no_tools: None,
        progress_window: ProgressWindowController,
        missing_tool_dialog: MagicMock,
    ) -> None:
        """When several tools are missing the user hears about all of them."""
        override_settings(
            image_rules={
                "default": "tool_a '{input}' && tool_b '{output}'",
                "by_target": {},
            }
        )
        converter = make_converter(batch_mode=False)

        assert converter.convert() is False

        missing_tool_dialog.assert_called_once()
        details = missing_tool_dialog.call_args.kwargs["error_details"]
        missing_part = details.split("Command that would be executed")[0]
        assert "tool_a" in missing_part
        assert "tool_b" in missing_part

    def test_batch_mode_error_lists_every_missing_tool(
        self,
        make_converter: MakeConverter,
        override_settings: Callable[..., Dict[str, Any]],
        no_tools: None,
    ) -> None:
        """The recorded error names each missing tool."""
        override_settings(
            image_rules={
                "default": "tool_a '{input}' && tool_b '{output}'",
                "by_target": {},
            }
        )
        converter = make_converter()

        assert converter.convert() is False

        assert "tool_a" in converter.get_last_error()
        assert "tool_b" in converter.get_last_error()


class TestCancelWithATrackedProcess:
    """``cancel()`` when a process handle is known."""

    def test_process_is_killed_and_reaped(self, make_converter: MakeConverter) -> None:
        """The process is stopped and waited for."""
        converter = make_converter()
        process = MagicMock(name="process")
        converter._process = process

        converter.cancel()

        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=1.0)

    def test_errors_while_killing_are_suppressed(
        self, make_converter: MakeConverter
    ) -> None:
        """A process that is already gone does not break cancelling."""
        converter = make_converter()
        converter._process = MagicMock(name="process")
        converter._process.kill.side_effect = ProcessLookupError

        converter.cancel()
