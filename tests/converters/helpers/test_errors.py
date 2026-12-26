"""Tests for the converter ``ErrorHandler``."""

from typing import Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.errors import ErrorHandler


def test_new_handler_starts_without_error_state(context: AppContext) -> None:
    """A fresh handler has no error, command or shown dialog."""
    handler = ErrorHandler(context.text)

    assert handler.batch_mode is False
    assert handler.last_error is None
    assert handler.last_command is None
    assert handler._dialog_shown is False


def test_batch_mode_is_stored(context: AppContext) -> None:
    """The constructor keeps the batch flag."""
    assert ErrorHandler(context.text, batch_mode=True).batch_mode is True


def test_set_error_records_message_and_command(context: AppContext) -> None:
    """Both pieces of information are stored."""
    handler = ErrorHandler(context.text)

    handler.set_error("Conversion failed", "ffmpeg -i in.mp4 out.mp3")

    assert handler.last_error == "Conversion failed"
    assert handler.last_command == "ffmpeg -i in.mp4 out.mp3"


@pytest.mark.parametrize("empty_command", [None, ""], ids=["none", "empty-string"])
def test_set_error_keeps_the_previous_command_when_none_is_given(
    empty_command: Optional[str],
    context: AppContext,
) -> None:
    """A falsy command never overwrites the last known one."""
    handler = ErrorHandler(context.text)
    handler.set_error("first", "convert a b")

    handler.set_error("second", empty_command)

    assert handler.last_error == "second"
    assert handler.last_command == "convert a b"


def test_set_error_without_command_leaves_command_unset(context: AppContext) -> None:
    """Without any earlier command the attribute stays None."""
    handler = ErrorHandler(context.text)

    handler.set_error("boom")

    assert handler.last_command is None


def test_set_error_replaces_command_with_a_new_truthy_one(context: AppContext) -> None:
    """A new command replaces the old one."""
    handler = ErrorHandler(context.text)
    handler.set_error("first", "convert a b")

    handler.set_error("second", "convert c d")

    assert handler.last_command == "convert c d"


def test_set_error_does_not_show_a_dialog_or_mark_it_shown(context: AppContext) -> None:
    """Only ``show_error_if_needed`` interacts with dialogs."""
    handler = ErrorHandler(context.text)

    handler.set_error("boom", "cmd")

    assert handler._dialog_shown is False


def test_show_error_if_needed_calls_the_dialog_callback(context: AppContext) -> None:
    """A single-file handler shows the error and remembers it."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()

    handler.show_error_if_needed("Command failed", show_dialog)

    show_dialog.assert_called_once_with("Command failed")
    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is True


def test_show_error_if_needed_shows_only_one_dialog(context: AppContext) -> None:
    """Later errors update the state without opening another dialog."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()

    handler.show_error_if_needed("first", show_dialog)
    handler.show_error_if_needed("second", show_dialog)

    show_dialog.assert_called_once_with("first")
    assert handler.last_error == "second"


def test_show_error_if_needed_is_silent_in_batch_mode(context: AppContext) -> None:
    """Batch conversions collect errors instead of showing dialogs."""
    handler = ErrorHandler(context.text, batch_mode=True)
    show_dialog = MagicMock()

    handler.show_error_if_needed("Command failed", show_dialog)

    show_dialog.assert_not_called()
    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is False


def test_show_error_if_needed_without_callback_only_records_the_error(
    context: AppContext,
) -> None:
    """No callback means no dialog and the flag stays unset."""
    handler = ErrorHandler(context.text)

    handler.show_error_if_needed("Command failed")

    assert handler.last_error == "Command failed"
    assert handler._dialog_shown is False


def test_dialog_can_still_be_shown_after_a_callback_less_call(
    context: AppContext,
) -> None:
    """A skipped call does not use up the single dialog."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()

    handler.show_error_if_needed("first")
    handler.show_error_if_needed("second", show_dialog)

    show_dialog.assert_called_once_with("second")


def test_handle_missing_tool_records_the_tool_error(context: AppContext) -> None:
    """The message names the tool and the tool becomes the last command."""
    handler = ErrorHandler(context.text)

    handler.handle_missing_tool("ffmpeg")

    assert handler.last_error == "Required tool 'ffmpeg' is not installed."
    assert handler.last_command == "ffmpeg"


def test_handle_missing_tool_shows_the_dialog_once(context: AppContext) -> None:
    """The dialog receives the formatted message and is not repeated."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()

    handler.handle_missing_tool("ffmpeg", show_dialog)
    handler.handle_missing_tool("convert", show_dialog)

    show_dialog.assert_called_once_with("Required tool 'ffmpeg' is not installed.")
    assert handler.last_error == "Required tool 'convert' is not installed."
    assert handler.last_command == "convert"


def test_handle_missing_tool_is_silent_in_batch_mode(context: AppContext) -> None:
    """Batch mode keeps the error but suppresses the dialog."""
    handler = ErrorHandler(context.text, batch_mode=True)
    show_dialog = MagicMock()

    handler.handle_missing_tool("rar", show_dialog)

    show_dialog.assert_not_called()
    assert handler.last_error == "Required tool 'rar' is not installed."


def test_handle_file_not_found_extracts_the_quoted_tool_name(
    context: AppContext,
) -> None:
    """The tool name is read from the quoted part of the OS error."""
    handler = ErrorHandler(context.text)
    error = FileNotFoundError(2, "No such file or directory", "pdftotext")

    tool_name = handler.handle_file_not_found(error)

    assert tool_name == "pdftotext"
    assert handler.last_error == "Required tool 'pdftotext' is not installed."
    assert handler.last_command == "pdftotext"


def test_handle_file_not_found_shows_the_dialog(context: AppContext) -> None:
    """The dialog callback receives the missing tool message."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()
    error = FileNotFoundError(2, "No such file or directory", "pandoc")

    handler.handle_file_not_found(error, show_dialog)

    show_dialog.assert_called_once_with("Required tool 'pandoc' is not installed.")


def test_handle_file_not_found_without_quotes_reports_unknown(
    context: AppContext,
) -> None:
    """When no quoted name is present the tool is called ``unknown``."""
    handler = ErrorHandler(context.text)
    show_dialog = MagicMock()

    tool_name = handler.handle_file_not_found(
        FileNotFoundError("no such tool"), show_dialog
    )

    assert tool_name == "unknown"
    show_dialog.assert_called_once_with("Required tool 'unknown' is not installed.")


def test_handle_file_not_found_uses_the_first_quoted_segment(
    context: AppContext,
) -> None:
    """With several quoted parts the first one is the tool."""
    handler = ErrorHandler(context.text)

    tool_name = handler.handle_file_not_found(
        FileNotFoundError("cannot run 'first' or 'second'")
    )

    assert tool_name == "first"
