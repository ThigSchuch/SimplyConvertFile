#!/usr/bin/python3
"""
Error management utilities for converters.

This module provides centralized error handling and dialog management
for converter operations.
"""

from pathlib import Path
from typing import List, Optional

from simplyconvertfile import ui
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.errors import ErrorHandler

SUMMARY_MAX_LINES = 6
SUMMARY_MAX_CHARS = 600


def _filled_lines(output: str) -> List[str]:
    """Split an output into the lines that are not blank."""
    return [line.rstrip() for line in output.splitlines() if line.strip()]


def summarize_output(output: str) -> str:
    """Keep the end of a tool's output, where tools usually put the error.

    Args:
        output: Whole output of the tool.

    Returns:
        str: The last lines that are not blank, after a ``…`` if any is left out.
    """
    lines = _filled_lines(output)
    summary = "\n".join(lines[-SUMMARY_MAX_LINES:])

    if len(summary) > SUMMARY_MAX_CHARS:
        return "…" + summary[-SUMMARY_MAX_CHARS:]
    if len(lines) > SUMMARY_MAX_LINES:
        return "…\n" + summary
    return summary


class ErrorManager:
    """Manages error handling and dialog display for converters.

    Provides consistent error formatting and dialog creation across
    different converter implementations. Handles both single-file and
    batch conversion error scenarios with appropriate user feedback.

    Attributes:
        batch_mode: Whether operating in batch mode for multiple files.
        error_handler: Underlying ErrorHandler instance for error storage.

    Examples:
        >>> manager = ErrorManager(context, batch_mode=False)
        >>> manager.show_error_dialog(
        ...     "Command failed",
        ...     Path("/tmp/input.mp4"),
        ...     "MP4",
        ...     "MP3",
        ...     command=["ffmpeg", "-i", "input.mp4", "output.mp3"]
        ... )
    """

    def __init__(self, context: AppContext, batch_mode: bool = False) -> None:
        """Initialize the error manager.

        Args:
            context: Application services.
            batch_mode: Whether this manager operates in batch mode,
                       affecting error display behavior.
        """
        self.context = context
        self.text = context.text
        self.batch_mode = batch_mode
        self.error_handler = ErrorHandler(context.text, batch_mode)

    def clear_error(self) -> None:
        """Forget the last error and command, as before a new conversion."""
        self.error_handler.clear_error()

    def set_error(self, error_message: str, command: Optional[str] = None) -> None:
        """Set an error message for batch mode error collection.

        Stores error information for later retrieval in batch operations,
        allowing multiple errors to be accumulated and displayed together.

        Args:
            error_message: The error message describing what went wrong.
            command: The command string that failed (optional).

        Examples:
            >>> manager = ErrorManager(context, batch_mode=True)
            >>> manager.set_error("File not found", "ffmpeg -i missing.mp4 output.mp3")
        """
        self.error_handler.set_error(error_message, command)

    def show_error_dialog(
        self,
        error_message: str,
        source_file: Path,
        source_format: str,
        target_format: str,
        command: Optional[list] = None,
        last_command: Optional[str] = None,
        tool_output: Optional[str] = None,
    ) -> None:
        """Show an error dialog with formatted error details.

        Displays a user-friendly error dialog containing conversion details,
        error message, and the command that failed. In batch mode, errors
        are stored instead of immediately displayed.

        Args:
            error_message: The primary error message describing the failure.
            source_file: Path to the source file that was being converted.
            source_format: The source file format (e.g., "MP4").
            target_format: The target format being converted to (e.g., "MP3").
            command: The command list that was executed (optional).
            last_command: Alternative command string if command list unavailable.
            tool_output: What the tool itself printed, if the error message says
                more than that.

        Examples:
            >>> manager.show_error_dialog(
            ...     "Conversion failed: invalid format",
            ...     Path("/home/user/video.mp4"),
            ...     "MP4",
            ...     "AVI",
            ...     command=["ffmpeg", "-i", "video.mp4", "output.avi"]
            ... )
        """
        if self.batch_mode:
            self.error_handler.set_error(
                error_message or "Conversion failed",
                last_command
                or (" ".join(str(arg) for arg in command) if command else None),
            )
            return

        error_details = self._format_error_details(
            error_message,
            source_file,
            source_format,
            target_format,
            command,
            last_command,
        )

        summary = summarize_output(tool_output or error_message or "")

        window = ui.ConversionErrorDialogWindow(
            self.context,
            file_name=source_file.name,
            target_format=target_format,
            summary=summary,
            details=self._format_extra_details(
                error_message, summary, self._command_text(command, last_command)
            ),
            copy_content=error_details,
        )
        window.run()
        window.destroy()

    def _format_extra_details(
        self, error_message: str, summary: str, command_text: Optional[str]
    ) -> str:
        """Format what the window does not already show above the details.

        Args:
            error_message: The whole error message.
            summary: The part of it that is always visible.
            command_text: The command that failed, if one was run.

        Returns:
            str: The whole error if the summary leaves something out, and the
                command.
        """
        sections = []

        if summary != "\n".join(_filled_lines(error_message or "")):
            sections.append(error_message.strip())
        if command_text:
            sections.append(
                self.text.Errors.CONVERSION_COMMAND_DETAILS.format(command=command_text)
            )

        return "\n\n".join(sections)

    @staticmethod
    def _command_text(
        command: Optional[list], last_command: Optional[str]
    ) -> Optional[str]:
        """Write the command that failed as one text.

        Args:
            command: Command list that was executed.
            last_command: Alternative command string, used first.

        Returns:
            Optional[str]: The command, or None if there is none.
        """
        if last_command:
            return last_command
        if not command:
            return None

        is_shell_pair = len(command) == 2 and isinstance(command[1], str)
        if is_shell_pair and command[1].startswith(command[0]):
            return command[1]

        return " ".join(str(argument) for argument in command)

    def _format_error_details(
        self,
        error_message: str,
        source_file: Path,
        source_format: str,
        target_format: str,
        command: Optional[list] = None,
        last_command: Optional[str] = None,
    ) -> str:
        """Format error details for display in error dialogs.

        Creates a comprehensive error details string including file information,
        conversion attempt details, and the command that was executed.

        Args:
            error_message: The primary error message.
            source_file: Path to the source file.
            source_format: Source format extension.
            target_format: Target format extension.
            command: Command list that was executed.
            last_command: Alternative command string.

        Returns:
            str: Formatted error details string for dialog display.

        Examples:
            >>> details = manager._format_error_details(
            ...     "Command not found",
            ...     Path("/tmp/test.mp4"),
            ...     "MP4",
            ...     "MP3",
            ...     command=["ffmpeg", "-i", "test.mp4", "output.mp3"]
            ... )
            >>> print(details)
            File: test.mp4
            Conversion: MP4 → MP3
            Error: Command not found
            <BLANKLINE>
            Conversion command:
            ffmpeg -i test.mp4 output.mp3
        """
        error_details = self.text.Errors.CONVERSION_ERROR_DETAILS.format(
            file=source_file.name,
            source_format=source_format,
            target_format=target_format,
            error=error_message or self.text.Conversion.FAILED_CHECK_TOOLS_MESSAGE,
        )

        command_str = self._command_text(command, last_command)
        if command_str:
            command_details = self.text.Errors.CONVERSION_COMMAND_DETAILS.format(
                command=command_str
            )
            error_details += f"\n\n{command_details}"

        return error_details

    def get_last_error(self) -> Optional[str]:
        """Get the last error message from the error handler.

        Returns:
            Optional[str]: The last error message, or None if no specific
                          error was recorded.

        Examples:
            >>> manager.set_error("File corrupted")
            >>> error = manager.get_last_error()
            >>> print(error)
            File corrupted
        """
        error = self.error_handler.last_error
        if error and error.strip():
            return error
        return None

    def get_last_command(self) -> Optional[str]:
        """Get the last executed command string.

        Returns:
            Optional[str]: The command string that was last executed,
                          or None if no command was recorded.

        Examples:
            >>> manager.set_error("Command failed", "ffmpeg -i input.mp4 output.mp3")
            >>> cmd = manager.get_last_command()
            >>> print(cmd)
            ffmpeg -i input.mp4 output.mp3
        """
        return self.error_handler.last_command
