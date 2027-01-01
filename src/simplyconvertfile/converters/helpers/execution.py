#!/usr/bin/python3
"""
Command execution manager for converters.

This module provides a centralized command execution system that handles
progress tracking, cancellation, and different execution modes.
"""

import contextlib
import locale
import os
import select
import shlex
import signal
import subprocess
import threading
from pathlib import Path
from typing import IO, Callable, List, Optional, Sequence, Union

from simplyconvertfile import ui
from simplyconvertfile.context import AppContext

from .commands import Step
from .constants import SHELL_BUILTINS
from .sanitizer import CommandSanitizer

# How long to wait for a killed command to be reaped (seconds)
PROCESS_REAP_TIMEOUT_SECONDS = 2

# How many times per poll interval a running command checks whether it ended,
# on systems that cannot tell when it does
EXIT_CHECKS_PER_POLL = 5
MILLISECONDS_PER_SECOND = 1000

READ_SIZE_BYTES = 64 * 1024
# The first error is often the useful one, and the last lines say how it ended.
KEPT_START_BYTES = 64 * 1024
KEPT_END_BYTES = 256 * 1024
LEFT_OUT_MARK = "\n[…]\n"


class BoundedOutput:
    """The output of a command, without the middle part once it gets too long."""

    def __init__(self) -> None:
        """Start with no output."""
        self._start = bytearray()
        self._end = bytearray()
        self._left_out = False

    def read_from(self, stream: IO[bytes]) -> None:
        """Collect everything a command writes until it closes the stream.

        Args:
            stream: Buffered end of the pipe the command writes to.
        """
        with contextlib.suppress(OSError, ValueError):
            while chunk := stream.read1(READ_SIZE_BYTES):
                self.add(chunk)

    def add(self, chunk: bytes) -> None:
        """Add the next part of the output.

        Args:
            chunk: Bytes as the command wrote them.
        """
        free_bytes = KEPT_START_BYTES - len(self._start)
        self._start += chunk[:free_bytes]
        self._end += chunk[free_bytes:]

        # Trimmed only at twice the size, so that few bytes are moved around.
        if len(self._end) > 2 * KEPT_END_BYTES:
            del self._end[:-KEPT_END_BYTES]
            self._left_out = True

    @property
    def text(self) -> str:
        """Return the output as text, marking the place where some is left out."""
        if self._left_out:
            return self._decode(self._start) + LEFT_OUT_MARK + self._decode(self._end)
        return self._decode(self._start + self._end)

    @staticmethod
    def _decode(output: bytearray) -> str:
        """Decode output and turn every kind of line end into a newline."""
        text = output.decode(locale.getencoding(), "replace")
        return text.replace("\r\n", "\n").replace("\r", "\n")


class CommandExecutionResult:
    """Result of command execution with metadata.

    Encapsulates the outcome of a command execution, including success status,
    error messages, the command that was run, and cancellation state.

    Attributes:
        success: Whether the command executed successfully.
        error_message: Error message if execution failed.
        command: The command string that was executed.
        cancelled: Whether the execution was cancelled by the user.
        tool_output: What the tool itself printed, without the step or command.

    Examples:
        >>> result = CommandExecutionResult(
        ...     success=True,
        ...     command="ffmpeg -i input.mp4 output.mp3"
        ... )
        >>> print(result.success)
        True
    """

    def __init__(
        self,
        success: bool,
        error_message: Optional[str] = None,
        command: Optional[str] = None,
        cancelled: bool = False,
        tool_output: Optional[str] = None,
    ):
        """Initialize command execution result.

        Args:
            success: True if the command completed successfully.
            error_message: Error message if the command failed.
            command: The command string that was executed.
            cancelled: True if the execution was cancelled.
            tool_output: What the tool itself printed.
        """
        self.success = success
        self.error_message = error_message
        self.command = command
        self.cancelled = cancelled
        self.tool_output = tool_output


