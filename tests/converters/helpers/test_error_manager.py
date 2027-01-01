"""Tests for the converter ``ErrorManager``."""

from pathlib import Path
from typing import List, Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile import ui
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.error_manager import (
    SUMMARY_MAX_CHARS,
    ErrorManager,
    summarize_output,
)
from simplyconvertfile.converters.helpers.errors import ErrorHandler

SOURCE_FILE = Path("/data/in/video.mp4")


@pytest.fixture
def dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the error dialog class used by the manager with a mock.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: The mock standing in for ``ConversionErrorDialogWindow``.
    """
    dialog = MagicMock(name="ConversionErrorDialogWindow")
    monkeypatch.setattr(ui, "ConversionErrorDialogWindow", dialog)
    return dialog


def format_details(
    context: AppContext,
    error_message: Optional[str] = "Command not found",
    command: Optional[list] = None,
    last_command: Optional[str] = None,
    source_file: Path = SOURCE_FILE,
) -> str:
    """Call ``_format_error_details`` with fixed formats.

    Args:
        error_message: Primary error message.
        command: Command list that was executed.
        last_command: Alternative command string.
        source_file: Source file shown in the details.

    Returns:
        str: The formatted details.
    """
    return ErrorManager(context)._format_error_details(
        error_message, source_file, "MP4", "MP3", command, last_command
    )


class TestInitialisation:
    """State of a freshly created manager."""

    def test_stores_the_batch_flag_and_builds_an_error_handler(
        self, context: AppContext
    ) -> None:
        """The batch mode is forwarded to the underlying handler."""
        manager = ErrorManager(context, batch_mode=True)

        assert manager.batch_mode is True
        assert isinstance(manager.error_handler, ErrorHandler)
        assert manager.error_handler.batch_mode is True

    def test_defaults_to_single_file_mode(self, context: AppContext) -> None:
        """Without arguments the manager is not in batch mode."""
        manager = ErrorManager(context)

        assert manager.batch_mode is False
        assert manager.error_handler.batch_mode is False

    def test_has_no_error_or_command_yet(self, context: AppContext) -> None:
        """Nothing is reported before an error is set."""
        manager = ErrorManager(context)

        assert manager.get_last_error() is None
        assert manager.get_last_command() is None


class TestErrorState:
    """``set_error``, ``get_last_error`` and ``get_last_command``."""

    def test_set_error_stores_message_and_command(self, context: AppContext) -> None:
        """Both values reach the underlying handler."""
        manager = ErrorManager(context)

        manager.set_error("File corrupted", "ffmpeg -i in.mp4 out.mp3")

        assert manager.get_last_error() == "File corrupted"
        assert manager.get_last_command() == "ffmpeg -i in.mp4 out.mp3"
        assert manager.error_handler.last_error == "File corrupted"

    def test_set_error_without_command_keeps_the_previous_command(
        self, context: AppContext
    ) -> None:
        """A missing command does not erase the last one."""
        manager = ErrorManager(context)
        manager.set_error("first", "convert a b")

        manager.set_error("second")

        assert manager.get_last_error() == "second"
        assert manager.get_last_command() == "convert a b"

    @pytest.mark.parametrize(
        "message",
        ["", " ", "   ", "\n", "\t \n"],
        ids=["empty", "space", "spaces", "newline", "mixed-whitespace"],
    )
    def test_blank_error_message_is_reported_as_none(
        self, message: str, context: AppContext
    ) -> None:
        """Whitespace-only errors carry no information."""
        manager = ErrorManager(context)

        manager.set_error(message)

        assert manager.get_last_error() is None

    def test_error_message_is_returned_unmodified(self, context: AppContext) -> None:
        """Surrounding whitespace is preserved for real messages."""
        manager = ErrorManager(context)

        manager.set_error("  padded message \n")

        assert manager.get_last_error() == "  padded message \n"


class TestShowErrorDialogSingleFile:
    """Dialog display outside batch mode."""

    def test_opens_the_error_dialog_with_formatted_details(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The dialog gets the file, the format, the error and the detailed text."""
        manager = ErrorManager(context)

        manager.show_error_dialog(
            "Command failed",
            SOURCE_FILE,
            "MP4",
            "MP3",
            command=["ffmpeg", "-i", "video.mp4", "video.mp3"],
        )

        dialog_class.assert_called_once_with(
            context,
            file_name="video.mp4",
            target_format="MP3",
            summary="Command failed",
            details="Conversion command:\nffmpeg -i video.mp4 video.mp3",
            copy_content=(
                "File: video.mp4\n"
                "Conversion: MP4 → MP3\n"
                "Error: Command failed\n\n"
                "Conversion command:\n"
                "ffmpeg -i video.mp4 video.mp3"
            ),
        )
        window = dialog_class.return_value
        window.run.assert_called_once_with()
        window.destroy.assert_called_once_with()

    def test_summary_comes_from_the_tool_when_its_output_is_known(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The step and the command around the output are left to the details."""
        message = "Step 2/2 failed.\n\nError: boom\n\nCommand: convert a b"

        ErrorManager(context).show_error_dialog(
            message, SOURCE_FILE, "MP4", "MP3", tool_output="boom"
        )

        options = dialog_class.call_args.kwargs
        assert options["summary"] == "boom"
        assert options["details"] == message
        assert message in options["copy_content"]

    def test_details_repeat_the_error_only_if_the_summary_is_cut(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """A short error is already visible; a long one is there in full."""
        long_output = "\n".join(f"line {number}" for number in range(1, 9))
        manager = ErrorManager(context)

        for output in ("first\n\nsecond\n", long_output):
            manager.show_error_dialog(
                output, SOURCE_FILE, "MP4", "MP3", last_command="A"
            )

        short_details, long_details = (
            call.kwargs["details"] for call in dialog_class.call_args_list
        )
        assert short_details == "Conversion command:\nA"
        assert long_details == f"{long_output}\n\nConversion command:\nA"

    def test_nothing_more_to_say_leaves_the_details_empty(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """Without a command a short error is the whole story."""
        ErrorManager(context).show_error_dialog("boom", SOURCE_FILE, "MP4", "MP3")

        assert dialog_class.call_args.kwargs["details"] == ""

    def test_does_not_record_the_error_in_the_handler(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """Single-file errors are displayed, not stored."""
        manager = ErrorManager(context)

        manager.show_error_dialog("Command failed", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() is None
        assert manager.get_last_command() is None

    def test_last_command_string_is_used_when_given(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The alternative command string reaches the details."""
        manager = ErrorManager(context)

        manager.show_error_dialog(
            "boom", SOURCE_FILE, "MP4", "MP3", last_command="tar -cf a.tar ."
        )

        options = dialog_class.call_args.kwargs
        assert options["details"] == "Conversion command:\ntar -cf a.tar ."
        assert options["copy_content"].endswith("Conversion command:\ntar -cf a.tar .")

    def test_shows_a_dialog_for_every_call(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The manager itself never suppresses repeated dialogs."""
        manager = ErrorManager(context)

        manager.show_error_dialog("one", SOURCE_FILE, "MP4", "MP3")
        manager.show_error_dialog("two", SOURCE_FILE, "MP4", "MP3")

        assert dialog_class.call_count == 2


class TestShowErrorDialogBatch:
    """Error collection in batch mode."""

    def test_stores_the_error_instead_of_showing_a_dialog(
        self, dialog_class: MagicMock, context: AppContext
    ) -> None:
        """Batch errors accumulate silently."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog(
            "Command failed",
            SOURCE_FILE,
            "MP4",
            "MP3",
            command=["ffmpeg", "-i", "video.mp4", "video.mp3"],
        )

        dialog_class.assert_not_called()
        assert manager.get_last_error() == "Command failed"
        assert manager.get_last_command() == "ffmpeg -i video.mp4 video.mp3"

    def test_last_command_takes_precedence_over_the_command_list(
        self, context: AppContext
    ) -> None:
        """The explicit command string wins over the list."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog(
            "boom",
            SOURCE_FILE,
            "MP4",
            "MP3",
            command=["ffmpeg", "-i", "a"],
            last_command="custom command",
        )

        assert manager.get_last_command() == "custom command"

    def test_empty_message_falls_back_to_a_generic_error(
        self, context: AppContext
    ) -> None:
        """An empty message is replaced so that the failure is still reported."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog("", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() == "Conversion failed"

    def test_none_message_falls_back_to_a_generic_error(
        self, context: AppContext
    ) -> None:
        """``None`` is treated like an empty message."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog(None, SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() == "Conversion failed"

    def test_without_any_command_the_last_command_stays_unset(
        self, context: AppContext
    ) -> None:
        """No command information means nothing is stored."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog("boom", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_command() is None

    def test_empty_command_list_is_not_stored(self, context: AppContext) -> None:
        """An empty argument list carries no command."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog("boom", SOURCE_FILE, "MP4", "MP3", command=[])

        assert manager.get_last_command() is None

    def test_non_string_arguments_are_joined_as_text(self, context: AppContext) -> None:
        """Path and number arguments are stringified."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog(
            "boom", SOURCE_FILE, "MP4", "MP3", command=["cp", Path("/a b"), 5]
        )

        assert manager.get_last_command() == "cp /a b 5"

    def test_second_error_replaces_the_first(self, context: AppContext) -> None:
        """Only the latest failure is kept."""
        manager = ErrorManager(context, batch_mode=True)

        manager.show_error_dialog("first", SOURCE_FILE, "MP4", "MP3", command=["a"])
        manager.show_error_dialog("second", SOURCE_FILE, "MP4", "MP3", command=["b"])

        assert manager.get_last_error() == "second"
        assert manager.get_last_command() == "b"


