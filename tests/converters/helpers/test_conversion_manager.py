"""Tests for the conversion manager: validation, execution and error handling."""

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, List
from unittest.mock import MagicMock

import pytest
from converters.support import (
    AWKWARD_STEMS,
    ProgressWindowController,
    run_with_deadline,
)

from simplyconvertfile import ui
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers import conversion_manager as manager_module
from simplyconvertfile.converters.helpers.commands import Step, split_steps, tokenize
from simplyconvertfile.converters.helpers.conversion_manager import ConversionManager
from simplyconvertfile.converters.helpers.execution import CommandExecutionResult

InstallTools = Callable[..., Path]


def step(*argv: str) -> Step:
    """Build a step that runs the given program and arguments directly.

    Args:
        *argv: The executable followed by its arguments.

    Returns:
        Step: The step.
    """
    return Step.from_argv(argv)


def chain(command: str) -> List[Step]:
    """Split a command line with ``&&`` into steps.

    Args:
        command: Command line to read.

    Returns:
        List[Step]: One step per chained command.
    """
    return split_steps(tokenize(command))


def manual_install_hint(tool: str, *, context: AppContext) -> str:
    """Return the instructions shown for a tool the package manager does not know.

    Args:
        tool: Executable name.
        context: Application services.

    Returns:
        str: Text produced by the dependency manager for that tool.
    """
    return context.text.UI.MANUAL_INSTALLATION_REQUIRED_MESSAGE.format(dependency=tool)


def missing_tool_error(
    tool: str, install_command: str = "", *, context: AppContext
) -> str:
    """Return the single missing tool message for a tool without package hints.

    Args:
        tool: Executable name.
        install_command: Install instructions; defaults to the manual-install text.
        context: Application services.

    Returns:
        str: Message ``validate_tools`` returns when only that tool is missing.
    """
    return context.text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
        tool=tool,
        install_command=install_command or manual_install_hint(tool, context=context),
    )


@pytest.fixture
def limited_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
) -> InstallTools:
    """Restrict ``PATH`` to a private folder holding only the tools a test installs.

    Everything not installed through the returned function counts as missing, and
    the package manager is pinned to apt so install commands are predictable.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to change the environment.

    Returns:
        InstallTools: Function taking tool names and creating no-op executables.
    """
    tool_dir = tmp_path / "limited-path"
    tool_dir.mkdir()
    monkeypatch.setenv("PATH", str(tool_dir))
    monkeypatch.setattr(context.dependencies, "_detected_manager", "apt")

    def install(*names: str) -> Path:
        for name in names:
            executable = tool_dir / name
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o755)
        return tool_dir

    return install