class SubprocessResult:
    """Result of subprocess execution with captured output.

    Contains the complete result of a subprocess execution, including return code,
    stdout, stderr, and the command that was run.

    Attributes:
        returncode: The process return code (0 for success).
        stdout: Standard output captured from the process.
        stderr: Standard error captured from the process.
        command: The command string that was executed.
        success: Boolean indicating if the process succeeded (returncode == 0).

    Examples:
        >>> result = SubprocessResult(
        ...     returncode=0,
        ...     stdout="Conversion complete",
        ...     command="ffmpeg -version"
        ... )
        >>> print(result.success)
        True
    """

    def __init__(
        self,
        returncode: int,
        stdout: str = "",
        stderr: str = "",
        command: str = "",
        failed_message: str = "",
    ):
        """Initialize subprocess result.

        Args:
            returncode: The exit code from the subprocess.
            stdout: Captured standard output.
            stderr: Captured standard error.
            command: The command that was executed.
            failed_message: Generic message used when there is no output.
        """
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.command = command
        self.failed_message = failed_message
        self.success = returncode == 0

    @property
    def error_output(self) -> str:
        """Get error output, preferring stderr but falling back to stdout.

        Returns the most relevant error output for user display. If stderr
        is empty, falls back to stdout. If both are empty, returns a generic
        failure message.

        Returns:
            str: The error output string for display.

        Examples:
            >>> result = SubprocessResult(1, "", "ffmpeg: command not found")
            >>> print(result.error_output)
            ffmpeg: command not found
        """
        return self.stderr or self.stdout or self.failed_message