class TestSummarizeOutput:
    """The few lines shown before the technical details."""

    def test_short_output_is_kept_without_blank_lines(self) -> None:
        """Nothing is left out of a short message."""
        assert summarize_output("\nfirst\n\nsecond  \n") == "first\nsecond"

    def test_long_output_keeps_the_last_lines(self) -> None:
        """Tools print their banner first and the error last."""
        output = "\n".join(f"line {number}" for number in range(1, 9))

        assert summarize_output(output) == (
            "…\nline 3\nline 4\nline 5\nline 6\nline 7\nline 8"
        )

    def test_very_long_line_is_cut(self) -> None:
        """One endless line cannot fill the screen."""
        summary = summarize_output("x" * SUMMARY_MAX_CHARS + "the end")

        assert summary.startswith("…x")
        assert summary.endswith("the end")
        assert len(summary) == SUMMARY_MAX_CHARS + 1

    def test_progress_written_over_itself_counts_as_lines(self) -> None:
        """Carriage returns separate the updates of a progress line."""
        output = "\r".join(["10%", "20%", "30%", "40%", "50%", "60%", "boom"])

        assert summarize_output(output).splitlines()[-2:] == ["60%", "boom"]

    @pytest.mark.parametrize("output", ["", " \n\t\n"], ids=["empty", "blank"])
    def test_blank_output_has_no_summary(self, output: str) -> None:
        """The window then leaves the box out."""
        assert summarize_output(output) == ""


