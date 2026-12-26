"""Tests for the converter ``ErrorManager``."""

from pathlib import Path
from typing import List, Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.converters.helpers import error_manager as error_manager_module
from simplyconvertfile.converters.helpers.error_manager import ErrorManager
from simplyconvertfile.converters.helpers.errors import ErrorHandler
from simplyconvertfile.utils import text

SOURCE_FILE = Path("/data/in/video.mp4")


@pytest.fixture
def dialog_class(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the error dialog class used by the manager with a mock.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: The mock standing in for ``ErrorDialogWindow``.
    """
    dialog = MagicMock(name="ErrorDialogWindow")
    monkeypatch.setattr(error_manager_module, "ErrorDialogWindow", dialog)
    return dialog


def format_details(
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
    return ErrorManager()._format_error_details(
        error_message, source_file, "MP4", "MP3", command, last_command
    )


class TestInitialisation:
    """State of a freshly created manager."""

    def test_stores_the_batch_flag_and_builds_an_error_handler(self) -> None:
        """The batch mode is forwarded to the underlying handler."""
        manager = ErrorManager(batch_mode=True)

        assert manager.batch_mode is True
        assert isinstance(manager.error_handler, ErrorHandler)
        assert manager.error_handler.batch_mode is True

    def test_defaults_to_single_file_mode(self) -> None:
        """Without arguments the manager is not in batch mode."""
        manager = ErrorManager()

        assert manager.batch_mode is False
        assert manager.error_handler.batch_mode is False

    def test_has_no_error_or_command_yet(self) -> None:
        """Nothing is reported before an error is set."""
        manager = ErrorManager()

        assert manager.get_last_error() is None
        assert manager.get_last_command() is None


class TestErrorState:
    """``set_error``, ``get_last_error`` and ``get_last_command``."""

    def test_set_error_stores_message_and_command(self) -> None:
        """Both values reach the underlying handler."""
        manager = ErrorManager()

        manager.set_error("File corrupted", "ffmpeg -i in.mp4 out.mp3")

        assert manager.get_last_error() == "File corrupted"
        assert manager.get_last_command() == "ffmpeg -i in.mp4 out.mp3"
        assert manager.error_handler.last_error == "File corrupted"

    def test_set_error_without_command_keeps_the_previous_command(self) -> None:
        """A missing command does not erase the last one."""
        manager = ErrorManager()
        manager.set_error("first", "convert a b")

        manager.set_error("second")

        assert manager.get_last_error() == "second"
        assert manager.get_last_command() == "convert a b"

    @pytest.mark.parametrize(
        "message",
        ["", " ", "   ", "\n", "\t \n"],
        ids=["empty", "space", "spaces", "newline", "mixed-whitespace"],
    )
    def test_blank_error_message_is_reported_as_none(self, message: str) -> None:
        """Whitespace-only errors carry no information."""
        manager = ErrorManager()

        manager.set_error(message)

        assert manager.get_last_error() is None

    def test_error_message_is_returned_unmodified(self) -> None:
        """Surrounding whitespace is preserved for real messages."""
        manager = ErrorManager()

        manager.set_error("  padded message \n")

        assert manager.get_last_error() == "  padded message \n"


class TestShowErrorDialogSingleFile:
    """Dialog display outside batch mode."""

    def test_opens_the_error_dialog_with_formatted_details(
        self, dialog_class: MagicMock
    ) -> None:
        """The dialog gets the generic title and the detailed text."""
        manager = ErrorManager()

        manager.show_error_dialog(
            "Command failed",
            SOURCE_FILE,
            "MP4",
            "MP3",
            command=["ffmpeg", "-i", "video.mp4", "video.mp3"],
        )

        dialog_class.assert_called_once_with(
            message=text.Conversion.ERROR_MESSAGE,
            error_details=(
                "File: video.mp4\n"
                "Conversion: MP4 → MP3\n"
                "Error: Command failed\n\n"
                "Command:\n"
                "ffmpeg -i video.mp4 video.mp3"
            ),
        )
        dialog_class.return_value.run.assert_called_once_with()

    def test_does_not_record_the_error_in_the_handler(
        self, dialog_class: MagicMock
    ) -> None:
        """Single-file errors are displayed, not stored."""
        manager = ErrorManager()

        manager.show_error_dialog("Command failed", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() is None
        assert manager.get_last_command() is None

    def test_last_command_string_is_used_when_given(
        self, dialog_class: MagicMock
    ) -> None:
        """The alternative command string reaches the details."""
        manager = ErrorManager()

        manager.show_error_dialog(
            "boom", SOURCE_FILE, "MP4", "MP3", last_command="tar -cf a.tar ."
        )

        details = dialog_class.call_args.kwargs["error_details"]
        assert details.endswith("Command:\ntar -cf a.tar .")

    def test_shows_a_dialog_for_every_call(self, dialog_class: MagicMock) -> None:
        """The manager itself never suppresses repeated dialogs."""
        manager = ErrorManager()

        manager.show_error_dialog("one", SOURCE_FILE, "MP4", "MP3")
        manager.show_error_dialog("two", SOURCE_FILE, "MP4", "MP3")

        assert dialog_class.call_count == 2


class TestShowErrorDialogBatch:
    """Error collection in batch mode."""

    def test_stores_the_error_instead_of_showing_a_dialog(
        self, dialog_class: MagicMock
    ) -> None:
        """Batch errors accumulate silently."""
        manager = ErrorManager(batch_mode=True)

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

    def test_last_command_takes_precedence_over_the_command_list(self) -> None:
        """The explicit command string wins over the list."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog(
            "boom",
            SOURCE_FILE,
            "MP4",
            "MP3",
            command=["ffmpeg", "-i", "a"],
            last_command="custom command",
        )

        assert manager.get_last_command() == "custom command"

    def test_empty_message_falls_back_to_a_generic_error(self) -> None:
        """An empty message is replaced so that the failure is still reported."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog("", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() == "Conversion failed"

    def test_none_message_falls_back_to_a_generic_error(self) -> None:
        """``None`` is treated like an empty message."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog(None, SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_error() == "Conversion failed"

    def test_without_any_command_the_last_command_stays_unset(self) -> None:
        """No command information means nothing is stored."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog("boom", SOURCE_FILE, "MP4", "MP3")

        assert manager.get_last_command() is None

    def test_empty_command_list_is_not_stored(self) -> None:
        """An empty argument list carries no command."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog("boom", SOURCE_FILE, "MP4", "MP3", command=[])

        assert manager.get_last_command() is None

    def test_non_string_arguments_are_joined_as_text(self) -> None:
        """Path and number arguments are stringified."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog(
            "boom", SOURCE_FILE, "MP4", "MP3", command=["cp", Path("/a b"), 5]
        )

        assert manager.get_last_command() == "cp /a b 5"

    def test_second_error_replaces_the_first(self) -> None:
        """Only the latest failure is kept."""
        manager = ErrorManager(batch_mode=True)

        manager.show_error_dialog("first", SOURCE_FILE, "MP4", "MP3", command=["a"])
        manager.show_error_dialog("second", SOURCE_FILE, "MP4", "MP3", command=["b"])

        assert manager.get_last_error() == "second"
        assert manager.get_last_command() == "b"


class TestFormatErrorDetails:
    """Content of the text shown in the error dialog."""

    def test_header_lists_file_conversion_and_error(self) -> None:
        """Without a command only the three header lines appear."""
        assert format_details() == (
            "File: video.mp4\nConversion: MP4 → MP3\nError: Command not found"
        )

    def test_only_the_file_name_is_shown_not_its_folder(self) -> None:
        """Paths are reduced to the file name."""
        details = format_details(source_file=Path("/very/long/folder/my file.mp4"))

        assert details.splitlines()[0] == "File: my file.mp4"

    def test_unicode_and_special_characters_in_the_file_name_survive(self) -> None:
        """The name is shown verbatim."""
        details = format_details(source_file=Path("/data/résumé 100% (v2).mp4"))

        assert details.splitlines()[0] == "File: résumé 100% (v2).mp4"

    @pytest.mark.parametrize("message", ["", None], ids=["empty", "none"])
    def test_missing_message_uses_the_check_tools_text(
        self, message: Optional[str]
    ) -> None:
        """An empty error is replaced by the generic hint."""
        details = format_details(error_message=message)

        assert details.endswith(f"Error: {text.Conversion.FAILED_CHECK_TOOLS_MESSAGE}")

    def test_command_list_is_joined_with_spaces(self) -> None:
        """A plain argument vector becomes one line."""
        details = format_details(command=["ffmpeg", "-i", "video.mp4", "video.mp3"])

        assert details.endswith("\n\nCommand:\nffmpeg -i video.mp4 video.mp3")

    def test_last_command_takes_precedence_over_the_list(self) -> None:
        """The explicit string wins when both are given."""
        details = format_details(command=["ffmpeg", "-i", "a"], last_command="mine")

        assert details.endswith("\n\nCommand:\nmine")
        assert "ffmpeg" not in details

    @pytest.mark.parametrize("empty_last_command", [None, ""], ids=["none", "empty"])
    def test_empty_last_command_falls_back_to_the_list(
        self, empty_last_command: Optional[str]
    ) -> None:
        """A falsy string does not hide the command list."""
        details = format_details(
            command=["ffmpeg", "-i", "a"], last_command=empty_last_command
        )

        assert details.endswith("Command:\nffmpeg -i a")

    @pytest.mark.parametrize("command", [None, []], ids=["none", "empty-list"])
    def test_no_command_means_no_command_section(
        self, command: Optional[List[str]]
    ) -> None:
        """The section is only added when something was executed."""
        assert "Command:" not in format_details(command=command)

    def test_shell_pair_uses_the_shell_string_when_it_starts_with_the_tool(
        self,
    ) -> None:
        """A ``[tool, shell string]`` pair is shown as the shell string."""
        shell_string = "tar -cf - . | lzma -c > '/data/out/a.tar.lzma'"

        details = format_details(command=["tar", shell_string])

        assert details.endswith(f"\n\nCommand:\n{shell_string}")

    def test_two_element_list_with_unrelated_second_item_is_joined(self) -> None:
        """A normal two-argument command keeps both words."""
        details = format_details(command=["cd", "/tmp/work"])

        assert details.endswith("Command:\ncd /tmp/work")

    def test_two_element_list_with_a_non_string_second_item_is_joined(self) -> None:
        """Only string seconds can be shell strings."""
        details = format_details(command=["sleep", 5])

        assert details.endswith("Command:\nsleep 5")

    def test_single_element_command(self) -> None:
        """A bare tool name is displayed as is."""
        assert format_details(command=["ffmpeg"]).endswith("Command:\nffmpeg")

    def test_longer_lists_are_joined_even_if_they_look_like_shell_pairs(self) -> None:
        """Only exactly two elements are treated as a shell pair."""
        details = format_details(command=["tar", "tar -cf a", "extra"])

        assert details.endswith("Command:\ntar tar -cf a extra")

    def test_path_arguments_are_converted_to_text(self) -> None:
        """Mixed argument types do not break the join."""
        details = format_details(command=["cp", Path("/a b"), Path("/c d")])

        assert details.endswith("Command:\ncp /a b /c d")