class CommandExecutor:
    """Manages command execution with progress tracking and cancellation support.

    Handles the complexity of executing commands (regular, chained, shell)
    while providing progress feedback and proper cancellation handling.
    Supports both single commands and multi-step chained operations.

    Attributes:
        cancel_check: Optional callback to check for cancellation requests.
        batch_mode: Whether operating in batch mode (affects progress display).
        _cancelled: Internal flag tracking cancellation state.

    Examples:
        >>> def cancel_check(): return False
        >>> executor = CommandExecutor(
        ...     context, cancel_check=cancel_check, batch_mode=False
        ... )
        >>> result = executor.execute_steps([Step.from_argv(["echo", "hello"])])
        >>> print(result.success)
        True
    """

    def __init__(
        self,
        context: AppContext,
        cancel_check: Optional[Callable[[], bool]] = None,
        batch_mode: bool = False,
        allow_dangerous_commands: bool = False,
        dangerous_command_confirm_fn: Optional[Callable[[str, str], bool]] = None,
    ):
        """Initialize the command executor.

        Args:
            context: Application services.
            cancel_check: Optional callback function that returns True if
                         the operation should be cancelled.
            batch_mode: Whether operating in batch mode, affecting progress
                       display behavior.
            allow_dangerous_commands: If True, dangerous commands show a
                                    confirmation dialog instead of being
                                    hard-blocked.
            dangerous_command_confirm_fn: Optional callback that takes
                                        (reason, command_str) and returns
                                        True if the user confirms execution.
                                        Only used when allow_dangerous_commands
                                        is True.
        """
        self.logger = context.logger
        self.text = context.text
        self.cancel_check = cancel_check
        self.batch_mode = batch_mode
        self._cancelled = False
        self._allow_dangerous_commands = allow_dangerous_commands
        self._dangerous_command_confirm_fn = dangerous_command_confirm_fn
        self._sanitizer = CommandSanitizer(context.logger, context.text)

    def execute_steps(
        self,
        steps: Sequence[Step],
        progress_callback: Optional[Callable] = None,
    ) -> CommandExecutionResult:
        """Run the steps of a conversion in order, stopping at the first failure.

        Every step is checked for dangerous commands before the first one runs.
        A step runs directly from its argument list, or through a shell when it
        has pipes or redirects. A ``cd`` step changes the directory of the steps
        after it. If a step uses another shell builtin, the whole chain runs as
        one shell script instead.

        Args:
            steps: The steps to run.
            progress_callback: Optional callback for step-by-step progress updates.

        Returns:
            CommandExecutionResult: Result with success status, error details,
                                  the command line and the cancellation state.

        Examples:
            >>> steps = [Step.from_argv(["echo", "one"]), Step.from_argv(["echo", "two"])]
            >>> result = executor.execute_steps(steps)
            >>> print(result.success)
            True
        """
        self.logger.debug("Executing steps: {}", [step.command_line for step in steps])
        if not steps:
            self.logger.error("Empty command provided")
            return CommandExecutionResult(
                success=False, error_message=self.text.Operations.EMPTY_COMMAND_MESSAGE
            )

        if self._is_cancelled():
            self.logger.info("Command execution cancelled before start")
            return CommandExecutionResult(
                success=False, cancelled=True, error_message="Operation cancelled"
            )

        # Check every step upfront so we never run half of a dangerous chain
        for step in steps:
            safety_result = self._check_step_safety(step)
            if safety_result is not None:
                return safety_result

        if any(self._needs_shell_script(step) for step in steps):
            return self._execute_as_shell_script(steps)

        return self._execute_each_step(steps, progress_callback)

    @staticmethod
    def _needs_shell_script(step: Step) -> bool:
        """Return True if a step uses a shell builtin other than ``cd <dir>``."""
        return not step.is_change_directory and any(
            executable in SHELL_BUILTINS for executable in step.executables
        )

    def _execute_as_shell_script(self, steps: Sequence[Step]) -> CommandExecutionResult:
        """Run all steps as one shell script joined with ``&&``.

        Args:
            steps: The steps to run in a single shell.

        Returns:
            CommandExecutionResult: Result of the script.
        """
        script = " && ".join(step.command_line for step in steps)
        result = self.run_cancellable_command(
            script, shell=True, cancel_check=self._is_cancelled
        )

        return CommandExecutionResult(
            success=result.success,
            error_message=None if result.success else result.error_output,
            command=result.command,
            cancelled=self._cancelled,
        )

    def _execute_each_step(
        self, steps: Sequence[Step], progress_callback: Optional[Callable]
    ) -> CommandExecutionResult:
        """Run the steps one by one with individual progress tracking.

        Args:
            steps: The steps to run sequentially.
            progress_callback: Optional callback for step-by-step progress updates.

        Returns:
            CommandExecutionResult: Result of the sequential execution.
        """
        total_steps = len(steps)
        working_directory: Optional[Path] = None
        previous_result: Optional[SubprocessResult] = None
        result: Optional[SubprocessResult] = None

        for step_index, step in enumerate(steps):
            if self._is_cancelled():
                return CommandExecutionResult(
                    success=False, cancelled=True, error_message="Operation cancelled"
                )

            if progress_callback:
                progress_callback(
                    step_index, total_steps, f"Step {step_index + 1}/{total_steps}"
                )

            if step.is_change_directory:
                target_directory = (working_directory or Path()) / step.argv[1]
                if target_directory.is_dir():
                    working_directory = target_directory
                    continue
                result = SubprocessResult(
                    returncode=1,
                    stderr=f"cd: {step.argv[1]}: No such file or directory",
                    command=step.command_line,
                    failed_message=self.text.Operations.FAILED_MESSAGE,
                )
            elif step.uses_shell:
                result = self.run_cancellable_command(
                    step.command_line,
                    shell=True,
                    cwd=working_directory,
                    cancel_check=self._is_cancelled,
                )
            else:
                result = self.run_cancellable_command(
                    step.argv,
                    cwd=working_directory,
                    cancel_check=self._is_cancelled,
                )

            if not result.success:
                return CommandExecutionResult(
                    success=False,
                    error_message=self._step_error_message(
                        step, result, previous_result, step_index, total_steps
                    ),
                    command=result.command,
                    cancelled=self._cancelled,
                    tool_output=self._failed_tool(
                        step, result, previous_result
                    ).error_output,
                )

            previous_result = result

        self.logger.debug("Steps completed, cancelled={}", self._cancelled)
        return CommandExecutionResult(
            success=True,
            command=result.command if result else None,
            cancelled=self._cancelled,
        )

    @staticmethod
    def _failed_tool(
        step: Step,
        result: SubprocessResult,
        previous_result: Optional[SubprocessResult],
    ) -> SubprocessResult:
        """Find the tool to blame for a failed step.

        Args:
            step: The step that failed.
            result: Outcome of the failed step.
            previous_result: Outcome of the step before it, if any.

        Returns:
            SubprocessResult: The step before a failed ``test -f`` check, which did
                not write its file, else the failed step.
        """
        argv = step.argv
        is_validation_step = len(argv) >= 3 and argv[0] == "test" and argv[1] == "-f"

        return previous_result if is_validation_step and previous_result else result

    def _step_error_message(
        self,
        step: Step,
        result: SubprocessResult,
        previous_result: Optional[SubprocessResult],
        step_index: int,
        total_steps: int,
    ) -> str:
        """Describe why a step failed.

        Args:
            step: The step that failed.
            result: Outcome of the failed step.
            previous_result: Outcome of the step before it, if any.
            step_index: Position of the step, starting at 0.
            total_steps: Number of steps in the conversion.

        Returns:
            str: The tool's own output for a lone step, a missing-file message
                for a failed ``test -f`` check, else the step number with the
                tool's output.
        """
        failed_tool = self._failed_tool(step, result, previous_result)

        if failed_tool is not result:
            return self.text.Operations.FILE_VALIDATION_FAILED_MESSAGE.format(
                file=step.argv[2], previous_error=failed_tool.error_output or ""
            )

        if total_steps == 1:
            return result.error_output

        return self.text.Operations.CHAINED_COMMAND_STEP_FAILED_MESSAGE.format(
            step=step_index + 1,
            total=total_steps,
            error=result.error_output,
            command=step.command_line,
        )

    def run_cancellable_command(
        self,
        command: Union[str, List[str]],
        shell: bool = False,
        cwd: Optional[Path] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        poll_interval: float = 0.05,
    ) -> SubprocessResult:
        """Run a command with cancellation support and output capture.

        Executes a subprocess with the ability to cancel mid-execution,
        capturing both stdout and stderr for error reporting.

        Args:
            command: Command to run, either as string (shell mode) or list
                    (direct execution).
            shell: Whether to execute in shell mode.
            cwd: Optional working directory for the command.
            cancel_check: Callback function that returns True to cancel.
            poll_interval: Time interval between cancellation checks.

        Returns:
            SubprocessResult: Complete result including return code, outputs,
                            and command string.

        Examples:
            >>> result = executor.run_cancellable_command(
            ...     ["echo", "hello"],
            ...     cancel_check=lambda: False
            ... )
            >>> print(result.stdout.strip())
            hello
        """
        cmd_str = command if isinstance(command, str) else shlex.join(command)

        self.logger.debug(
            "Running cancellable command: {}, shell: {}, cwd: {}", cmd_str, shell, cwd
        )

        if cancel_check and cancel_check():
            self.logger.info("Command cancelled before execution")
            return SubprocessResult(
                returncode=-1,
                stderr=self.text.Operations.CANCELLED_BY_USER_MESSAGE,
                command=cmd_str,
                failed_message=self.text.Operations.FAILED_MESSAGE,
            )

        try:
            self.logger.debug("Starting subprocess")
            process = subprocess.Popen(
                command,
                shell=shell,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                cwd=str(cwd) if cwd else None,
                start_new_session=True,
            )

            # Drain stdout/stderr in background threads to prevent
            # pipe buffer deadlock (OS pipe buffer is ~64KB on Linux;
            # ffmpeg can easily fill it with progress output on stderr,
            # causing the process to block on write() and appear hung).
            stdout_output = BoundedOutput()
            stderr_output = BoundedOutput()

            stdout_thread = threading.Thread(
                target=stdout_output.read_from, args=(process.stdout,), daemon=True
            )
            stderr_thread = threading.Thread(
                target=stderr_output.read_from, args=(process.stderr,), daemon=True
            )
            stdout_thread.start()
            stderr_thread.start()

            if not self._wait_until_done(process, cancel_check, poll_interval):
                self.logger.info("Command cancelled during execution")
                self._kill_process_tree(process)
                # Wait for drain threads to finish after kill
                stdout_thread.join(timeout=2)
                stderr_thread.join(timeout=2)
                return SubprocessResult(
                    returncode=-1,
                    stderr=self.text.Operations.CANCELLED_BY_USER_MESSAGE,
                    command=cmd_str,
                    failed_message=self.text.Operations.FAILED_MESSAGE,
                )

            # Wait for drain threads to finish
            stdout_thread.join(timeout=5)
            stderr_thread.join(timeout=5)

            self.logger.debug(
                "Command completed with return code: {}", process.returncode
            )

            return SubprocessResult(
                returncode=process.returncode,
                stdout=stdout_output.text,
                stderr=stderr_output.text,
                command=cmd_str,
                failed_message=self.text.Operations.FAILED_MESSAGE,
            )

        except Exception as e:
            self.logger.error("Exception during command execution: {}", str(e))
            return SubprocessResult(
                returncode=-1,
                stderr=str(e),
                command=cmd_str,
                failed_message=self.text.Operations.FAILED_MESSAGE,
            )

    @staticmethod
    def _wait_until_done(
        process: subprocess.Popen,
        cancel_check: Optional[Callable[[], bool]],
        poll_interval: float,
    ) -> bool:
        """Wait until a command ends or is cancelled.

        Args:
            process: The running command.
            cancel_check: Callback function that returns True to cancel.
            poll_interval: Seconds between cancellation checks.

        Returns:
            bool: True if the command ended, False if it has to be stopped.
        """
        try:
            process_descriptor = os.pidfd_open(process.pid)
        except (AttributeError, OSError):
            # Older kernels and some sandboxes do not have it.
            exit_check_interval = poll_interval / EXIT_CHECKS_PER_POLL
            while True:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=exit_check_interval)
                    return True
                if cancel_check and cancel_check():
                    return False

        try:
            # Becomes readable the moment the command ends.
            poller = select.poll()
            poller.register(process_descriptor, select.POLLIN)
            while not poller.poll(poll_interval * MILLISECONDS_PER_SECOND):
                if cancel_check and cancel_check():
                    return False
        finally:
            os.close(process_descriptor)

        process.wait()
        return True

    @staticmethod
    def _kill_process_tree(process: subprocess.Popen) -> None:
        """Kill a command and every process it started.

        The command runs in its own session, so its process group holds the
        command and the children of wrapper scripts and shells.

        Args:
            process: The command to stop.
        """
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            with contextlib.suppress(Exception):
                process.kill()

        with contextlib.suppress(Exception):
            process.wait(timeout=PROCESS_REAP_TIMEOUT_SECONDS)

    def _is_cancelled(self) -> bool:
        """Check if the current operation has been cancelled.

        Internal method that checks both internal cancellation state and
        external cancellation callback.

        Returns:
            bool: True if the operation should be cancelled.
        """
        if self._cancelled:
            return True
        if self.cancel_check and self.cancel_check():
            self._cancelled = True
            return True
        return False

    def _check_step_safety(self, step: Step) -> Optional[CommandExecutionResult]:
        """Check if a step is safe to execute.

        Uses the CommandSanitizer to detect dangerous commands. If a dangerous
        command is detected:
        - When allow_dangerous_commands is False: returns a hard-block failure result.
        - When allow_dangerous_commands is True: invokes the confirmation callback.
          If the user confirms, caches the confirmation and returns None (proceed).
          If the user cancels, returns a failure result.

        Args:
            step: Step to check.

        Returns:
            Optional[CommandExecutionResult]: Failure result if blocked/cancelled,
                                            or None if safe to proceed.
        """
        cmd_str = step.command_line

        reason = self._sanitizer.check_command(step)
        if reason is None:
            return None  # Command is safe

        if not self._allow_dangerous_commands:
            # Hard block — no dialog, just fail
            error_msg = self.text.Security.DANGEROUS_COMMAND_BLOCKED_MESSAGE.format(
                reason=reason, command=cmd_str
            )
            self.logger.warning("Dangerous command hard-blocked: {}", cmd_str[:100])
            return CommandExecutionResult(
                success=False,
                error_message=error_msg,
                command=cmd_str,
            )

        # allow_dangerous_commands is True — ask user via confirmation callback
        if self._dangerous_command_confirm_fn:
            confirmed = self._dangerous_command_confirm_fn(reason, cmd_str)
            if confirmed:
                self.logger.info("User confirmed dangerous command: {}", cmd_str[:100])
                return None  # Proceed
            else:
                self.logger.info("User rejected dangerous command: {}", cmd_str[:100])
                return CommandExecutionResult(
                    success=False,
                    error_message=self.text.Security.DANGEROUS_COMMAND_BLOCKED_MESSAGE.format(
                        reason=reason, command=cmd_str
                    ),
                    command=cmd_str,
                    cancelled=True,
                )

        # allow_dangerous_commands is True but no confirm callback — proceed
        self.logger.warning(
            "Dangerous command allowed without confirmation (no callback): {}",
            cmd_str[:100],
        )
        return None