class TestFormatErrorDetails:
    """Content of the text shown in the error dialog."""

    def test_header_lists_file_conversion_and_error(self, context: AppContext) -> None:
        """Without a command only the three header lines appear."""
        assert format_details(context) == (
            "File: video.mp4\nConversion: MP4 → MP3\nError: Command not found"
        )

    def test_only_the_file_name_is_shown_not_its_folder(
        self, context: AppContext
    ) -> None:
        """Paths are reduced to the file name."""
        details = format_details(
            context, source_file=Path("/very/long/folder/my file.mp4")
        )

        assert details.splitlines()[0] == "File: my file.mp4"

    def test_unicode_and_special_characters_in_the_file_name_survive(
        self, context: AppContext
    ) -> None:
        """The name is shown verbatim."""
        details = format_details(
            context, source_file=Path("/data/résumé 100% (v2).mp4")
        )

        assert details.splitlines()[0] == "File: résumé 100% (v2).mp4"

    @pytest.mark.parametrize("message", ["", None], ids=["empty", "none"])
    def test_missing_message_uses_the_check_tools_text(
        self, message: Optional[str], context: AppContext
    ) -> None:
        """An empty error is replaced by the generic hint."""
        details = format_details(context, error_message=message)

        assert details.endswith(
            f"Error: {context.text.Conversion.FAILED_CHECK_TOOLS_MESSAGE}"
        )

    def test_command_list_is_joined_with_spaces(self, context: AppContext) -> None:
        """A plain argument vector becomes one line."""
        details = format_details(
            context, command=["ffmpeg", "-i", "video.mp4", "video.mp3"]
        )

        assert details.endswith(
            "\n\nConversion command:\nffmpeg -i video.mp4 video.mp3"
        )

    def test_last_command_takes_precedence_over_the_list(
        self, context: AppContext
    ) -> None:
        """The explicit string wins when both are given."""
        details = format_details(
            context, command=["ffmpeg", "-i", "a"], last_command="mine"
        )

        assert details.endswith("\n\nConversion command:\nmine")
        assert "ffmpeg" not in details

    @pytest.mark.parametrize("empty_last_command", [None, ""], ids=["none", "empty"])
    def test_empty_last_command_falls_back_to_the_list(
        self, empty_last_command: Optional[str], context: AppContext
    ) -> None:
        """A falsy string does not hide the command list."""
        details = format_details(
            context, command=["ffmpeg", "-i", "a"], last_command=empty_last_command
        )

        assert details.endswith("Conversion command:\nffmpeg -i a")

    @pytest.mark.parametrize("command", [None, []], ids=["none", "empty-list"])
    def test_no_command_means_no_command_section(
        self, command: Optional[List[str]], context: AppContext
    ) -> None:
        """The section is only added when something was executed."""
        assert "Conversion command:" not in format_details(context, command=command)

    def test_shell_pair_uses_the_shell_string_when_it_starts_with_the_tool(
        self,
        context: AppContext,
    ) -> None:
        """A ``[tool, shell string]`` pair is shown as the shell string."""
        shell_string = "tar -cf - . | lzma -c > '/data/out/a.tar.lzma'"

        details = format_details(context, command=["tar", shell_string])

        assert details.endswith(f"\n\nConversion command:\n{shell_string}")

    def test_two_element_list_with_unrelated_second_item_is_joined(
        self, context: AppContext
    ) -> None:
        """A normal two-argument command keeps both words."""
        details = format_details(context, command=["cd", "/tmp/work"])

        assert details.endswith("Conversion command:\ncd /tmp/work")

    def test_two_element_list_with_a_non_string_second_item_is_joined(
        self, context: AppContext
    ) -> None:
        """Only string seconds can be shell strings."""
        details = format_details(context, command=["sleep", 5])

        assert details.endswith("Conversion command:\nsleep 5")

    def test_single_element_command(self, context: AppContext) -> None:
        """A bare tool name is displayed as is."""
        assert format_details(context, command=["ffmpeg"]).endswith(
            "Conversion command:\nffmpeg"
        )

    def test_longer_lists_are_joined_even_if_they_look_like_shell_pairs(
        self, context: AppContext
    ) -> None:
        """Only exactly two elements are treated as a shell pair."""
        details = format_details(context, command=["tar", "tar -cf a", "extra"])

        assert details.endswith("Conversion command:\ntar tar -cf a extra")

    def test_path_arguments_are_converted_to_text(self, context: AppContext) -> None:
        """Mixed argument types do not break the join."""
        details = format_details(context, command=["cp", Path("/a b"), Path("/c d")])

        assert details.endswith("Conversion command:\ncp /a b /c d")
