"""Tests for command execution, cancellation and progress handling."""

import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, List, Optional
from unittest.mock import MagicMock

import pytest
from converters.support import (
    AWKWARD_STEMS,
    ProgressWindowController,
    run_with_deadline,
)
from testsupport.services import shared_context

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.commands import Step
from simplyconvertfile.converters.helpers.execution import (
    KEPT_END_BYTES,
    KEPT_START_BYTES,
    LEFT_OUT_MARK,
    BoundedOutput,
    CommandExecutionResult,
    CommandExecutor,
    ProgressManager,
    SubprocessResult,
)
from simplyconvertfile.ui import Gtk

LARGE_OUTPUT_SIZE = 300_000
SHORT_COMMAND_SECONDS = "0.2"
LONG_POLL_INTERVAL_SECONDS = 10.0
PROMPT_RETURN_SECONDS = 2.0
WORKER_JOIN_SECONDS = 2.0


@pytest.fixture
def popen_spy(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``subprocess.Popen`` with a spy that fails when it is called.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Spy to assert on; no process can start while it is installed.
    """
    spy = MagicMock(name="Popen", side_effect=AssertionError("no process may start"))
    monkeypatch.setattr(subprocess, "Popen", spy)
    return spy


@pytest.fixture
def cancel_after() -> Iterator[Callable[[float], Callable[[], bool]]]:
    """Provide cancel checks that start returning True after a delay.

    Yields:
        Callable[[float], Callable[[], bool]]: Factory taking the delay in seconds
            and returning the cancel check; pending timers are cancelled at teardown.
    """
    timers: List[threading.Timer] = []

    def create(delay: float) -> Callable[[], bool]:
        flag = threading.Event()
        timer = threading.Timer(delay, flag.set)
        timer.daemon = True
        timer.start()
        timers.append(timer)
        return flag.is_set

    yield create
    for timer in timers:
        timer.cancel()


def failed_result(
    context: AppContext, cancelled: bool = False, command: str = "step"
) -> SubprocessResult:
    """Build the subprocess result a cancelled or failed step returns.

    Args:
        cancelled: Use the cancellation message as the error output.
        command: Command string recorded in the result.

    Returns:
        SubprocessResult: Failed result with return code ``-1``.
    """
    message = (
        context.text.Operations.CANCELLED_BY_USER_MESSAGE if cancelled else "failed"
    )
    return SubprocessResult(returncode=-1, stderr=message, command=command)


def plain(*argv: str) -> Step:
    """Build a step that runs the given program and arguments directly.

    Args:
        *argv: The executable followed by its arguments.

    Returns:
        Step: The step.
    """
    return Step.from_argv(argv)


class TestCommandExecutionResult:
    """Result object returned by every executor entry point."""

    def test_only_success_is_required(self) -> None:
        """Omitted fields get neutral defaults."""
        result = CommandExecutionResult(success=True)

        assert result.success is True
        assert result.error_message is None
        assert result.command is None
        assert result.cancelled is False

    def test_stores_every_field(self) -> None:
        """All constructor arguments are kept as attributes."""
        result = CommandExecutionResult(
            success=False, error_message="boom", command="ls -la", cancelled=True
        )

        assert result.success is False
        assert result.error_message == "boom"
        assert result.command == "ls -la"
        assert result.cancelled is True


GENERIC_FAILURE = "generic failure"


class TestSubprocessResult:
    """Captured outcome of one subprocess."""

    @pytest.mark.parametrize(
        ("return_code", "expected"),
        [(0, True), (1, False), (2, False), (127, False), (255, False), (-9, False)],
        ids=["zero", "one", "two", "not-found", "max", "killed-by-signal"],
    )
    def test_success_means_exit_status_zero(
        self, return_code: int, expected: bool
    ) -> None:
        """Only return code 0 counts as success."""
        assert SubprocessResult(return_code).success is expected

    def test_defaults_are_empty(self) -> None:
        """Output and command default to empty strings."""
        result = SubprocessResult(0)

        assert result.returncode == 0
        assert result.stdout == ""
        assert result.stderr == ""
        assert result.command == ""

    @pytest.mark.parametrize(
        ("stderr", "stdout", "expected"),
        [
            ("err", "out", "err"),
            ("err", "", "err"),
            ("", "out", "out"),
            ("", "", GENERIC_FAILURE),
        ],
        ids=["stderr-wins", "stderr-only", "stdout-fallback", "generic-fallback"],
    )
    def test_error_output_falls_back_from_stderr_to_stdout_to_message(
        self, stderr: str, stdout: str, expected: str
    ) -> None:
        """The most relevant stream is shown, with a generic last resort."""
        result = SubprocessResult(
            1, stdout=stdout, stderr=stderr, failed_message=GENERIC_FAILURE
        )

        assert result.error_output == expected

    def test_executor_gives_its_results_the_translated_generic_message(
        self, context: AppContext
    ) -> None:
        """The last-resort text is the untranslated English message."""
        result = CommandExecutor(context).run_cancellable_command(["false"])

        assert result.failed_message == "Operation failed"


class TestExecutorSetup:
    """Constructor of the executor."""

    def test_defaults(self, context: AppContext) -> None:
        """Without arguments there is no cancel check and batch mode is off."""
        executor = CommandExecutor(context)

        assert executor.cancel_check is None
        assert executor.batch_mode is False

    def test_keeps_the_given_options(self, context: AppContext) -> None:
        """Cancel check and batch flag are stored as given."""

        def never() -> bool:
            return False

        executor = CommandExecutor(context, cancel_check=never, batch_mode=True)

        assert executor.cancel_check is never
        assert executor.batch_mode is True


class TestExecuteSingleStep:
    """Execution of one step with the safety gate and cancellation."""

    def test_no_steps_are_rejected(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """Nothing is started and the result explains why."""
        result = CommandExecutor(context).execute_steps([])

        assert result.success is False
        assert result.error_message == context.text.Operations.EMPTY_COMMAND_MESSAGE
        assert result.command is None
        assert result.cancelled is False
        popen_spy.assert_not_called()

    def test_cancelled_before_start_never_launches_the_process(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """A cancel request seen at the start returns a cancelled result."""
        executor = CommandExecutor(context, cancel_check=lambda: True)

        result = executor.execute_steps([plain("echo", "never")])

        assert result.success is False
        assert result.cancelled is True
        assert result.error_message == "Operation cancelled"
        popen_spy.assert_not_called()

    def test_successful_command_reports_the_command_line(
        self, context: AppContext
    ) -> None:
        """A zero exit status gives success, no message and the command."""
        result = CommandExecutor(context).execute_steps([plain("echo", "hello")])

        assert result.success is True
        assert result.error_message is None
        assert result.command == "echo hello"
        assert result.cancelled is False

    def test_failure_returns_the_captured_stderr(self, context: AppContext) -> None:
        """A non-zero exit status gives failure with the tool's error text."""
        step = plain("sh", "-c", "echo err >&2; exit 3")

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is False
        assert result.error_message == "err\n"
        assert result.command == "sh -c 'echo err >&2; exit 3'"
        assert result.cancelled is False

    def test_failure_without_stderr_falls_back_to_stdout(
        self, context: AppContext
    ) -> None:
        """Tools that report errors on stdout still produce a useful message."""
        step = plain("sh", "-c", "echo only-out; exit 4")

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is False
        assert result.error_message == "only-out\n"

    def test_failure_without_any_output_uses_the_generic_message(
        self, context: AppContext
    ) -> None:
        """A silent failure still yields a non-empty message."""
        result = CommandExecutor(context).execute_steps([plain("false")])

        assert result.success is False
        assert result.error_message == context.text.Operations.FAILED_MESSAGE

    def test_missing_executable_returns_the_os_message(
        self, context: AppContext
    ) -> None:
        """A tool that is not installed becomes a failed result, not an exception."""
        name = "scf-definitely-missing-tool"

        result = CommandExecutor(context).execute_steps([plain(name)])

        assert result.success is False
        assert name in result.error_message
        assert "No such file or directory" in result.error_message
        assert result.command == name

    def test_non_executable_file_returns_the_permission_error(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Permission problems are reported in the result message."""
        script = tmp_path / "not-executable.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o644)

        result = CommandExecutor(context).execute_steps([plain(str(script))])

        assert result.success is False
        assert "Permission denied" in result.error_message

    def test_redirect_step_runs_through_the_shell(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A step with a redirect gets a shell."""
        marker = tmp_path / "marker.txt"
        step = Step.parse(f"echo done > {shlex.quote(str(marker))}")

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is True
        assert result.command == step.command_line
        assert marker.read_text() == "done\n"

    def test_pipeline_step_runs_through_the_shell(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Pipes connect the commands of one step."""
        output = tmp_path / "upper.txt"
        step = Step.parse(f"echo abc | tr a-z A-Z > {shlex.quote(str(output))}")

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is True
        assert output.read_text() == "ABC\n"

    def test_file_names_with_shell_characters_stay_one_argument(
        self, tmp_path: Path, pipeline_stem: str, context: AppContext
    ) -> None:
        """Quoting keeps awkward names whole inside a shell step."""
        output = tmp_path / f"{pipeline_stem}.txt"
        step = Step(
            Step.parse("echo hi >").tokens + Step.from_argv([str(output)]).tokens
        )

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is True
        assert output.read_text() == "hi\n"

    def test_cancelling_a_running_command_kills_it_quickly(
        self, cancel_after: Callable[[float], Callable[[], bool]], context: AppContext
    ) -> None:
        """A cancel request during execution ends a long-running process early."""
        executor = CommandExecutor(context, cancel_check=cancel_after(0.1))
        started = time.monotonic()

        result = executor.execute_steps([plain("sleep", "10")])

        assert time.monotonic() - started < 2.0
        assert result.success is False
        assert result.cancelled is True
        assert result.error_message == context.text.Operations.CANCELLED_BY_USER_MESSAGE
        assert result.command == "sleep 10"

    @pytest.mark.parametrize(
        "launcher", ["wrapper-script", "shell-string", "shell-chain"]
    )
    def test_cancelling_also_stops_the_children_of_the_command(
        self,
        launcher: str,
        tmp_path: Path,
        fake_bin: Callable[[str, str], Path],
        cancel_after: Callable[[float], Callable[[], bool]],
        context: AppContext,
    ) -> None:
        """Processes started by a wrapper or shell must not outlive a cancel."""
        marker = tmp_path / "late-marker"
        quoted_marker = shlex.quote(str(marker))
        background = f"( sleep 0.5; echo late > {quoted_marker} ) & wait"
        executor = CommandExecutor(context, cancel_check=cancel_after(0.1))

        if launcher == "wrapper-script":
            fake_bin("wrapper", background)
            executor.execute_steps([plain("wrapper")])
        elif launcher == "shell-string":
            executor.execute_steps([plain("sh", "-c", background)])
        else:
            executor.execute_steps(
                [plain("cd", str(tmp_path)), plain("sh", "-c", background)]
            )

        assert not marker.exists()

    def test_large_stderr_output_does_not_deadlock(self, context: AppContext) -> None:
        """A tool that fills the pipe buffer is drained while it runs."""
        code = f"import sys; sys.stderr.write('x' * {LARGE_OUTPUT_SIZE}); sys.exit(2)"
        executor = CommandExecutor(context)

        outcome = run_with_deadline(
            lambda: executor.execute_steps([plain("python3", "-c", code)])
        )

        assert outcome.finished
        assert outcome.value.success is False
        assert len(outcome.value.error_message) == LARGE_OUTPUT_SIZE

    def test_output_that_is_not_valid_utf8_does_not_block_the_tool(
        self, context: AppContext
    ) -> None:
        """Bytes that cannot be decoded must not stop the pipes from being drained."""
        code = (
            "import signal, sys; signal.alarm(3); "
            "sys.stderr.buffer.write(b'caf\\xe9\\n'); sys.stderr.buffer.flush(); "
            f"sys.stderr.buffer.write(b'x' * {LARGE_OUTPUT_SIZE}); "
            "sys.stderr.buffer.flush()"
        )

        outcome = run_with_deadline(
            lambda: CommandExecutor(context).run_cancellable_command(
                ["python3", "-c", code]
            ),
            seconds=2.0,
        )

        assert outcome.finished, "tool blocked on a full pipe after undecodable output"
        assert outcome.value.returncode == 0


class TestRunCancellableCommand:
    """The low-level subprocess runner."""

    def test_cancel_check_true_returns_before_starting(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """The check is consulted before the process is created."""
        result = CommandExecutor(context).run_cancellable_command(
            ["echo", "x"], cancel_check=lambda: True
        )

        assert result.returncode == -1
        assert result.success is False
        assert result.stderr == context.text.Operations.CANCELLED_BY_USER_MESSAGE
        assert result.command == "echo x"
        popen_spy.assert_not_called()

    def test_runs_without_a_cancel_check(self, context: AppContext) -> None:
        """The cancel check is optional."""
        result = CommandExecutor(context).run_cancellable_command(["echo", "hello"])

        assert result.success is True
        assert result.stdout == "hello\n"

    @pytest.mark.parametrize(
        ("command", "shell", "expected"),
        [
            (["echo", "hi"], False, "echo hi"),
            (["echo", "a b", "it's"], False, "echo 'a b' 'it'\"'\"'s'"),
            ("echo hi", True, "echo hi"),
        ],
        ids=["list", "list-with-quoting", "string"],
    )
    def test_command_string_reported_for_each_form(
        self, command: Any, shell: bool, expected: str, context: AppContext
    ) -> None:
        """The recorded command depends on how the command was given."""
        result = CommandExecutor(context).run_cancellable_command(command, shell=shell)

        assert result.success is True
        assert result.command == expected

    def test_stdout_and_stderr_are_captured_separately(
        self, context: AppContext
    ) -> None:
        """Each stream keeps its own text, line order preserved."""
        command = ["sh", "-c", "echo out1; echo err1 >&2; echo out2; echo err2 >&2"]

        result = CommandExecutor(context).run_cancellable_command(command)

        assert result.stdout == "out1\nout2\n"
        assert result.stderr == "err1\nerr2\n"

    def test_both_streams_can_be_flooded_at_once(self, context: AppContext) -> None:
        """Large output on both pipes is captured completely."""
        code = (
            f"import sys; sys.stdout.write('o' * {LARGE_OUTPUT_SIZE}); "
            f"sys.stderr.write('e' * {LARGE_OUTPUT_SIZE})"
        )

        outcome = run_with_deadline(
            lambda: CommandExecutor(context).run_cancellable_command(
                ["python3", "-c", code]
            )
        )

        assert outcome.finished
        assert outcome.value.success is True
        assert len(outcome.value.stdout) == LARGE_OUTPUT_SIZE
        assert len(outcome.value.stderr) == LARGE_OUTPUT_SIZE

    def test_cwd_sets_the_working_directory(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The process starts in the requested directory."""
        result = CommandExecutor(context).run_cancellable_command(["pwd"], cwd=tmp_path)

        assert Path(result.stdout.strip()).resolve() == tmp_path.resolve()

    def test_standard_input_is_closed(self, context: AppContext) -> None:
        """A tool that reads stdin sees end-of-file instead of waiting."""
        outcome = run_with_deadline(
            lambda: CommandExecutor(context).run_cancellable_command(["cat"]),
            seconds=3.0,
        )

        assert outcome.finished
        assert outcome.value.success is True
        assert outcome.value.stdout == ""

    def test_process_killed_by_a_signal_is_a_failure(self, context: AppContext) -> None:
        """A negative return code is reported with the generic message."""
        result = CommandExecutor(context).run_cancellable_command(
            ["sh", "-c", "kill -9 $$"]
        )

        assert result.returncode == -9
        assert result.success is False
        assert result.error_output == context.text.Operations.FAILED_MESSAGE

    def test_popen_failure_becomes_a_failed_result(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Exceptions while starting the process are caught and reported."""
        monkeypatch.setattr(subprocess, "Popen", MagicMock(side_effect=OSError("boom")))

        result = CommandExecutor(context).run_cancellable_command(["echo", "x"])

        assert result.returncode == -1
        assert result.stderr == "boom"
        assert result.command == "echo x"

    def test_cancelling_during_execution_returns_a_cancelled_result(
        self, cancel_after: Callable[[float], Callable[[], bool]], context: AppContext
    ) -> None:
        """The runner kills the process and reports the cancellation message."""
        started = time.monotonic()

        result = CommandExecutor(context).run_cancellable_command(
            ["sleep", "10"], cancel_check=cancel_after(0.1), poll_interval=0.01
        )

        assert time.monotonic() - started < 2.0
        assert result.returncode == -1
        assert result.stderr == context.text.Operations.CANCELLED_BY_USER_MESSAGE
        assert result.command == "sleep 10"

    def test_a_finished_command_does_not_wait_for_the_poll_interval(
        self, context: AppContext
    ) -> None:
        """The runner returns when the process exits, not at the next check."""
        started = time.monotonic()

        result = CommandExecutor(context).run_cancellable_command(
            ["sleep", SHORT_COMMAND_SECONDS],
            cancel_check=lambda: False,
            poll_interval=LONG_POLL_INTERVAL_SECONDS,
        )

        assert result.success is True
        assert time.monotonic() - started < PROMPT_RETURN_SECONDS

    @pytest.fixture
    def without_pidfd(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Behave like a system that cannot watch a process through a file."""
        monkeypatch.setattr(os, "pidfd_open", MagicMock(side_effect=OSError("ENOSYS")))

    @pytest.mark.usefixtures("without_pidfd")
    def test_a_command_is_awaited_without_pidfd(self, context: AppContext) -> None:
        """Older kernels still run a command to its end."""
        result = CommandExecutor(context).run_cancellable_command(
            ["sh", "-c", f"sleep {SHORT_COMMAND_SECONDS}; echo A"],
            cancel_check=lambda: False,
        )

        assert result.success is True
        assert result.stdout == "A\n"

    @pytest.mark.usefixtures("without_pidfd")
    def test_a_command_is_cancelled_without_pidfd(
        self, cancel_after: Callable[[float], Callable[[], bool]], context: AppContext
    ) -> None:
        """Older kernels still stop a command."""
        started = time.monotonic()

        result = CommandExecutor(context).run_cancellable_command(
            ["sleep", "10"], cancel_check=cancel_after(0.1)
        )

        assert time.monotonic() - started < PROMPT_RETURN_SECONDS
        assert result.stderr == context.text.Operations.CANCELLED_BY_USER_MESSAGE

    def test_waiting_leaves_no_file_open(self, context: AppContext) -> None:
        """A long batch does not run out of file descriptors."""
        watched: List[int] = []
        real_open = os.pidfd_open

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                os,
                "pidfd_open",
                lambda pid: watched.append(real_open(pid)) or watched[-1],
            )
            CommandExecutor(context).run_cancellable_command(["true"])

        assert len(watched) == 1
        with pytest.raises(OSError):
            os.fstat(watched[0])


class TestBoundedOutput:
    """The captured output keeps its start and end."""

    def test_short_output_is_kept_whole(self) -> None:
        """Nothing is marked as left out."""
        output = BoundedOutput()

        output.add(b"A\n")
        output.add(b"B\n")

        assert output.text == "A\nB\n"

    def test_long_output_keeps_its_start_and_end(self) -> None:
        """The first error and the last lines survive a flood in between."""
        output = BoundedOutput()

        output.add(b"first error\n")
        for _ in range(100):
            output.add(b"x" * KEPT_START_BYTES)
        output.add(b"last line\n")

        assert output.text.startswith("first error\n")
        assert output.text.endswith("last line\n")
        assert output.text.count(LEFT_OUT_MARK) == 1
        kept_bytes = KEPT_START_BYTES + 2 * KEPT_END_BYTES + len(LEFT_OUT_MARK)
        assert len(output.text) <= kept_bytes

    def test_output_split_at_the_limit_stays_whole(self) -> None:
        """A character that spans both kept parts is not damaged."""
        output = BoundedOutput()

        output.add(b"x" * (KEPT_START_BYTES - 1) + "é".encode())

        assert output.text == "x" * (KEPT_START_BYTES - 1) + "é"

    def test_every_kind_of_line_end_becomes_a_newline(self) -> None:
        """Progress lines that end in a carriage return are separate lines."""
        output = BoundedOutput()

        output.add(b"A\rB\r")
        output.add(b"\nC\n")

        assert output.text == "A\nB\nC\n"


class TestCancellationState:
    """The latch behind ``_is_cancelled``."""

    def test_without_a_check_nothing_is_cancelled(self, context: AppContext) -> None:
        """No callback means no cancellation."""
        executor = CommandExecutor(context)

        assert executor._is_cancelled() is False
        assert executor._is_cancelled() is False

    def test_a_false_check_is_asked_every_time(self, context: AppContext) -> None:
        """While the callback says False it keeps being consulted."""
        check = MagicMock(return_value=False)
        executor = CommandExecutor(context, cancel_check=check)

        assert executor._is_cancelled() is False
        assert executor._is_cancelled() is False
        assert check.call_count == 2

    def test_cancellation_is_remembered(self, context: AppContext) -> None:
        """Once True, the answer stays True and the callback is not asked again."""
        check = MagicMock(side_effect=[False, True, False, False])
        executor = CommandExecutor(context, cancel_check=check)

        assert executor._is_cancelled() is False
        assert executor._is_cancelled() is True
        assert executor._is_cancelled() is True
        assert executor._is_cancelled() is True
        assert check.call_count == 2

    def test_internal_flag_wins_over_the_callback(self, context: AppContext) -> None:
        """An already cancelled executor does not consult the callback."""
        check = MagicMock(return_value=False)
        executor = CommandExecutor(context, cancel_check=check)
        executor._cancelled = True

        assert executor._is_cancelled() is True
        check.assert_not_called()


class TestExecuteSeveralSteps:
    """Sequential execution of several steps."""

    def test_every_step_runs_in_order(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Each step is a separate process."""
        first = tmp_path / "first"
        second = tmp_path / "second"

        result = CommandExecutor(context).execute_steps(
            [plain("touch", str(first)), plain("cp", str(first), str(second))]
        )

        assert result.success is True
        assert result.error_message is None
        assert result.command == shlex.join(["cp", str(first), str(second)])
        assert second.exists()

    def test_progress_callback_is_called_before_each_step(
        self, context: AppContext
    ) -> None:
        """The callback receives the zero-based index, the total and a label."""
        callback = MagicMock()

        CommandExecutor(context).execute_steps(
            [plain("true"), plain("true")], progress_callback=callback
        )

        assert callback.call_args_list == [
            ((0, 2, "Step 1/2"),),
            ((1, 2, "Step 2/2"),),
        ]

    def test_chain_stops_at_the_first_failing_step(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Later steps are not started and the message names the failing step."""
        marker = tmp_path / "must-not-exist"

        result = CommandExecutor(context).execute_steps(
            [plain("true"), plain("false"), plain("touch", str(marker))]
        )

        assert result.success is False
        assert result.command == "false"
        assert result.error_message == (
            context.text.Operations.CHAINED_COMMAND_STEP_FAILED_MESSAGE.format(
                step=2,
                total=3,
                error=context.text.Operations.FAILED_MESSAGE,
                command="false",
            )
        )
        assert not marker.exists()

    def test_failing_step_message_includes_the_tool_error(
        self, context: AppContext
    ) -> None:
        """The error text of the step is part of the message."""
        failing = plain("sh", "-c", "echo broken >&2; exit 5")

        result = CommandExecutor(context).execute_steps([plain("true"), failing])

        assert "Step 2/2 failed." in result.error_message
        assert "Error: broken" in result.error_message
        assert "Command: sh -c 'echo broken >&2; exit 5'" in result.error_message
        assert result.tool_output == "broken\n"

    @pytest.mark.parametrize(
        ("previous_step", "previous_output"),
        [
            (
                plain("sh", "-c", "echo conversion exploded >&2"),
                "conversion exploded\n",
            ),
            (plain("echo", "hello"), "hello\n"),
            (plain("true"), shared_context().text.Operations.FAILED_MESSAGE),
        ],
        ids=["stderr", "stdout", "no-output"],
    )
    def test_failed_validation_step_reports_the_previous_step_output(
        self,
        tmp_path: Path,
        previous_step: Step,
        previous_output: str,
        context: AppContext,
    ) -> None:
        """A failing ``test -f`` after another step blames the previous step."""
        missing = tmp_path / "output.pdf"

        result = CommandExecutor(context).execute_steps(
            [previous_step, plain("test", "-f", str(missing))]
        )

        assert result.success is False
        assert result.error_message == (
            context.text.Operations.FILE_VALIDATION_FAILED_MESSAGE.format(
                file=str(missing), previous_error=previous_output
            )
        )
        assert result.tool_output == previous_output

    def test_validation_step_as_first_step_is_an_ordinary_failure(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Without a previous step there is nobody to blame."""
        missing = tmp_path / "output.pdf"

        result = CommandExecutor(context).execute_steps(
            [plain("test", "-f", str(missing)), plain("true")]
        )

        assert result.error_message.startswith("Step 1/2 failed.")

    def test_failing_directory_check_is_an_ordinary_failure(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Only ``test -f`` gets the file validation message."""
        result = CommandExecutor(context).execute_steps(
            [plain("true"), plain("test", "-d", str(tmp_path / "missing"))]
        )

        assert result.error_message.startswith("Step 2/2 failed.")

    def test_passing_validation_step_lets_the_chain_continue(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """An existing file satisfies ``test -f``."""
        made = tmp_path / "made"

        result = CommandExecutor(context).execute_steps(
            [plain("touch", str(made)), plain("test", "-f", str(made))]
        )

        assert result.success is True

    def test_cd_changes_the_directory_of_the_following_steps(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The directory change applies to the steps that follow it."""
        workdir = tmp_path / "work"
        workdir.mkdir()

        result = CommandExecutor(context).execute_steps(
            [plain("cd", str(workdir)), plain("touch", "created.txt")]
        )

        assert result.success is True
        assert (workdir / "created.txt").exists()
        assert result.command == "touch created.txt"

    def test_cd_does_not_start_a_process(
        self, tmp_path: Path, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """A directory change is made by the executor itself."""
        result = CommandExecutor(context).execute_steps([plain("cd", str(tmp_path))])

        assert result.success is True
        popen_spy.assert_not_called()

    def test_cd_steps_stack_relative_directories(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A relative ``cd`` starts where the last one ended."""
        (tmp_path / "outer" / "inner").mkdir(parents=True)

        result = CommandExecutor(context).execute_steps(
            [
                plain("cd", str(tmp_path)),
                plain("cd", "outer"),
                plain("cd", "inner"),
                plain("touch", "made.txt"),
            ]
        )

        assert result.success is True
        assert (tmp_path / "outer" / "inner" / "made.txt").exists()

    def test_cd_with_a_name_that_needs_quoting(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Awkward folder names are not interpreted."""
        workdir = tmp_path / "it's a (dir) & $HOME"
        workdir.mkdir()

        result = CommandExecutor(context).execute_steps(
            [plain("cd", str(workdir)), plain("touch", "made.txt")]
        )

        assert result.success is True
        assert (workdir / "made.txt").exists()

    def test_cd_into_a_missing_directory_fails_the_chain(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The steps after a failed ``cd`` never run."""
        missing = tmp_path / "missing-dir"
        marker = tmp_path / "must-not-exist"

        result = CommandExecutor(context).execute_steps(
            [plain("cd", str(missing)), plain("touch", str(marker))]
        )

        assert result.success is False
        assert str(missing) in result.error_message
        assert "No such file or directory" in result.error_message
        assert not marker.exists()

    def test_shell_steps_run_in_the_changed_directory(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A pipeline after ``cd`` sees the new directory."""
        result = CommandExecutor(context).execute_steps(
            [plain("cd", str(tmp_path)), Step.parse("echo piped | cat > out.txt")]
        )

        assert result.success is True
        assert (tmp_path / "out.txt").read_text() == "piped\n"

    def test_a_builtin_runs_the_whole_chain_as_one_shell_script(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """``export`` only lives inside one shell, so the chain shares it."""
        marker = tmp_path / "marker.txt"

        result = CommandExecutor(context).execute_steps(
            [
                plain("export", "SCF_MARK=value"),
                plain("sh", "-c", 'echo "$SCF_MARK" > "$0"', str(marker)),
            ]
        )

        assert result.success is True
        assert marker.read_text() == "value\n"
        assert result.command.startswith("export SCF_MARK=value && sh -c ")

    def test_script_chain_stops_at_the_first_failure(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Steps after the failing one never run."""
        marker = tmp_path / "must-not-exist"

        result = CommandExecutor(context).execute_steps(
            [
                plain("export", "A=1"),
                plain("false"),
                plain("touch", str(marker)),
            ]
        )

        assert result.success is False
        assert result.error_message == context.text.Operations.FAILED_MESSAGE
        assert result.cancelled is False
        assert not marker.exists()

    def test_script_chain_reports_a_cancellation(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """The cancelled flag of the executor is copied to the result."""
        executor = CommandExecutor(context)

        def fake_run(command: Any, **options: Any) -> SubprocessResult:
            executor._cancelled = True
            return failed_result(cancelled=True, context=context)

        monkeypatch.setattr(executor, "run_cancellable_command", fake_run)

        result = executor.execute_steps([plain("export", "A=1"), plain("true")])

        assert result.success is False
        assert result.cancelled is True

    def test_cancellation_between_steps_stops_the_chain(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """A cancel request noticed between steps skips the remaining steps."""
        executor = CommandExecutor(context)
        started: List[Any] = []

        def fake_run(command: Any, **options: Any) -> SubprocessResult:
            started.append(command)
            executor._cancelled = True
            return SubprocessResult(returncode=0, command=" ".join(command))

        monkeypatch.setattr(executor, "run_cancellable_command", fake_run)

        result = executor.execute_steps([plain("true"), plain("true"), plain("true")])

        assert started == [["true"]]
        assert result.cancelled is True
        assert result.error_message == "Operation cancelled"

    def test_cancelling_a_running_step_is_reported_as_a_cancellation(
        self, cancel_after: Callable[[float], Callable[[], bool]], context: AppContext
    ) -> None:
        """Cancelling in the middle of a step must not look like a step failure."""
        executor = CommandExecutor(context, cancel_check=cancel_after(0.1))

        result = executor.execute_steps([plain("sleep", "10"), plain("true")])

        assert result.success is False
        assert result.cancelled is True

    @pytest.mark.parametrize(
        "stem", list(AWKWARD_STEMS.values()), ids=list(AWKWARD_STEMS)
    )
    def test_awkward_file_name_stays_one_argument(
        self,
        stem: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """Ordinary file names must not change how a step is executed."""
        path = str(tmp_path / f"{stem}.txt")
        calls: List[Any] = []

        def record(
            command: Any, shell: bool = False, **options: Any
        ) -> SubprocessResult:
            calls.append((command, shell))
            return SubprocessResult(returncode=0, command="recorded")

        executor = CommandExecutor(context)
        monkeypatch.setattr(executor, "run_cancellable_command", record)

        result = executor.execute_steps([plain("touch", path), plain("true")])

        assert result.success is True
        assert calls == [(["touch", path], False), (["true"], False)]

    def test_each_step_runs_in_its_own_directory_state(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Steps before a ``cd`` run where the converter was started."""
        recorded: List[Any] = []

        def record(command: Any, **options: Any) -> SubprocessResult:
            recorded.append(options.get("cwd"))
            return SubprocessResult(returncode=0, command="recorded")

        executor = CommandExecutor(context)
        monkeypatch.setattr(executor, "run_cancellable_command", record)

        executor.execute_steps(
            [plain("true"), plain("cd", str(tmp_path)), plain("true")]
        )

        assert recorded == [None, tmp_path]


class TestCommandSafety:
    """The dangerous command gate in front of every execution."""

    @pytest.mark.parametrize(
        "step",
        [
            Step.parse("ffmpeg -i in.mp4 out.mp3"),
            Step.from_argv(["convert", "in.png", "out.jpg"]),
            Step.parse("tar -cf - . | lzma -c > out.tar.lzma"),
            Step.parse("cd /tmp"),
        ],
        ids=["parsed", "argv", "pipeline", "cd"],
    )
    def test_safe_steps_pass(self, step: Step, context: AppContext) -> None:
        """Ordinary conversion commands are not blocked."""
        assert CommandExecutor(context)._check_step_safety(step) is None

    @pytest.mark.parametrize(
        "executable",
        [
            "sudo",
            "rm",
            "dd",
            "curl",
            "wget",
            "chmod",
            "chown",
            "systemctl",
            "ssh",
            "rsync",
            "eval",
        ],
    )
    def test_dangerous_executables_are_blocked_without_starting_a_process(
        self, executable: str, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """Blocked commands fail immediately with the security message."""
        result = CommandExecutor(context).execute_steps(
            [plain(executable, "--version")]
        )

        assert result.success is False
        assert result.cancelled is False
        assert result.command == f"{executable} --version"
        assert f"Blocked command '{executable}' detected" in result.error_message
        popen_spy.assert_not_called()

    def test_block_message_has_reason_and_command(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """The message names the category and shows the full command."""
        result = CommandExecutor(context).execute_steps([plain("chmod", "--version")])

        assert (
            result.error_message
            == context.text.Security.DANGEROUS_COMMAND_BLOCKED_MESSAGE.format(
                reason="Blocked command 'chmod' detected (permission change)",
                command="chmod --version",
            )
        )

    def test_blocked_shell_step_is_not_started(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """The gate also covers the later stages of a pipeline."""
        step = Step.parse("echo safe | chmod --version")

        result = CommandExecutor(context).execute_steps([step])

        assert result.success is False
        assert "chmod" in result.error_message
        popen_spy.assert_not_called()

    def test_dangerous_word_in_an_argument_is_not_blocked(
        self, context: AppContext
    ) -> None:
        """Only the executable is judged, so a file called ``rm`` is fine."""
        step = plain("echo", "rm", "&&", "sudo")

        assert CommandExecutor(context).execute_steps([step]).success is True

    def test_confirmed_command_is_executed(self, context: AppContext) -> None:
        """With the setting on and a yes from the user the command runs."""
        confirm = MagicMock(return_value=True)
        executor = CommandExecutor(
            context, allow_dangerous_commands=True, dangerous_command_confirm_fn=confirm
        )

        result = executor.execute_steps([plain("chmod", "--version")])

        assert result.success is True
        confirm.assert_called_once_with(
            "Blocked command 'chmod' detected (permission change)", "chmod --version"
        )

    def test_rejected_command_is_cancelled_and_not_started(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """A no from the user returns a cancelled result with the block message."""
        confirm = MagicMock(return_value=False)
        executor = CommandExecutor(
            context, allow_dangerous_commands=True, dangerous_command_confirm_fn=confirm
        )

        result = executor.execute_steps([plain("chmod", "--version")])

        assert result.success is False
        assert result.cancelled is True
        assert "Blocked command 'chmod' detected" in result.error_message
        assert result.command == "chmod --version"
        popen_spy.assert_not_called()

    def test_without_a_confirm_callback_the_command_proceeds(
        self, context: AppContext
    ) -> None:
        """Allowing dangerous commands without a callback skips the question."""
        executor = CommandExecutor(context, allow_dangerous_commands=True)

        result = executor.execute_steps([plain("chmod", "--version")])

        assert result.success is True

    def test_confirm_callback_is_ignored_when_not_allowed(
        self, popen_spy: MagicMock, context: AppContext
    ) -> None:
        """The callback is only used when dangerous commands are allowed."""
        confirm = MagicMock(return_value=True)
        executor = CommandExecutor(context, dangerous_command_confirm_fn=confirm)

        result = executor.execute_steps([plain("chmod", "--version")])

        assert result.success is False
        confirm.assert_not_called()

    def test_every_step_is_checked_before_running_any(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A blocked later step must not leave earlier steps executed."""
        marker = tmp_path / "must-not-exist"

        result = CommandExecutor(context).execute_steps(
            [plain("touch", str(marker)), plain("chmod", "--version")]
        )

        assert result.success is False
        assert "Blocked command 'chmod' detected" in result.error_message
        assert not marker.exists()

    def test_script_chain_checks_every_step_before_running(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The one-shell variant is checked before the shell starts."""
        marker = tmp_path / "must-not-exist"

        result = CommandExecutor(context).execute_steps(
            [
                plain("export", "A=1"),
                plain("touch", str(marker)),
                plain("chmod", "--version"),
            ]
        )

        assert result.success is False
        assert "Blocked command 'chmod' detected" in result.error_message
        assert not marker.exists()

    def test_it_asks_once_per_dangerous_step(self, context: AppContext) -> None:
        """Every dangerous step gets its own confirmation."""
        confirm = MagicMock(return_value=True)
        executor = CommandExecutor(
            context, allow_dangerous_commands=True, dangerous_command_confirm_fn=confirm
        )

        result = executor.execute_steps(
            [
                plain("chmod", "--version"),
                plain("true"),
                plain("chown", "--version"),
            ]
        )

        assert result.success is True
        assert [call.args[1] for call in confirm.call_args_list] == [
            "chmod --version",
            "chown --version",
        ]

    def test_script_chain_asks_once_per_dangerous_step(
        self, context: AppContext
    ) -> None:
        """The one-shell variant shows only the dangerous step in the question."""
        confirm = MagicMock(return_value=True)
        executor = CommandExecutor(
            context, allow_dangerous_commands=True, dangerous_command_confirm_fn=confirm
        )

        result = executor.execute_steps(
            [plain("export", "A=1"), plain("chmod", "--version")]
        )

        assert result.success is True
        confirm.assert_called_once()
        assert confirm.call_args.args[1] == "chmod --version"

    def test_rejected_step_stops_everything(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Declining one step cancels the chain before any step starts."""
        marker = tmp_path / "must-not-exist"
        executor = CommandExecutor(
            context,
            allow_dangerous_commands=True,
            dangerous_command_confirm_fn=MagicMock(return_value=False),
        )

        result = executor.execute_steps(
            [plain("touch", str(marker)), plain("chmod", "--version")]
        )

        assert result.cancelled is True
        assert not marker.exists()


class TestProgressManagerSetup:
    """Initial state of the progress manager."""

    def test_defaults(self, context: AppContext) -> None:
        """No window, no cancellation and a limit of fifty cancelling ticks."""
        manager = ProgressManager(context)

        assert manager.batch_mode is False
        assert manager._progress_window is None
        assert manager._cancelled is False
        assert manager._cancelling is False
        assert manager._cancelling_timeout_counter == 0
        assert manager._max_cancelling_timeouts == 50


class TestExecuteWithProgress:
    """Running a function behind a progress dialog."""

    def test_batch_mode_runs_the_function_without_a_window(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """No dialog is built and the function's own result is returned."""
        expected = CommandExecutionResult(success=True, command="direct")
        manager = ProgressManager(context, batch_mode=True)

        result = manager.execute_with_progress(lambda: expected, "message")

        assert result is expected
        assert progress_window.windows == []

    def test_interactive_success_returns_the_worker_result(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The window is pulsed while the worker runs and destroyed afterwards."""
        release = threading.Event()
        expected = CommandExecutionResult(success=True, command="done")

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return expected

        def on_tick(window: Any, tick: int) -> None:
            if tick == 2:
                release.set()

        progress_window.on_tick = on_tick

        result = ProgressManager(context).execute_with_progress(
            execution, "Converting a.png"
        )

        window = progress_window.window
        assert result is expected
        assert window.message == "Converting a.png"
        assert window.timeout_ms == 100
        assert window.destroyed is True
        window.progressbar.set_pulse_step.assert_called_once_with(0.1)
        assert window.progressbar.pulse.called
        window.dialog.emit.assert_called_with("response", Gtk.ResponseType.OK)

    def test_window_closes_when_the_worker_ends_without_waiting_for_a_tick(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The worker queues the close, so no timer tick has to notice the end."""
        manager = ProgressManager(context)
        expected = CommandExecutionResult(success=True, command="done")

        def wait_for_the_worker(window: Any, tick: int) -> None:
            manager._execution_thread.join(WORKER_JOIN_SECONDS)

        progress_window.on_tick = wait_for_the_worker

        result = manager.execute_with_progress(lambda: expected, "m")

        window = progress_window.window
        assert result is expected
        assert window.response == Gtk.ResponseType.OK
        assert window.ticks == 1
        window.progressbar.pulse.assert_not_called()

    def test_closing_after_the_work_emits_ok_once_and_removes_the_source(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The idle callback answers False so GLib does not call it again."""
        manager = ProgressManager(context)
        manager._progress_window = progress_window.create(context, "m", None, 100)

        assert manager._close_progress_window_when_done() is False

        manager._progress_window.dialog.emit.assert_called_once_with(
            "response", Gtk.ResponseType.OK
        )

    @pytest.mark.parametrize("flag", ["_cancelling", "_cancelled"])
    def test_closing_after_the_work_leaves_a_cancellation_to_its_own_path(
        self, progress_window: ProgressWindowController, flag: str, context: AppContext
    ) -> None:
        """A cancelled run is closed by the cancel logic, not reported as done."""
        manager = ProgressManager(context)
        manager._progress_window = progress_window.create(context, "m", None, 100)
        setattr(manager, flag, True)

        assert manager._close_progress_window_when_done() is False

        manager._progress_window.dialog.emit.assert_not_called()

    def test_timeout_is_forwarded_to_the_window(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The refresh interval comes from the caller."""
        ProgressManager(context).execute_with_progress(
            lambda: CommandExecutionResult(success=True), "m", timeout_ms=250
        )

        assert progress_window.window.timeout_ms == 250

    def test_failed_worker_result_is_passed_through(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """A failing result is not turned into anything else."""
        expected = CommandExecutionResult(success=False, error_message="nope")

        result = ProgressManager(context).execute_with_progress(lambda: expected, "m")

        assert result is expected

    def test_exception_in_the_worker_becomes_an_error_result(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The worker thread never lets an exception escape silently."""

        def execution() -> CommandExecutionResult:
            raise RuntimeError("worker blew up")

        result = ProgressManager(context).execute_with_progress(execution, "m")

        assert result.success is False
        assert result.error_message == "worker blew up"
        assert result.cancelled is False

    @pytest.mark.parametrize(
        ("signal_name", "argument"),
        [
            ("response", Gtk.ResponseType.CANCEL),
            ("response", Gtk.ResponseType.DELETE_EVENT),
            ("delete-event", object()),
        ],
        ids=["response-cancel", "response-delete-event", "delete-event-signal"],
    )
    def test_user_cancel_calls_the_callback_and_returns_a_cancelled_result(
        self,
        progress_window: ProgressWindowController,
        signal_name: str,
        argument: Any,
        context: AppContext,
    ) -> None:
        """Cancelling through any dialog signal ends with a cancelled result."""
        release = threading.Event()
        cancel_callback = MagicMock()

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return CommandExecutionResult(success=True)

        def on_tick(window: Any, tick: int) -> None:
            if tick == 1:
                window.handler(signal_name)(window.dialog, argument)
            if tick == 4:
                release.set()

        progress_window.on_tick = on_tick
        manager = ProgressManager(context, cancel_callback=cancel_callback)

        result = manager.execute_with_progress(execution, "m")

        window = progress_window.window
        assert result.success is False
        assert result.cancelled is True
        assert result.error_message == "Operation cancelled by user"
        cancel_callback.assert_called_once_with()
        window.dialog.emit.assert_called_with("response", Gtk.ResponseType.CANCEL)
        assert window.destroyed is True

    def test_delete_event_handler_lets_the_window_close(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The handler returns False so GTK goes on with closing the dialog."""
        release = threading.Event()
        returned: List[bool] = []

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return CommandExecutionResult(success=True)

        def on_tick(window: Any, tick: int) -> None:
            if tick == 1:
                returned.append(window.handler("delete-event")(window.dialog, None))
            if tick == 3:
                release.set()

        progress_window.on_tick = on_tick

        ProgressManager(context).execute_with_progress(execution, "m")

        assert returned == [False]

    def test_other_responses_do_not_cancel(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """Only Cancel and window-close responses trigger a cancellation."""
        release = threading.Event()
        cancel_callback = MagicMock()
        expected = CommandExecutionResult(success=True)

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return expected

        def on_tick(window: Any, tick: int) -> None:
            if tick == 1:
                window.handler("response")(window.dialog, Gtk.ResponseType.OK)
            if tick == 2:
                release.set()

        progress_window.on_tick = on_tick
        manager = ProgressManager(context, cancel_callback=cancel_callback)

        result = manager.execute_with_progress(execution, "m")

        assert result is expected
        cancel_callback.assert_not_called()

    def test_cancelling_without_a_callback_still_cancels(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """The cancel callback is optional."""
        release = threading.Event()

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return CommandExecutionResult(success=True)

        def on_tick(window: Any, tick: int) -> None:
            if tick == 1:
                window.handler("response")(window.dialog, Gtk.ResponseType.CANCEL)
            if tick == 3:
                release.set()

        progress_window.on_tick = on_tick

        result = ProgressManager(context).execute_with_progress(execution, "m")

        assert result.cancelled is True

    def test_cancel_response_from_run_returns_a_cancelled_result(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """A dialog that returns Cancel from ``run`` ends the call at once."""
        release = threading.Event()
        progress_window.fixed_response = Gtk.ResponseType.CANCEL

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return CommandExecutionResult(success=True)

        try:
            result = ProgressManager(context).execute_with_progress(execution, "m")
        finally:
            release.set()

        assert result.cancelled is True
        assert result.success is False
        assert result.error_message == "Operation cancelled by user"
        assert progress_window.window.destroyed is True

    def test_missing_worker_result_gives_a_generic_failure(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """If the dialog closes before the worker finished there is no result."""
        release = threading.Event()
        progress_window.fixed_response = Gtk.ResponseType.OK

        def execution() -> CommandExecutionResult:
            release.wait(2)
            return CommandExecutionResult(success=True)

        try:
            result = ProgressManager(context).execute_with_progress(execution, "m")
        finally:
            release.set()

        assert result.success is False
        assert result.error_message is None
        assert result.cancelled is False


def manager_with_state(
    thread_alive: Optional[bool],
    context: AppContext,
    result: Optional[CommandExecutionResult] = None,
    with_window: bool = True,
) -> ProgressManager:
    """Build a manager in a given state so the callback can be called directly.

    Args:
        thread_alive: Whether the worker thread is running; ``None`` for no thread.
        result: Result the worker has stored, if any.
        with_window: Attach a mock progress window.

    Returns:
        ProgressManager: Manager ready for ``_make_progress_callback``.
    """
    manager = ProgressManager(context)
    if thread_alive is None:
        manager._execution_thread = None
    else:
        manager._execution_thread = MagicMock()
        manager._execution_thread.is_alive.return_value = thread_alive
    manager._execution_result = result
    manager._progress_window = MagicMock() if with_window else None
    return manager


class TestProgressCallback:
    """Every branch of the callback GLib calls on a timer."""

    def test_running_worker_pulses_the_bar(self, context: AppContext) -> None:
        """While the worker runs the dialog stays open."""
        manager = manager_with_state(thread_alive=True, context=context)

        keep_going = manager._make_progress_callback(None)(None, None)

        assert keep_going is True
        manager._progress_window.progressbar.pulse.assert_called_once_with()

    def test_running_worker_without_a_window_keeps_going(
        self, context: AppContext
    ) -> None:
        """A missing window is tolerated."""
        manager = manager_with_state(
            thread_alive=True, with_window=False, context=context
        )

        assert manager._make_progress_callback(None)(None, None) is True

    def test_finished_worker_emits_ok_and_stops(self, context: AppContext) -> None:
        """When a result is available the dialog is told to close."""
        manager = manager_with_state(
            thread_alive=False,
            result=CommandExecutionResult(success=True),
            context=context,
        )

        keep_going = manager._make_progress_callback(None)(None, None)

        assert keep_going is False
        manager._progress_window.dialog.emit.assert_called_once_with(
            "response", Gtk.ResponseType.OK
        )

    def test_finished_worker_without_a_window_stops(self, context: AppContext) -> None:
        """Nothing is emitted without a window, but the timer still ends."""
        manager = manager_with_state(
            thread_alive=False,
            result=CommandExecutionResult(success=True),
            with_window=False,
            context=context,
        )

        assert manager._make_progress_callback(None)(None, None) is False

    def test_user_callback_decides_when_there_is_no_worker_yet(
        self, context: AppContext
    ) -> None:
        """Before a worker exists the user callback gets the arguments."""
        manager = manager_with_state(thread_alive=None, context=context)
        user_callback = MagicMock(return_value=False)

        keep_going = manager._make_progress_callback(user_callback)("a", key="b")

        assert keep_going is False
        user_callback.assert_called_once_with("a", key="b")

    @pytest.mark.parametrize("with_window", [True, False], ids=["window", "no-window"])
    def test_without_worker_or_user_callback_the_bar_pulses(
        self, with_window: bool, context: AppContext
    ) -> None:
        """The default is to keep the dialog alive."""
        manager = manager_with_state(
            thread_alive=None, with_window=with_window, context=context
        )

        keep_going = manager._make_progress_callback(None)()

        assert keep_going is True
        if with_window:
            manager._progress_window.progressbar.pulse.assert_called_once_with()

    def test_cancelled_flag_stops_the_timer_without_touching_the_window(
        self, context: AppContext
    ) -> None:
        """After a cancel request nothing else is updated."""
        manager = manager_with_state(thread_alive=True, context=context)
        manager._cancelled = True

        assert manager._make_progress_callback(None)(None, None) is False
        manager._progress_window.progressbar.pulse.assert_not_called()

    def test_events_are_pumped_while_pending(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Pending GTK events are processed before the state is inspected."""
        pending = MagicMock(side_effect=[True, True, False])
        iteration = MagicMock()
        monkeypatch.setattr(Gtk, "events_pending", pending)
        monkeypatch.setattr(Gtk, "main_iteration", iteration)
        manager = manager_with_state(thread_alive=True, context=context)

        manager._make_progress_callback(None)(None, None)

        assert iteration.call_count == 2

    @pytest.mark.parametrize("with_window", [True, False], ids=["window", "no-window"])
    def test_cancelling_with_a_running_worker_waits(
        self, with_window: bool, context: AppContext
    ) -> None:
        """While the worker winds down the dialog pulses and the counter grows."""
        manager = manager_with_state(
            thread_alive=True, with_window=with_window, context=context
        )
        manager._cancelling = True

        keep_going = manager._make_progress_callback(None)(None, None)

        assert keep_going is True
        assert manager._cancelling_timeout_counter == 1
        if with_window:
            manager._progress_window.progressbar.pulse.assert_called_once_with()

    @pytest.mark.parametrize("with_window", [True, False], ids=["window", "no-window"])
    def test_cancelling_gives_up_after_the_maximum_number_of_ticks(
        self, with_window: bool, context: AppContext
    ) -> None:
        """A worker that does not stop is abandoned and the dialog is closed."""
        manager = manager_with_state(
            thread_alive=True, with_window=with_window, context=context
        )
        manager._cancelling = True
        manager._max_cancelling_timeouts = 3
        callback = manager._make_progress_callback(None)

        answers = [callback(None, None) for _ in range(3)]

        assert answers == [True, True, False]
        if with_window:
            manager._progress_window.dialog.emit.assert_called_once_with(
                "response", Gtk.ResponseType.CANCEL
            )

    @pytest.mark.parametrize(
        "thread_alive", [False, None], ids=["finished", "no-thread"]
    )
    @pytest.mark.parametrize("with_window", [True, False], ids=["window", "no-window"])
    def test_cancelling_with_a_finished_worker_closes_the_dialog(
        self, thread_alive: Optional[bool], with_window: bool, context: AppContext
    ) -> None:
        """Once the worker is gone the dialog is closed with Cancel."""
        manager = manager_with_state(
            thread_alive, with_window=with_window, context=context
        )
        manager._cancelling = True

        keep_going = manager._make_progress_callback(None)(None, None)

        assert keep_going is False
        if with_window:
            manager._progress_window.dialog.emit.assert_called_once_with(
                "response", Gtk.ResponseType.CANCEL
            )


class TestCancellationUi:
    """Relabelling the Cancel button once cancellation starts."""

    @staticmethod
    def button(label: str) -> Any:
        """Create a fake GTK button with a label.

        Args:
            label: Text the button reports.

        Returns:
            Any: Fake ``Gtk.Button`` whose ``get_label`` returns the label.
        """
        button = Gtk.Button()
        button.get_label = MagicMock(return_value=label)
        return button

    def test_without_a_window_nothing_happens(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """The method returns before touching GTK."""
        pending = MagicMock(return_value=False)
        monkeypatch.setattr(Gtk, "events_pending", pending)
        manager = ProgressManager(context)

        assert manager._handle_cancellation_ui() is None
        pending.assert_not_called()

    def test_cancel_button_is_relabelled_and_disabled(
        self, context: AppContext
    ) -> None:
        """The button shows that cancelling is in progress and cannot be clicked."""
        cancel = self.button(context.text.UI.CANCEL_BUTTON_LABEL)
        manager = ProgressManager(context)
        manager._progress_window = MagicMock()
        action_area = manager._progress_window.dialog.get_action_area.return_value
        action_area.get_children.return_value = [cancel]

        manager._handle_cancellation_ui()

        cancel.set_label.assert_called_once_with(
            context.text.UI.CANCELLING_BUTTON_LABEL
        )
        cancel.set_sensitive.assert_called_once_with(False)

    def test_other_widgets_and_labels_are_left_alone(self, context: AppContext) -> None:
        """Only the first button labelled Cancel is changed."""
        other = self.button("Details")
        first_cancel = self.button(context.text.UI.CANCEL_BUTTON_LABEL)
        second_cancel = self.button(context.text.UI.CANCEL_BUTTON_LABEL)
        manager = ProgressManager(context)
        manager._progress_window = MagicMock()
        action_area = manager._progress_window.dialog.get_action_area.return_value
        action_area.get_children.return_value = [
            MagicMock(name="not-a-button"),
            other,
            first_cancel,
            second_cancel,
        ]

        manager._handle_cancellation_ui()

        other.set_label.assert_not_called()
        first_cancel.set_label.assert_called_once()
        second_cancel.set_label.assert_not_called()

    def test_missing_action_area_is_tolerated(self, context: AppContext) -> None:
        """A dialog without an action area simply has no button to change."""
        manager = ProgressManager(context)
        manager._progress_window = MagicMock()
        manager._progress_window.dialog.get_action_area.return_value = None

        assert manager._handle_cancellation_ui() is None

    def test_pending_events_are_processed(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """The UI is refreshed so the new label becomes visible."""
        pending = MagicMock(side_effect=[True, True, False])
        iteration = MagicMock()
        monkeypatch.setattr(Gtk, "events_pending", pending)
        monkeypatch.setattr(Gtk, "main_iteration", iteration)
        manager = ProgressManager(context)
        manager._progress_window = MagicMock()

        manager._handle_cancellation_ui()

        assert iteration.call_count == 2