class ProgressManager:
    """Manages progress dialogs and execution with UI feedback.

    Handles the complexity of progress dialog management, GTK event processing,
    and coordination between background execution and UI updates. Provides
    cancellation support and proper cleanup.

    Attributes:
        batch_mode: Whether operating in batch mode (no UI dialogs).
        _progress_window: The GTK progress dialog window.
        _cancelled: Internal cancellation flag.
        _cancelling: Flag indicating cancellation is in progress.
        _cancel_callback: Callback to execute on cancellation.
        _cancelling_timeout_counter: Counter for cancellation timeout.
        _max_cancelling_timeouts: Maximum timeouts before forced cleanup.

    Examples:
        >>> manager = ProgressManager(context, batch_mode=False)
        >>> def execution(): return CommandExecutionResult(success=True)
        >>> result = manager.execute_with_progress(
        ...     execution, "Converting file..."
        ... )
    """

    def __init__(
        self,
        context: AppContext,
        batch_mode: bool = False,
        cancel_callback: Optional[Callable] = None,
    ):
        """Initialize the progress manager.

        Args:
            context: Application services.
            batch_mode: Whether to operate in batch mode without UI dialogs.
            cancel_callback: Optional callback to execute when cancelled.
        """
        self.context = context
        self.logger = context.logger
        self.text = context.text
        self.batch_mode = batch_mode
        self._progress_window: Optional[ui.ProgressbarDialogWindow] = None
        self._cancelled = False
        self._cancelling = False
        self._cancel_callback = cancel_callback
        self._cancelling_timeout_counter = 0
        self._max_cancelling_timeouts = 50

    def execute_with_progress(
        self,
        execution_func: Callable[[], CommandExecutionResult],
        message: str,
        timeout_callback: Optional[Callable] = None,
        timeout_ms: int = 100,
    ) -> CommandExecutionResult:
        """Execute a function with progress dialog and UI feedback.

        Runs the provided execution function in a background thread while
        showing a progress dialog to the user. Handles cancellation and
        proper cleanup.

        Args:
            execution_func: Function to execute in the background.
            message: Progress message to display in the dialog.
            timeout_callback: Optional progress update callback.
            timeout_ms: Milliseconds between progress updates.

        Returns:
            CommandExecutionResult: Result of the background execution.

        Examples:
            >>> def convert_file():
            ...     # Long-running conversion
            ...     return CommandExecutionResult(success=True)
            >>> result = manager.execute_with_progress(
            ...     convert_file, "Converting video.mp4..."
            ... )
        """
        if self.batch_mode:
            return execution_func()

        self._progress_window = ui.ProgressbarDialogWindow(
            self.context,
            message=message,
            timeout_callback=self._make_progress_callback(timeout_callback),
            timeout_ms=timeout_ms,
        )

        def on_response(dialog, response_id) -> None:
            if response_id in (
                ui.Gtk.ResponseType.CANCEL,
                ui.Gtk.ResponseType.DELETE_EVENT,
            ):
                self._cancelled = True
                self._cancelling = True
                if self._cancel_callback:
                    self._cancel_callback()

                self._handle_cancellation_ui()

        self._progress_window.dialog.connect("response", on_response)

        def on_delete_event(dialog, event) -> bool:
            self._cancelled = True
            self._cancelling = True
            if self._cancel_callback:
                self._cancel_callback()
            self._handle_cancellation_ui()
            return False

        self._progress_window.dialog.connect("delete-event", on_delete_event)
        self._progress_window.progressbar.set_pulse_step(0.1)

        self._execution_result = None
        self._execution_thread = None

        def run_execution() -> None:
            try:
                self._execution_result = execution_func()
            except Exception as e:
                self._execution_result = CommandExecutionResult(
                    success=False,
                    error_message=str(e),
                )
            ui.GLib.idle_add(self._close_progress_window_when_done)

        self._execution_thread = threading.Thread(target=run_execution, daemon=True)
        self._execution_thread.start()

        response = self._progress_window.run()
        self._progress_window.destroy()

        if (
            response in (ui.Gtk.ResponseType.CANCEL, ui.Gtk.ResponseType.DELETE_EVENT)
            or self._cancelled
        ):
            return CommandExecutionResult(
                success=False,
                cancelled=True,
                error_message="Operation cancelled by user",
            )

        return self._execution_result or CommandExecutionResult(success=False)

    def _close_progress_window_when_done(self) -> bool:
        """Close the progress dialog as soon as the background work ends.

        The worker thread queues this on the GTK main loop, so the dialog does
        not wait for the next timer tick. Cancellation keeps its own path.

        Returns:
            bool: False, so GLib removes the idle source.
        """
        if self._progress_window and not self._cancelling and not self._cancelled:
            self._progress_window.dialog.emit("response", ui.Gtk.ResponseType.OK)
        return False

    def _handle_cancellation_ui(self) -> None:
        """Update UI to show cancellation is in progress.

        Changes the cancel button text and disables it to indicate
        that cancellation is being processed.
        """
        if not self._progress_window:
            return

        action_area = self._progress_window.dialog.get_action_area()
        if action_area:
            buttons = action_area.get_children()
            for button in buttons:
                if isinstance(button, ui.Gtk.Button):
                    label = button.get_label()
                    if label == self.text.UI.CANCEL_BUTTON_LABEL:
                        button.set_label(self.text.UI.CANCELLING_BUTTON_LABEL)
                        button.set_sensitive(False)
                        break

        while ui.Gtk.events_pending():
            ui.Gtk.main_iteration()

    def _make_progress_callback(self, user_callback: Optional[Callable]) -> Callable:
        """Create progress callback that handles cancellation and completion checking.

        Returns a callback function that manages progress updates, cancellation
        detection, and dialog lifecycle.

        Args:
            user_callback: Optional user-provided progress callback.

        Returns:
            Callable: Progress callback function for GTK timeout.
        """

        def progress_callback(*args, **kwargs) -> bool:
            if self._cancelling:
                if self._execution_thread and self._execution_thread.is_alive():
                    self._cancelling_timeout_counter += 1

                    if (
                        self._cancelling_timeout_counter
                        >= self._max_cancelling_timeouts
                    ):
                        if self._progress_window:
                            self._progress_window.dialog.emit(
                                "response", ui.Gtk.ResponseType.CANCEL
                            )
                        return False

                    if self._progress_window:
                        self._progress_window.progressbar.pulse()
                    return True
                else:
                    if self._progress_window:
                        self._progress_window.dialog.emit(
                            "response", ui.Gtk.ResponseType.CANCEL
                        )
                    return False

            if self._cancelled:
                return False

            while ui.Gtk.events_pending():
                ui.Gtk.main_iteration()

            if self._execution_thread and self._execution_thread.is_alive():
                if self._progress_window:
                    self._progress_window.progressbar.pulse()
                return True
            elif self._execution_result is not None:
                if self._progress_window:
                    self._progress_window.dialog.emit(
                        "response", ui.Gtk.ResponseType.OK
                    )
                return False

            if user_callback:
                return user_callback(*args, **kwargs)

            if self._progress_window:
                self._progress_window.progressbar.pulse()
            return True

        return progress_callback
