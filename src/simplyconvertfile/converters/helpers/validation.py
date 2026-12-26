#!/usr/bin/python3
"""
Tool validation utilities for converters.

Provides utilities for checking tool availability and managing dependencies.
"""

from typing import Callable, List, Optional, Sequence

from simplyconvertfile.context import AppContext

from .commands import Step, split_steps, tokenize
from .constants import SHELL_BUILTINS


class ToolValidator:
    """Validates tool availability and manages dependency checking.

    Provides centralized tool validation for converter operations, handling
    both single tools and complex shell commands. Supports batch mode operation
    and user-friendly dialog display for missing dependencies.

    Attributes:
        batch_mode: Whether operating in batch mode (affects dialog behavior).
        show_missing_dialog_fn: Optional callback to display missing tool dialogs.
        _dialog_shown: Internal flag to prevent duplicate error dialogs.

    Examples:
        >>> def show_dialog(msg): print(f"Missing tool: {msg}")
        >>> validator = ToolValidator(
        ...     context, batch_mode=False, show_missing_dialog_fn=show_dialog
        ... )
        >>> available = validator.check_tool("ffmpeg")
        >>> if not available:
        ...     print("ffmpeg is not available")
    """

    def __init__(
        self,
        context: AppContext,
        batch_mode: bool = False,
        show_missing_dialog_fn: Optional[Callable[[str], None]] = None,
    ):
        """Initialize the tool validator.

        Args:
            context: Application services.
            batch_mode: Whether running in batch mode, which suppresses
                       individual error dialogs.
            show_missing_dialog_fn: Optional callback function to display
                                  dialogs for missing tools.
        """
        self.dependencies = context.dependencies
        self.batch_mode = batch_mode
        self.show_missing_dialog_fn = show_missing_dialog_fn
        self._dialog_shown = False

    def check_tool(self, tool_name: str) -> bool:
        """Check if a single tool is available on the system.

        Verifies tool availability by checking for installation instructions,
        which are only available for tools that are not installed.

        Args:
            tool_name: Name of the tool to check for availability.

        Returns:
            bool: True if the tool is available, False if it's missing.

        Examples:
            >>> validator = ToolValidator(context)
            >>> available = validator.check_tool("convert")  # ImageMagick
            >>> print(f"ImageMagick available: {available}")
        """
        install_cmd = self.dependencies.get_install_instructions(tool_name)

        if install_cmd:
            if (
                not self.batch_mode
                and self.show_missing_dialog_fn
                and not self._dialog_shown
            ):
                self.show_missing_dialog_fn(install_cmd)
                self._dialog_shown = True
            return False
        return True

    def check_tools(self, tool_names: List[str]) -> bool:
        """Check if all tools in a list are available.

        Validates availability of multiple tools, returning False if any
        tool in the list is not available.

        Args:
            tool_names: List of tool names to check for availability.

        Returns:
            bool: True if all tools are available, False if any are missing.

        Examples:
            >>> validator = ToolValidator(context)
            >>> tools = ["ffmpeg", "ffprobe", "lame"]
            >>> all_available = validator.check_tools(tools)
            >>> print(f"All audio tools available: {all_available}")
        """
        return all(self.check_tool(tool) for tool in tool_names)

    def check_steps(self, steps: Sequence[Step]) -> bool:
        """Check the tools that the steps of a conversion run.

        Shell builtins such as ``cd`` are not tools and are skipped.

        Args:
            steps: The steps to check.

        Returns:
            bool: True if every tool is available, False otherwise.

        """
        tools = [
            executable
            for step in steps
            for executable in step.executables
            if executable not in SHELL_BUILTINS
        ]
        return self.check_tools(tools)

    def check_shell_command(self, command: str) -> bool:
        """Check all tools referenced in a command line.

        Pipes, redirects and ``&&`` chains are understood, and operators inside
        quotes are plain text.

        Args:
            command: Command line containing one or more tool calls.

        Returns:
            bool: True if all tools in the command are available, False otherwise.

        Raises:
            ValueError: If the command line has an unclosed quote.

        Examples:
            >>> validator = ToolValidator(context)
            >>> cmd = "ffmpeg -i input.mp4 output.mp3 && rm temp.mp4"
            >>> valid = validator.check_shell_command(cmd)
            >>> print(f"Command tools available: {valid}")
        """
        return self.check_steps(split_steps(tokenize(command)))
