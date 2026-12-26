"""Tests for the converter ``ErrorHandler``."""

from typing import Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.converters.helpers.errors import ErrorHandler


def test_new_handler_starts_without_error_state() -> None:
    """A fresh handler has no error, command or shown dialog."""
    handler = ErrorHandler()

    assert handler.batch_mode is False
    assert handler.last_error is None
    assert handler.last_command is None
    assert handler._dialog_shown is False


def test_batch_mode_is_stored() -> None:
    """The constructor keeps the batch flag."""
    assert ErrorHandler(batch_mode=True).batch_mode is True


def test_set_error_records_message_and_command() -> None:
    """Both pieces of information are stored."""
    handler = ErrorHandler()

    handler.set_error("Conversion failed", "ffmpeg -i in.mp4 out.mp3")

    assert handler.last_error == "Conversion failed"
    assert handler.last_command == "ffmpeg -i in.mp4 out.mp3"


@pytest.mark.parametrize("empty_command", [None, ""], ids=["none", "empty-string"])
def test_set_error_keeps_the_previous_command_when_none_is_given(
    empty_command: Optional[str],
) -> None:
    """A falsy command never overwrites the last known one."""
    handler = ErrorHandler()
    handler.set_error("first", "convert a b")

    handler.set_error("second", empty_command)

    assert handler.last_error == "second"
    assert handler.last_command == "convert a b"


def test_set_error_without_command_leaves_command_unset() -> None:
    """Without any earlier command the attribute stays None."""
    handler = ErrorHandler()

    handler.set_error("boom")

    assert handler.last_command is None


def test_set_error_replaces_command_with_a_new_truthy_one() -> None:
    """A new command replaces the old one."""
    handler = ErrorHandler()
    handler.set_error("first", "convert a b")

    handler.set_error("second", "convert c d")

    assert handler.last_command == "convert c d"


def test_set_error_does_not_show_a_dialog_or_mark_it_shown() -> None:
    """Only ``show_error_if_needed`` interacts with dialogs."""
    handler = ErrorHandler()

    handler.set_error("boom", "cmd")

    assert handler._dialog_shown is False


def test_show_error_if_needed_calls_the_dialog_callback() -> None:
    """A single-file handler shows the error and remembers it."""
    handler = ErrorHandler()
    show_dialog = MagicMock()

    handler.show_error_if_needed("Command failed", show_dialog)

    show_dialog.assert_called_once_with("Command failed")
    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is True


def test_show_error_if_needed_shows_only_one_dialog() -> None:
    """Later errors update the state without opening another dialog."""
    handler = ErrorHandler()
    show_dialog = MagicMock()

    handler.show_error_if_needed("first", show_dialog)
    handler.show_error_if_needed("second", show_dialog)

    show_dialog.assert_called_once_with("first")
    assert handler.last_error == "second"


def test_show_error_if_needed_is_silent_in_batch_mode() -> None:
    """Batch conversions collect errors instead of showing dialogs."""
    handler = ErrorHandler(batch_mode=True)
    show_dialog = MagicMock()

    handler.show_error_if_needed("Command failed", show_dialog)

    show_dialog.assert_not_called()
    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is False


def test_show_error_if_needed_without_callback_only_records_the_error() -> None:
    """No callback means no dialog and the flag stays unset."""
    handler = ErrorHandler()

    handler.show_error_if_needed("Command failed")

    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is False


def test_dialog_can_still_be_shown_after_a_callback_less_call() -> None:
    """A skipped call does not use up the single dialog."""
    handler = ErrorHandler()
    show_dialog = MagicMock()

    handler.show_error_if_needed("first")
    handler.show_error_if_needed("second", show_dialog)

    show_dialog.assert_called_once_with("second")


def test_handle_missing_tool_records_the_tool_error() -> None:
    """The message names the tool and the tool becomes the last command."""
    handler = ErrorHandler()

    handler.handle_missing_tool("ffmpeg")

    assert handler.last_error == "Required tool 'ffmpeg' is not installed."
    assert handler.last_command == "ffmpeg"


def test_handle_missing_tool_shows_the_dialog_once() -> None:
    """The dialog receives the formatted message and is not repeated."""
    handler = ErrorHandler()
    show_dialog = MagicMock()

    handler.handle_missing_tool("ffmpeg", show_dialog)
    handler.handle_missing_tool("convert", show_dialog)

    show_dialog.assert_called_once_with("Required tool 'ffmpeg' is not installed.")
    assert handler.last_error == "Required tool 'convert' is not installed."
    assert handler.last_command == "convert"


def test_handle_missing_tool_is_silent_in_batch_mode() -> None:
    """Batch mode keeps the error but suppresses the dialog."""
    handler = ErrorHandler(batch_mode=True)
    show_dialog = MagicMock()

    handler.handle_missing_tool("rar", show_dialog)

    show_dialog.assert_not_called()
    assert handler.last_error == "Required tool 'rar' is not installed."


def test_handle_file_not_found_extracts_the_quoted_tool_name() -> None:
    """The tool name is read from the quoted part of the OS error."""
    handler = ErrorHandler()
    error = FileNotFoundError(2, "No such file or directory", "pdftotext")

    tool_name = handler.handle_file_not_found(error)

    assert tool_name == "pdftotext"
    assert handler.last_error == "Required tool 'pdftotext' is not installed."
    assert handler.last_command == "pdftotext"


def test_handle_file_not_found_shows_the_dialog() -> None:
    """The dialog callback receives the missing tool message."""
    handler = ErrorHandler()
    show_dialog = MagicMock()
    error = FileNotFoundError(2, "No such file or directory", "pandoc")

    handler.handle_file_not_found(error, show_dialog)

    show_dialog.assert_called_once_with("Required tool 'pandoc' is not installed.")


def test_handle_file_not_found_without_quotes_reports_unknown() -> None:
    """When no quoted name is present the tool is called ``unknown``."""
    handler = ErrorHandler()
    show_dialog = MagicMock()

    tool_name = handler.handle_file_not_found(
        FileNotFoundError("no such tool"), show_dialog
    )

    assert tool_name == "unknown"
    show_dialog.assert_called_once_with("Required tool 'unknown' is not installed.")


def test_handle_file_not_found_uses_the_first_quoted_segment() -> None:
    """With several quoted parts the first one is the tool."""
    handler = ErrorHandler()

    tool_name = handler.handle_file_not_found(
        FileNotFoundError("cannot run 'first' or 'second'")
    )

    assert tool_name == "first"