@pytest.fixture
def missing_tool_dialog(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``MissingToolDialogWindow`` where the manager builds it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="MissingToolDialogWindow")
    monkeypatch.setattr(ui, "MissingToolDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def dangerous_dialog(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``DangerousCommandDialogWindow`` where the manager builds it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class; the user says yes.
    """
    dialog_class = MagicMock(name="DangerousCommandDialogWindow")
    dialog_class.return_value.run.return_value = True
    monkeypatch.setattr(ui, "DangerousCommandDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def immediate_idle_add(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``GLib.idle_add`` run the callback at once in the calling thread.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.
    """
    glib = SimpleNamespace(idle_add=lambda function, *args: function(*args))
    monkeypatch.setattr(ui, "GLib", glib)


@pytest.fixture
def threaded_idle_add(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``GLib.idle_add`` run the callback later in another thread.

    Like the real main loop, the fake runs callbacks on a different thread and
    swallows exceptions raised by them.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.
    """

    def idle_add(function: Callable[..., Any], *args: Any) -> int:
        def run_later() -> None:
            time.sleep(0.05)
            try:
                function(*args)
            except Exception:
                pass

        threading.Thread(target=run_later, daemon=True).start()
        return 1

    monkeypatch.setattr(ui, "GLib", SimpleNamespace(idle_add=idle_add))


@pytest.fixture
def stubbed_runtime(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replace the executor and progress manager classes used by the manager.

    Args:
        monkeypatch: Pytest fixture used to patch the module attributes.

    Returns:
        SimpleNamespace: ``executor_class`` and ``progress_class`` mocks; the
            progress manager returns a successful result.
    """
    executor_class = MagicMock(name="CommandExecutor")
    progress_class = MagicMock(name="ProgressManager")
    progress_class.return_value.execute_with_progress.return_value = (
        CommandExecutionResult(success=True)
    )
    monkeypatch.setattr(manager_module, "CommandExecutor", executor_class)
    monkeypatch.setattr(manager_module, "ProgressManager", progress_class)
    return SimpleNamespace(executor_class=executor_class, progress_class=progress_class)


class TestSetup:
    """Constructor and constants of the manager."""

    def test_defaults(self, context: AppContext) -> None:
        """Interactive mode and no external cancel check by default."""
        manager = ConversionManager(context)

        assert manager.batch_mode is False
        assert manager.external_cancel_check is None

    def test_keeps_the_given_options(self, context: AppContext) -> None:
        """Both constructor arguments are stored."""

        def check() -> bool:
            return False

        manager = ConversionManager(
            context, batch_mode=True, external_cancel_check=check
        )

        assert manager.batch_mode is True
        assert manager.external_cancel_check is check

    def test_uses_the_shared_notification_service(self, context: AppContext) -> None:
        """Notifications go through the module wide service."""
        assert ConversionManager(context).notification is context.notification


class TestValidateTools:
    """Checking that every tool a command needs is installed."""

    def test_nothing_to_validate_is_accepted(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """No step means nothing can be missing."""
        assert ConversionManager(context).validate_tools([]) is None

    def test_installed_tool_is_accepted(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """A tool found on PATH passes."""
        limited_path("mytool")

        assert (
            ConversionManager(context).validate_tools([step("mytool", "a", "b")])
            is None
        )

    def test_bare_tool_name_is_validated(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """A step without arguments is validated like any other."""
        limited_path()

        error = ConversionManager(context).validate_tools([step("mytool")])

        assert error == missing_tool_error("mytool", context=context)

    def test_missing_tool_with_package_hint_returns_the_install_command(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Known tools come with the command of the detected package manager."""
        limited_path()

        error = ConversionManager(context).validate_tools(
            [step("ffmpeg", "-i", "in", "out")]
        )

        assert error == missing_tool_error(
            "ffmpeg", "sudo apt install ffmpeg", context=context
        )

    def test_missing_tool_without_package_hint_returns_the_manual_message(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Unknown tools get the manual installation text."""
        limited_path()

        error = ConversionManager(context).validate_tools([step("mytool", "x")])

        assert error == missing_tool_error(
            "mytool", manual_install_hint("mytool", context=context), context=context
        )

    @pytest.mark.parametrize(
        "steps",
        [
            [Step.parse("mytool a | othertool b")],
            [Step.parse("mytool a > out.txt | othertool b")],
            chain("mytool a && othertool b"),
        ],
        ids=["pipe", "redirect-and-pipe", "chain"],
    )
    def test_every_tool_of_a_shell_step_is_checked(
        self, steps: List[Step], limited_path: InstallTools, context: AppContext
    ) -> None:
        """Tools after pipes and chains are validated too."""
        limited_path("mytool")

        error = ConversionManager(context).validate_tools(steps)

        assert error == missing_tool_error("othertool", context=context)

    def test_shell_step_with_all_tools_installed_is_accepted(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Nothing is reported when every tool exists."""
        limited_path("mytool", "othertool")

        steps = [Step.parse("mytool a | othertool b")]

        assert ConversionManager(context).validate_tools(steps) is None

    def test_every_step_is_checked(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """The program of each step must be installed."""
        limited_path("mytool")

        error = ConversionManager(context).validate_tools(
            [step("mytool", "x"), step("othertool", "y")]
        )

        assert error == missing_tool_error("othertool", context=context)

    @pytest.mark.parametrize("builtin", ["cd", "export", "source", "alias"])
    def test_shell_builtins_are_never_reported_missing(
        self, builtin: str, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Builtins have no executable, so they are skipped."""
        limited_path("mytool")

        manager = ConversionManager(context)

        assert manager.validate_tools([step(builtin, "x")]) is None
        assert manager.validate_tools([step(builtin, "x"), step("mytool")]) is None

    def test_several_missing_tools_are_listed(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """More than one missing tool produces a bullet list."""
        limited_path()

        error = ConversionManager(context).validate_tools(
            [step("alpha", "x"), step("beta", "y"), step("ffmpeg", "z")]
        )

        assert error == (
            "Missing required tools:\n"
            f"• alpha: {manual_install_hint('alpha', context=context)}\n"
            f"• beta: {manual_install_hint('beta', context=context)}\n"
            "• ffmpeg: sudo apt install ffmpeg"
        )

    def test_a_tool_used_by_several_steps_is_reported_once(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """The same missing tool in two steps is one problem, not two."""
        limited_path()

        error = ConversionManager(context).validate_tools(
            [step("alpha", "x"), step("alpha", "y")]
        )

        assert error == missing_tool_error("alpha", context=context)

    def test_quoted_file_name_with_a_pipe_does_not_invent_a_tool(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Text inside quotes is a file name, not another command."""
        limited_path("ffmpeg")
        steps = [Step.parse("ffmpeg -i 'Artist | Title.mp3' 'out.mkv'")]

        assert ConversionManager(context).validate_tools(steps) is None

    def test_plain_step_with_a_pipe_in_its_argument_does_not_invent_a_tool(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """A step is a tool and its arguments, whatever the arguments contain."""
        limited_path("cd")

        error = ConversionManager(context).validate_tools(
            [step("mytool", "/x/Artist | Title")]
        )

        assert error == missing_tool_error("mytool", context=context)

    @pytest.mark.parametrize("stem", ["Artist | Title", "Rock|Pop"])
    def test_file_name_with_a_pipe_checks_only_the_tool(
        self, stem: str, limited_path: InstallTools, context: AppContext
    ) -> None:
        """Only the executable matters when a step has a single argument."""
        limited_path("touch")

        assert (
            ConversionManager(context).validate_tools([step("touch", f"/x/{stem}.txt")])
            is None
        )

    def test_redirect_target_is_not_a_tool(
        self, limited_path: InstallTools, context: AppContext
    ) -> None:
        """``> othertool`` writes a file with that name."""
        limited_path("cat")

        assert (
            ConversionManager(context).validate_tools([Step.parse("cat a > othertool")])
            is None
        )

    def test_format_missing_tool_error_fills_the_template(
        self, context: AppContext
    ) -> None:
        """The helper formats the translated message with both values."""
        message = ConversionManager(context)._format_missing_tool_error(
            "ffmpeg", "sudo apt"
        )

        assert message == context.text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
            tool="ffmpeg", install_command="sudo apt"
        )
        assert "Missing Tool: ffmpeg" in message
        assert "sudo apt" in message


class TestExecuteConversion:
    """Running a conversion command through the executor."""

    def test_successful_command(self, context: AppContext) -> None:
        """A command that exits with zero succeeds."""
        manager = ConversionManager(context, batch_mode=True)

        result = manager.execute_conversion([step("echo", "hi")], "a.png", "JPEG")

        assert result.success is True
        assert result.cancelled is False

    def test_failing_command_returns_the_tool_error(self, context: AppContext) -> None:
        """The error text of the tool is carried in the result."""
        manager = ConversionManager(context, batch_mode=True)
        steps = [step("sh", "-c", "echo bad >&2; exit 2")]

        result = manager.execute_conversion(steps, "a.png", "JPEG")

        assert result.success is False
        assert result.error_message == "bad\n"
        assert result.cancelled is False

    def test_every_step_runs_in_order(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A chain runs from the first step to the last."""
        log = tmp_path / "log.txt"
        steps = [
            Step.parse(f"sh -c 'echo one >> \"$0\"' '{log}'"),
            Step.parse(f"sh -c 'echo two >> \"$0\"' '{log}'"),
        ]

        result = ConversionManager(context, batch_mode=True).execute_conversion(
            steps, "a", "B"
        )

        assert result.success is True
        assert log.read_text() == "one\ntwo\n"

    def test_chain_with_cd_runs_in_the_requested_directory(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A ``cd`` step changes the directory of the steps after it."""
        manager = ConversionManager(context, batch_mode=True)
        steps = [step("cd", str(tmp_path)), step("touch", "made.txt")]

        result = manager.execute_conversion(steps, "a", "B")

        assert result.success is True
        assert (tmp_path / "made.txt").exists()

    def test_shell_step_runs_through_the_shell(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A step with a redirect is run by a shell."""
        marker = tmp_path / "marker.txt"
        manager = ConversionManager(context, batch_mode=True)

        result = manager.execute_conversion(
            [Step.parse(f"echo done > '{marker}'")], "a", "B"
        )

        assert result.success is True
        assert marker.read_text() == "done\n"

    def test_unexpected_exception_becomes_an_error_result(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Nothing escapes ``execute_conversion``."""
        monkeypatch.setattr(
            manager_module,
            "CommandExecutor",
            MagicMock(side_effect=RuntimeError("boom")),
        )

        result = ConversionManager(context, batch_mode=True).execute_conversion(
            [step("echo")], "a", "B"
        )

        assert result.success is False
        assert result.error_message == "Conversion execution failed: boom"
        assert result.cancelled is False

    def test_external_cancel_check_prevents_the_command_from_running(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A cancel request from outside stops the conversion before it starts."""
        marker = tmp_path / "must-not-exist"
        manager = ConversionManager(
            context, batch_mode=True, external_cancel_check=lambda: True
        )

        result = manager.execute_conversion([step("touch", str(marker))], "a", "B")

        assert result.success is False
        assert result.cancelled is True
        assert not marker.exists()

    def test_executor_and_progress_manager_are_configured(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """Both helpers receive the batch flag; the executor gets a cancel check."""
        manager = ConversionManager(context, batch_mode=True)

        manager.execute_conversion([step("echo")], "a", "B")

        executor_kwargs = stubbed_runtime.executor_class.call_args.kwargs
        progress_kwargs = stubbed_runtime.progress_class.call_args.kwargs
        assert executor_kwargs["batch_mode"] is True
        assert callable(executor_kwargs["cancel_check"])
        assert callable(executor_kwargs["dangerous_command_confirm_fn"])
        assert progress_kwargs["batch_mode"] is True
        assert callable(progress_kwargs["cancel_callback"])

    def test_cancel_check_reflects_the_external_callback(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """The executor's check follows the external callback live."""
        external = {"cancelled": False}
        manager = ConversionManager(
            context, external_cancel_check=lambda: external["cancelled"]
        )
        manager.execute_conversion([step("echo")], "a", "B")
        cancel_check = stubbed_runtime.executor_class.call_args.kwargs["cancel_check"]

        assert cancel_check() is False
        external["cancelled"] = True
        assert cancel_check() is True

    def test_progress_cancel_callback_sets_the_internal_flag(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """Cancelling from the dialog cancels the executor and notifies the caller."""
        user_callback = MagicMock()
        manager = ConversionManager(context)
        manager.execute_conversion([step("echo")], "a", "B", user_callback)
        kwargs = stubbed_runtime.executor_class.call_args.kwargs
        cancel_callback = stubbed_runtime.progress_class.call_args.kwargs[
            "cancel_callback"
        ]

        assert kwargs["cancel_check"]() is False
        cancel_callback()

        assert kwargs["cancel_check"]() is True
        user_callback.assert_called_once_with()

    def test_progress_cancel_callback_works_without_a_caller_callback(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """The callback passed to ``execute_conversion`` is optional."""
        ConversionManager(context).execute_conversion([step("echo")], "a", "B")
        cancel_callback = stubbed_runtime.progress_class.call_args.kwargs[
            "cancel_callback"
        ]

        assert cancel_callback() is None

    def test_dangerous_commands_setting_is_read_from_the_settings(
        self,
        stubbed_runtime: SimpleNamespace,
        override_settings: Callable[..., Any],
        context: AppContext,
    ) -> None:
        """The executor is told whether the user allows dangerous commands."""
        manager = ConversionManager(context)
        manager.execute_conversion([step("echo")], "a", "B")
        default_kwargs = stubbed_runtime.executor_class.call_args.kwargs

        override_settings(allow_dangerous_commands=True)
        manager.execute_conversion([step("echo")], "a", "B")
        allowed_kwargs = stubbed_runtime.executor_class.call_args.kwargs

        assert default_kwargs["allow_dangerous_commands"] is False
        assert allowed_kwargs["allow_dangerous_commands"] is True

    def test_progress_message_names_the_file_and_the_format(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """The dialog text shows what is being converted."""
        ConversionManager(context).execute_conversion([step("echo")], "a.png", "JPEG")

        call = (
            stubbed_runtime.progress_class.return_value.execute_with_progress.call_args
        )
        assert call.args[1] == "Converting\na.png to JPEG"
        assert call.kwargs["timeout_ms"] == 100

    def test_execution_function_runs_the_steps_on_the_executor(
        self, stubbed_runtime: SimpleNamespace, context: AppContext
    ) -> None:
        """The function handed to the progress manager runs every step."""
        steps = [step("a"), step("b")]
        ConversionManager(context).execute_conversion(steps, "a", "B")
        execution = stubbed_runtime.progress_class.return_value.execute_with_progress
        execution_function = execution.call_args.args[0]
        executor = stubbed_runtime.executor_class.return_value

        execution_function()

        executor.execute_steps.assert_called_once_with(steps)

    def test_interactive_mode_shows_a_progress_window(
        self, progress_window: ProgressWindowController, context: AppContext
    ) -> None:
        """Outside batch mode the conversion runs behind the progress dialog."""
        result = ConversionManager(context).execute_conversion(
            [step("echo", "hi")], "a.png", "JPEG"
        )

        assert result.success is True
        assert progress_window.window.message == "Converting\na.png to JPEG"
        assert progress_window.window.destroyed is True

    def test_dangerous_command_is_blocked_by_default(self, context: AppContext) -> None:
        """Without the setting a dangerous command fails with the security message."""
        manager = ConversionManager(context, batch_mode=True)

        result = manager.execute_conversion([step("chmod", "--version")], "a", "B")

        assert result.success is False
        assert "Blocked command 'chmod' detected" in result.error_message

    def test_allowed_dangerous_command_runs_after_the_user_confirms(
        self,
        override_settings: Callable[..., Any],
        dangerous_dialog: MagicMock,
        immediate_idle_add: None,
        context: AppContext,
    ) -> None:
        """With the setting on, a confirmed command is executed."""
        override_settings(allow_dangerous_commands=True)
        manager = ConversionManager(context, batch_mode=True)

        result = manager.execute_conversion([step("chmod", "--version")], "a", "B")

        assert result.success is True
        dangerous_dialog.return_value.run.assert_called_once_with()

    def test_allowed_dangerous_command_is_cancelled_when_the_user_declines(
        self,
        override_settings: Callable[..., Any],
        dangerous_dialog: MagicMock,
        immediate_idle_add: None,
        context: AppContext,
    ) -> None:
        """A refusal turns into a cancelled result."""
        override_settings(allow_dangerous_commands=True)
        dangerous_dialog.return_value.run.return_value = False
        manager = ConversionManager(context, batch_mode=True)

        result = manager.execute_conversion([step("chmod", "--version")], "a", "B")

        assert result.success is False
        assert result.cancelled is True


class TestDangerousCommandConfirmation:
    """The thread-safe confirmation callback."""

    def test_confirmed_command_returns_true(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None, context: AppContext
    ) -> None:
        """A yes from the dialog is passed on."""
        confirm = ConversionManager(context)._create_dangerous_command_confirm_fn()

        assert confirm("reason text", "chmod --version") is True

    def test_dialog_receives_the_formatted_message_and_the_command(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None, context: AppContext
    ) -> None:
        """The dialog shows the reason and the command."""
        confirm = ConversionManager(context)._create_dangerous_command_confirm_fn()

        confirm("reason text", "chmod --version")

        dangerous_dialog.assert_called_once_with(
            context,
            message=context.text.Security.DANGEROUS_COMMAND_CONFIRM_MESSAGE.format(
                reason="reason text", command="chmod --version"
            ),
            command="chmod --version",
        )

    def test_rejected_command_returns_false(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None, context: AppContext
    ) -> None:
        """A no from the dialog is passed on."""
        dangerous_dialog.return_value.run.return_value = False
        confirm = ConversionManager(context)._create_dangerous_command_confirm_fn()

        assert confirm("reason text", "chmod --version") is False

    def test_worker_waits_for_the_dialog_thread(
        self, dangerous_dialog: MagicMock, threaded_idle_add: None, context: AppContext
    ) -> None:
        """The callback blocks until the main loop has run the dialog."""
        confirm = ConversionManager(context)._create_dangerous_command_confirm_fn()
        started = time.monotonic()

        outcome = run_with_deadline(lambda: confirm("reason", "command"), seconds=3.0)

        assert outcome.finished
        assert outcome.value is True
        assert time.monotonic() - started >= 0.04

    def test_failing_dialog_does_not_block_the_worker_forever(
        self,
        dangerous_dialog: MagicMock,
        threaded_idle_add: None,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """If the dialog cannot be shown the command must simply not run."""
        log_error = MagicMock(name="error")
        monkeypatch.setattr(context.logger, "error", log_error)
        dangerous_dialog.side_effect = RuntimeError("no display")
        confirm = ConversionManager(context)._create_dangerous_command_confirm_fn()

        outcome = run_with_deadline(lambda: confirm("reason", "command"), seconds=0.6)

        assert outcome.finished, "worker thread is blocked waiting for a dialog"
        assert outcome.value is False
        assert log_error.call_args.args[-1] == "no display"


class TestHandleCancellation:
    """Notification sent when a conversion is cancelled."""

    def test_sends_the_cancellation_notification(
        self, send_notification_mock: MagicMock, context: AppContext
    ) -> None:
        """The user is told which conversion was cancelled."""
        ConversionManager(context).handle_cancellation("PNG")

        send_notification_mock.assert_called_once_with(
            context.text.Notifications.SINGLE_CONVERSION_CANCELLED_TITLE,
            context.text.Notifications.SINGLE_CONVERSION_CANCELLED_MESSAGE.format(
                extension="PNG"
            ),
            "normal",
        )


class TestHandleConversionError:
    """Error notification and message selection."""

    def test_interactive_mode_sends_a_failure_notification(
        self, send_notification_mock: MagicMock, context: AppContext
    ) -> None:
        """Outside batch mode the failure is announced on the desktop."""
        result = CommandExecutionResult(success=False, error_message="bad input")

        message = ConversionManager(context).handle_conversion_error(
            result, "a.png", "JPEG"
        )

        assert message == "bad input"
        send_notification_mock.assert_called_once_with(
            context.text.Notifications.FAILURE_TITLE,
            context.text.Notifications.FAILURE_MESSAGE.format(
                filename="a.png", extension="JPEG"
            ),
            "normal",
        )

    def test_batch_mode_sends_no_notification(
        self, send_notification_mock: MagicMock, context: AppContext
    ) -> None:
        """The batch action reports failures itself."""
        result = CommandExecutionResult(success=False, error_message="bad input")

        message = ConversionManager(context, batch_mode=True).handle_conversion_error(
            result, "a.png", "JPEG", batch_mode=True
        )

        assert message == "bad input"
        send_notification_mock.assert_not_called()

    @pytest.mark.parametrize("error_message", [None, ""], ids=["none", "empty"])
    def test_missing_error_text_gets_a_default_message(
        self, error_message: Any, send_notification_mock: MagicMock, context: AppContext
    ) -> None:
        """An empty message is replaced by a generic one."""
        result = CommandExecutionResult(success=False, error_message=error_message)

        message = ConversionManager(context).handle_conversion_error(
            result, "a.png", "JPEG", batch_mode=True
        )

        assert message == "Conversion failed"


class TestShowMissingToolDialog:
    """Window and notification for uninstalled tools."""

    def test_user_is_notified_and_sees_the_install_command(
        self,
        limited_path: InstallTools,
        missing_tool_dialog: MagicMock,
        send_notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """The window gets the tool, its command and the conversion command."""
        limited_path()

        ConversionManager(context).show_missing_tool_dialog(
            [step("ffmpeg", "-i", "A.mp4", "A.mp3")], "ffmpeg -i A.mp4 A.mp3"
        )

        send_notification_mock.assert_called_once_with(
            context.text.Notifications.MISSING_TOOL_TITLE,
            context.text.Notifications.MISSING_TOOL_MESSAGE.format(tool="ffmpeg"),
            "normal",
        )
        missing_tool_dialog.assert_called_once_with(
            context,
            tools=["ffmpeg"],
            install_command="sudo apt install ffmpeg",
            manual_hints=[],
            details="Conversion command:\nffmpeg -i A.mp4 A.mp3",
        )
        window = missing_tool_dialog.return_value
        window.run.assert_called_once_with()
        window.destroy.assert_called_once_with()

    def test_only_missing_tools_are_named(
        self,
        limited_path: InstallTools,
        missing_tool_dialog: MagicMock,
        context: AppContext,
    ) -> None:
        """Tools with a command and tools without one are told apart."""
        limited_path("7z")

        ConversionManager(context).show_missing_tool_dialog(
            [step("7z"), step("cd", "x"), step("ffmpeg"), step("mytool")], ""
        )

        options = missing_tool_dialog.call_args.kwargs
        assert options["tools"] == ["ffmpeg", "mytool"]
        assert options["install_command"] == "sudo apt install ffmpeg"
        assert options["manual_hints"] == [
            manual_install_hint("mytool", context=context)
        ]

    def test_several_commands_run_one_after_the_other(
        self,
        limited_path: InstallTools,
        missing_tool_dialog: MagicMock,
        context: AppContext,
    ) -> None:
        """A password prompt must not swallow the next pasted line, and a
        package is installed once however many tools it brings."""
        limited_path()

        ConversionManager(context).show_missing_tool_dialog(
            [step("ffmpeg"), step("ffprobe"), step("pandoc")], ""
        )

        assert missing_tool_dialog.call_args.kwargs["install_command"] == (
            "sudo apt install ffmpeg &&\nsudo apt install pandoc"
        )

    def test_translated_messages_do_not_hide_the_tool(
        self,
        limited_path: InstallTools,
        missing_tool_dialog: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """The tool and its command never depend on the language."""
        limited_path()
        monkeypatch.setattr(
            context.text.Errors,
            "MISSING_TOOL_ERROR_DETAILS",
            "Ferramenta: {tool}\nComando: {install_command}",
        )

        ConversionManager(context).show_missing_tool_dialog([step("ffmpeg")], "")

        options = missing_tool_dialog.call_args.kwargs
        assert options["tools"] == ["ffmpeg"]
        assert options["install_command"] == "sudo apt install ffmpeg"


@pytest.mark.parametrize("stem", list(AWKWARD_STEMS.values()), ids=list(AWKWARD_STEMS))
def test_validation_accepts_every_tool_for_awkward_file_names(
    stem: str, limited_path: InstallTools, tmp_path: Path, context: AppContext
) -> None:
    """Whatever the file is called, only the tools themselves are checked."""
    from simplyconvertfile.converters import Converter

    limited_path("convert")
    converter = Converter(context, tmp_path / f"{stem}.png", "JPEG", batch_mode=True)

    error = converter.conversion_manager.validate_tools(converter.steps)

    assert error is None
