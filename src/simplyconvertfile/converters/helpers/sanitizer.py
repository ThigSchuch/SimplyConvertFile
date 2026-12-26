#!/usr/bin/python3
"""
Command sanitizer for dangerous command detection.

This module provides security checking for commands before execution,
detecting potentially dangerous operations like file deletion, privilege
escalation, network access, and system control commands.
"""

from pathlib import PurePosixPath
from typing import Optional, Sequence, Union

from simplyconvertfile.utils.logging import Logger
from simplyconvertfile.utils.text import Text

from .commands import Step
from .constants import DANGEROUS_COMMAND_CATEGORY_NAMES, DANGEROUS_COMMANDS


class CommandSanitizer:
    """Detects dangerous commands before execution.

    Checks the executable of every command a step runs, including each side of
    a pipe or chain. Arguments are never searched, so a file name such as
    ``a && rm`` is only text. Used as a security gate at the command execution
    chokepoint.

    Examples:
        >>> sanitizer = CommandSanitizer(logger, text)
        >>> reason = sanitizer.check_command("ffmpeg -i input.mp4 output.mp3")
        >>> print(reason)
        None
        >>> reason = sanitizer.check_command("rm -rf /tmp/test && ffmpeg ...")
        >>> print(reason)
        Blocked command 'rm' detected (file deletion)
    """

    def __init__(self, logger: Logger, text: Text) -> None:
        """Initialize the sanitizer.

        Args:
            logger: Logger used for warnings.
            text: Translated messages, used to label the blocked commands.
        """
        self.logger = logger
        self.text = text

    def check_command(self, command: Union[str, Sequence[str], Step]) -> Optional[str]:
        """Check one command for dangerous executables.

        Args:
            command: A command line, a step, or an argument list. The elements
                of an argument list are never split or interpreted.

        Returns:
            Optional[str]: Human-readable reason string if a dangerous command
                          is detected (e.g., "Blocked command 'rm' detected
                          (file deletion)"), or None if the command is safe.

        Raises:
            ValueError: If a command line has an unclosed quote.

        Examples:
            >>> sanitizer = CommandSanitizer(logger, text)
            >>> sanitizer.check_command("convert input.jpg output.png")
            >>> sanitizer.check_command("sudo ffmpeg -i input.mp4 output.mp3")
            "Blocked command 'sudo' detected (privilege escalation)"
        """
        if isinstance(command, Step):
            step = command
        elif isinstance(command, str):
            step = Step.parse(command)
        else:
            step = Step.from_argv(command)

        return self._check_step(step)

    def check_steps(self, steps: Sequence[Step]) -> Optional[str]:
        """Check every step of a conversion.

        Args:
            steps: The steps to check.

        Returns:
            Optional[str]: The reason for the first dangerous command, or None
                          if every step is safe.
        """
        for step in steps:
            reason = self._check_step(step)
            if reason:
                return reason
        return None

    def _check_step(self, step: Step) -> Optional[str]:
        """Check the executable of each command in a step.

        Args:
            step: The step to analyze.

        Returns:
            Optional[str]: Reason string if dangerous, None if safe.
        """
        for command in step.commands:
            executable = self._extract_executable(command)
            if not executable:
                continue

            base_name = PurePosixPath(executable).name

            if base_name in DANGEROUS_COMMANDS:
                category_name = DANGEROUS_COMMAND_CATEGORY_NAMES.get(
                    base_name, "CATEGORY_DANGEROUS_OPERATION"
                )
                category = getattr(self.text.Security, category_name)
                reason = f"Blocked command '{base_name}' detected ({category})"
                self.logger.warning(
                    "Dangerous command detected: '{}' in command: {}",
                    base_name,
                    step.command_line[:100],
                )
                return reason

        return None

    @staticmethod
    def _extract_executable(command: Sequence[str]) -> Optional[str]:
        """Extract the executable name from the arguments of one command.

        Skips environment variable assignments before the executable
        (e.g., ``FOO=bar command args``).

        Args:
            command: The words of a single command, without operators.

        Returns:
            Optional[str]: The executable name, or None if there is none.
        """
        for word in command:
            if "=" in word and not word.startswith("-"):
                continue
            return word
        return None
