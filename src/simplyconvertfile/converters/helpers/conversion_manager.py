#!/usr/bin/python3
"""
Conversion execution manager for converters.

This module provides centralized command execution and progress tracking
functionality extracted from the base converter.
"""

import threading
from typing import Callable, Optional, Sequence

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.execution import (
    CommandExecutionResult,
    CommandExecutor,
    ProgressManager,
)
from simplyconvertfile.ui import (
    DangerousCommandDialogWindow,
    ErrorDialogWindow,
    GLib,
)

from .commands import Step
from .constants import SHELL_BUILTINS


class ConversionManager:
    """Manages the execution of conversion commands with progress tracking.

    This class encapsulates the complex conversion execution logic previously
    in the Converter.convert() method, providing clean separation of concerns.
    It handles command validation, progress tracking, cancellation, and error
    handling for both single and batch conversion operations.

    Attributes:
        batch_mode: Whether this manager is operating in batch mode.
        external_cancel_check: Optional external callback for cancellation checks.
        notification: Notification service for user feedback.

    Examples:
        >>> manager = ConversionManager(context, batch_mode=False)
        >>> result = manager.execute_conversion(
        ...     steps=[Step.from_argv(["ffmpeg", "-i", "input.mp4", "output.mp3"])],
        ...     input_file_name="video.mp4",
        ...     target_format="MP3"
        ... )
    """

    def __init__(
        self,
        context: AppContext,
        batch_mode: bool = False,
        external_cancel_check: Optional[Callable[[], bool]] = None,
        interactive: bool = True,
    ):
        """Initialize the conversion manager.

        Args:
            context: Application services.
            batch_mode: Whether this manager operates in batch mode for
                       multiple file conversions.
            external_cancel_check: Optional callback function that returns
                                 True if conversion should be cancelled.
            interactive: False if nobody can confirm a dangerous command,
                        which is then always refused.
        """
        self.context = context
        self.text = context.text
        self.settings_manager = context.settings
        self.dependencies = context.dependencies
        self.notification = context.notification
        self.batch_mode = batch_mode
        self.interactive = interactive
        self.external_cancel_check = external_cancel_check

    def execute_conversion(
        self,
        steps: Sequence[Step],
        input_file_name: str,
        target_format: str,
        cancel_callback: Optional[Callable[[], None]] = None,
    ) -> CommandExecutionResult:
        """Execute the conversion with progress tracking and error handling.

        Orchestrates the complete conversion process including command execution,
        progress monitoring, cancellation handling, and result reporting.

        Args:
            steps: The commands to run in order.
            input_file_name: Name of the input file for progress messages.
            target_format: Target format extension for progress messages.
            cancel_callback: Optional callback to execute on cancellation.

        Returns:
            CommandExecutionResult: Result object containing success status,
                                  error message (if any), and cancellation flag.

        Raises:
            Exception: Propagates any unexpected execution errors.
        """
        try:
            cancellation_state = {"cancelled": False}

            def internal_cancel_callback() -> None:
                cancellation_state["cancelled"] = True
                if cancel_callback:
                    cancel_callback()

            def cancel_check() -> bool:
                if cancellation_state["cancelled"]:
                    return True
                if self.external_cancel_check and self.external_cancel_check():
                    return True
                return False

            executor = CommandExecutor(
                self.context,
                cancel_check=cancel_check,
                batch_mode=self.batch_mode,
                allow_dangerous_commands=self.interactive
                and self.settings_manager.get("allow_dangerous_commands", False),
                dangerous_command_confirm_fn=self._create_dangerous_command_confirm_fn(),
            )

            progress_manager = ProgressManager(
                self.context,
                batch_mode=self.batch_mode,
                cancel_callback=internal_cancel_callback,
            )

            result = self._perform_conversion_execution(
                executor,
                progress_manager,
                steps,
                input_file_name,
                target_format,
            )

            return result

        except Exception as e:
            return CommandExecutionResult(
                success=False,
                error_message=f"Conversion execution failed: {str(e)}",
                cancelled=False,
            )

    def _create_dangerous_command_confirm_fn(self):
        """Create a thread-safe confirmation callback for dangerous commands.

        Returns a callable that shows a GTK confirmation dialog on the main
        thread (via GLib.idle_add) and blocks the worker thread until the
        user responds. This is necessary because command execution runs on
        a background thread but GTK dialogs must run on the main thread.

        Returns:
            Callable[[str, str], bool]: Function taking (reason, command_str)
                                       that returns True if user confirms.
        """

        def confirm_dangerous_command(reason: str, command_str: str) -> bool:
            result_event = threading.Event()
            user_confirmed = [False]

            def show_dialog() -> bool:
                try:
                    message = (
                        self.text.Security.DANGEROUS_COMMAND_CONFIRM_MESSAGE.format(
                            reason=reason, command=command_str
                        )
                    )
                    user_confirmed[0] = DangerousCommandDialogWindow(
                        self.context, message=message, command=command_str
                    ).run()
                except Exception as error:
                    self.logger.error(
                        "Could not ask to confirm a dangerous command: {}", str(error)
                    )
                finally:
                    result_event.set()
                return False  # Don't repeat GLib.idle_add

            GLib.idle_add(show_dialog)
            result_event.wait()
            return user_confirmed[0]

        return confirm_dangerous_command

    def _perform_conversion_execution(
        self,
        executor: CommandExecutor,
        progress_manager: ProgressManager,
        steps: Sequence[Step],
        input_file_name: str,
        target_format: str,
    ) -> CommandExecutionResult:
        """Perform the actual conversion execution with progress tracking.

        Internal method that runs the steps in the background while the
        progress dialog is shown.

        Args:
            executor: CommandExecutor instance for running commands.
            progress_manager: ProgressManager for UI feedback.
            steps: The commands to run in order.
            input_file_name: Input filename for progress messages.
            target_format: Target format for progress messages.

        Returns:
            CommandExecutionResult: Execution result with success/error details.
        """
        message = self.text.UI.CONVERSION_PROGRESS_LABEL.format(
            file=input_file_name, extension=target_format
        )

        def execution_func() -> CommandExecutionResult:
            return executor.execute_steps(steps)

        return progress_manager.execute_with_progress(
            execution_func, message, timeout_ms=100
        )

    def validate_tools(self, steps: Sequence[Step]) -> Optional[str]:
        """Validate that all required tools are available for command execution.

        Checks the program of every command in every step, so a tool is
        reported once however many steps use it. Shell builtins are not tools.

        Args:
            steps: The commands the conversion will run.

        Returns:
            Optional[str]: Error message if any required tools are missing,
                          None if all tools are available.

        Examples:
            >>> manager = ConversionManager(context)
            >>> error = manager.validate_tools(
            ...     [Step.from_argv(["ffmpeg", "-i", "input.mp4", "output.mp3"])]
            ... )
            >>> if error:
            ...     print(f"Missing tool: {error}")
        """
        missing_tools = {}

        for step in steps:
            for tool_name in step.executables:
                if tool_name in SHELL_BUILTINS or tool_name in missing_tools:
                    continue
                install_command = self.dependencies.get_install_instructions(tool_name)
                if install_command:
                    missing_tools[tool_name] = install_command

        if len(missing_tools) == 1:
            ((tool_name, install_command),) = missing_tools.items()
            return self._format_missing_tool_error(tool_name, install_command)

        if missing_tools:
            error_parts = ["Missing required tools:"]
            for tool_name, install_command in missing_tools.items():
                error_parts.append(f"• {tool_name}: {install_command}")
            return "\n".join(error_parts)

        return None

    def _format_missing_tool_error(self, tool_name: str, install_command: str) -> str:
        """Format error message for a missing tool dependency.

        Args:
            tool_name: Name of the missing tool.
            install_command: Installation command for the tool.

        Returns:
            str: Formatted error message with installation instructions.
        """
        return self.text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
            tool=tool_name, install_command=install_command
        )

    def handle_cancellation(self, target_format: str) -> None:
        """Handle conversion cancellation with user notification.

        Args:
            target_format: The target format that was being converted to.
        """
        self.notification.notify_cancelled_conversion(target_format)

    def handle_conversion_error(
        self,
        result: CommandExecutionResult,
        input_file_name: str,
        target_format: str,
        batch_mode: bool = False,
    ) -> str:
        """Handle conversion error and return formatted error message.

        Processes execution failures, sends appropriate notifications,
        and formats error messages for user display.

        Args:
            result: Execution result containing error details.
            input_file_name: Name of the input file that failed.
            target_format: Target format that was being converted to.
            batch_mode: Whether running in batch mode (affects notifications).

        Returns:
            str: Formatted error message for further processing or display.

        Examples:
            >>> result = CommandExecutionResult(success=False, error_message="Command failed")
            >>> error_msg = manager.handle_conversion_error(
            ...     result, "input.mp4", "MP3", batch_mode=False
            ... )
        """
        if not batch_mode:
            self.notification.notify_conversion_failure(
                file_name=input_file_name, extension=target_format
            )

        error_message = result.error_message or "Conversion failed"
        return error_message

    def show_missing_tool_dialog(
        self,
        tool_name: str,
        install_command: str,
        batch_mode: bool = False,
        attempted_command: Optional[str] = None,
    ) -> None:
        """Show dialog for missing tool dependency with installation instructions.

        Displays a user-friendly dialog explaining the missing dependency
        and providing installation commands.

        Args:
            tool_name: Name of the missing tool.
            install_command: Command to install the missing tool.
            batch_mode: Whether in batch mode (affects dialog behavior).
            attempted_command: Optional command that would be executed.

        Examples:
            >>> manager.show_missing_tool_dialog(
            ...     "ffmpeg",
            ...     "sudo apt install ffmpeg",
            ...     attempted_command="ffmpeg -i input.mp4 output.mp3"
            ... )
        """
        if batch_mode:
            return

        self.notification.notify_missing_dependency(tool_name)

        main_message = self.text.Errors.MISSING_TOOL_MAIN_MESSAGE.format(tool=tool_name)
        error_details = self.text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
            tool=tool_name, install_command=install_command
        )

        if attempted_command:
            error_details += f"\n\nCommand that would be executed:\n{attempted_command}"

        ErrorDialogWindow(
            self.context,
            message=main_message,
            error_details=error_details,
            copy_content=install_command,
            copy_button_label=self.text.UI.COPY_COMMAND_BUTTON_LABEL,
            copy_confirmation_message=self.text.UI.INSTALL_COMMAND_COPIED_MESSAGE,
        ).run()
