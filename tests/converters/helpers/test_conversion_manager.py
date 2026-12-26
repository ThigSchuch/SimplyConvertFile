"""Tests for the conversion manager: validation, execution and error handling."""

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, List
from unittest.mock import MagicMock

import pytest
from converters.support import AWKWARD_STEMS, ProgressWindowController, run_with_deadline

from simplyconvertfile.converters.helpers import conversion_manager as manager_module
from simplyconvertfile.converters.helpers.conversion_manager import ConversionManager
from simplyconvertfile.converters.helpers.execution import CommandExecutionResult
from simplyconvertfile.utils import dependency_manager, text

InstallTools = Callable[..., Path]


def manual_install_hint(tool: str) -> str:
    """Return the instructions shown for a tool the package manager does not know.

    Args:
        tool: Executable name.

    Returns:
        str: Text produced by the dependency manager for that tool.
    """
    return text.UI.MANUAL_INSTALLATION_REQUIRED_MESSAGE.format(dependency=tool)


def missing_tool_error(tool: str, install_command: str = "") -> str:
    """Return the single missing tool message for a tool without package hints.

    Args:
        tool: Executable name.
        install_command: Install instructions; defaults to the manual-install text.

    Returns:
        str: Message ``validate_tools`` returns when only that tool is missing.
    """
    return text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
        tool=tool, install_command=install_command or manual_install_hint(tool)
    )


@pytest.fixture
def limited_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    monkeypatch.setattr(dependency_manager, "_detected_manager", "apt")

    def install(*names: str) -> Path:
        for name in names:
            executable = tool_dir / name
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o755)
        return tool_dir

    return install


@pytest.fixture
def error_dialog(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``ErrorDialogWindow`` where the manager builds it.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock standing in for the dialog class.
    """
    dialog_class = MagicMock(name="ErrorDialogWindow")
    monkeypatch.setattr(manager_module, "ErrorDialogWindow", dialog_class)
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
    monkeypatch.setattr(manager_module, "DangerousCommandDialogWindow", dialog_class)
    return dialog_class


@pytest.fixture
def immediate_idle_add(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``GLib.idle_add`` run the callback at once in the calling thread.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.
    """
    glib = SimpleNamespace(idle_add=lambda function, *args: function(*args))
    monkeypatch.setattr(manager_module, "GLib", glib)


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

    monkeypatch.setattr(manager_module, "GLib", SimpleNamespace(idle_add=idle_add))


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

    def test_defaults(self) -> None:
        """Interactive mode and no external cancel check by default."""
        manager = ConversionManager()

        assert manager.batch_mode is False
        assert manager.external_cancel_check is None

    def test_keeps_the_given_options(self) -> None:
        """Both constructor arguments are stored."""

        def check() -> bool:
            return False

        manager = ConversionManager(batch_mode=True, external_cancel_check=check)

        assert manager.batch_mode is True
        assert manager.external_cancel_check is check

    def test_uses_the_shared_notification_service(self) -> None:
        """Notifications go through the module wide service."""
        assert ConversionManager().notification is manager_module.notification

    def test_shell_builtins_are_the_documented_set(self) -> None:
        """These names need a shell and are never looked up on ``PATH``."""
        assert ConversionManager.SHELL_BUILTINS == {"cd", "export", "source", "alias"}


class TestValidateTools:
    """Checking that every tool a command needs is installed."""

    def test_nothing_to_validate_is_accepted(self, limited_path: InstallTools) -> None:
        """No command and no chain means nothing can be missing."""
        assert ConversionManager().validate_tools([], []) is None

    def test_installed_tool_is_accepted(self, limited_path: InstallTools) -> None:
        """A tool found on PATH passes."""
        limited_path("mytool")

        assert ConversionManager().validate_tools(["mytool", "a", "b"], []) is None

    def test_single_element_command_checks_its_first_element(
        self, limited_path: InstallTools
    ) -> None:
        """A bare tool name is validated like any other command."""
        limited_path()

        error = ConversionManager().validate_tools(["mytool"], [])

        assert error == missing_tool_error("mytool")

    def test_missing_tool_with_package_hint_returns_the_install_command(
        self, limited_path: InstallTools
    ) -> None:
        """Known tools come with the command of the detected package manager."""
        limited_path()

        error = ConversionManager().validate_tools(["ffmpeg", "-i", "in", "out"], [])

        assert error == missing_tool_error("ffmpeg", "sudo apt install ffmpeg")

    def test_missing_tool_without_package_hint_returns_the_manual_message(
        self, limited_path: InstallTools
    ) -> None:
        """Unknown tools get the manual installation text."""
        limited_path()

        error = ConversionManager().validate_tools(["mytool", "x"], [])

        assert error == missing_tool_error("mytool", manual_install_hint("mytool"))

    @pytest.mark.parametrize(
        "command",
        [
            ["mytool a && othertool b"],
            ["mytool", "mytool a | othertool b"],
        ],
        ids=["single-element-shell-string", "tool-and-shell-string"],
    )
    def test_every_tool_of_a_shell_command_is_checked(
        self, command: List[str], limited_path: InstallTools
    ) -> None:
        """Tools after pipes and chains are validated too."""
        limited_path("mytool")

        error = ConversionManager().validate_tools(command, [])

        assert error == missing_tool_error("othertool")

    @pytest.mark.parametrize(
        "command",
        [
            ["mytool a && othertool b"],
            ["mytool", "mytool a | othertool b"],
        ],
        ids=["single-element-shell-string", "tool-and-shell-string"],
    )
    def test_shell_command_with_all_tools_installed_is_accepted(
        self, command: List[str], limited_path: InstallTools
    ) -> None:
        """Nothing is reported when every tool exists."""
        limited_path("mytool", "othertool")

        assert ConversionManager().validate_tools(command, []) is None

    def test_every_chained_step_is_checked(self, limited_path: InstallTools) -> None:
        """The first element of each step must be installed."""
        limited_path("mytool")

        error = ConversionManager().validate_tools(
            [], [["mytool", "x"], ["othertool", "y"]]
        )

        assert error == missing_tool_error("othertool")

    def test_empty_chained_steps_are_skipped(self, limited_path: InstallTools) -> None:
        """A blank step does not raise and does not count as a tool."""
        limited_path("mytool")

        assert ConversionManager().validate_tools([], [[], ["mytool", "x"], []]) is None

    def test_shell_pair_step_in_a_chain_checks_every_tool(
        self, limited_path: InstallTools
    ) -> None:
        """A ``[tool, shell string]`` step is parsed like a shell command."""
        limited_path("mytool")

        error = ConversionManager().validate_tools(
            [], [["mytool", "mytool a | othertool b"]]
        )

        assert error == missing_tool_error("othertool")

    @pytest.mark.parametrize("builtin", ["cd", "export", "source", "alias"])
    def test_shell_builtins_are_never_reported_missing(
        self, builtin: str, limited_path: InstallTools
    ) -> None:
        """Builtins have no executable, so they are skipped."""
        limited_path("mytool")

        manager = ConversionManager()

        assert manager.validate_tools([builtin, "x"], []) is None
        assert manager.validate_tools([], [[builtin, "x"], ["mytool"]]) is None

    def test_several_missing_tools_are_listed(self, limited_path: InstallTools) -> None:
        """More than one missing tool produces a bullet list."""
        limited_path()

        error = ConversionManager().validate_tools(
            ["alpha", "x"], [["beta", "y"], ["ffmpeg", "z"]]
        )

        assert error == (
            "Missing required tools:\n"
            f"• alpha: {manual_install_hint('alpha')}\n"
            f"• beta: {manual_install_hint('beta')}\n"
            "• ffmpeg: sudo apt install ffmpeg"
        )

    def test_main_command_and_chain_are_both_validated(
        self, limited_path: InstallTools
    ) -> None:
        """A missing tool is found in either place."""
        limited_path("alpha")

        error = ConversionManager().validate_tools(["alpha"], [["beta"]])

        assert error == missing_tool_error("beta")

    def test_a_tool_used_by_several_steps_is_reported_once(
        self, limited_path: InstallTools
    ) -> None:
        """The same missing tool in two steps is one problem, not two."""
        limited_path()

        error = ConversionManager().validate_tools([], [["alpha", "x"], ["alpha", "y"]])

        assert error == missing_tool_error("alpha")

    def test_quoted_file_name_with_a_pipe_does_not_invent_a_tool(
        self, limited_path: InstallTools
    ) -> None:
        """Text inside quotes is a file name, not another command."""
        limited_path("ffmpeg")
        command = ["ffmpeg", "ffmpeg -i 'Artist | Title.mp3' 'out.mkv'"]

        assert ConversionManager().validate_tools(command, []) is None

    def test_plain_step_with_a_pipe_in_its_argument_does_not_invent_a_tool(
        self, limited_path: InstallTools
    ) -> None:
        """A two element step is a tool and a path, whatever the path contains."""
        limited_path("cd")

        assert ConversionManager().validate_tools([], [["mytool", "/x/Artist | Title"]]) == (
            missing_tool_error("mytool")
        )

    @pytest.mark.parametrize("stem", ["Artist | Title", "Rock|Pop"])
    def test_file_name_with_a_pipe_in_a_two_element_step_checks_only_the_tool(
        self, stem: str, limited_path: InstallTools
    ) -> None:
        """Only the executable matters when a step has a single argument."""
        limited_path("touch")

        assert ConversionManager().validate_tools([], [["touch", f"/x/{stem}.txt"]]) is None

    def test_format_missing_tool_error_fills_the_template(self) -> None:
        """The helper formats the translated message with both values."""
        message = ConversionManager()._format_missing_tool_error("ffmpeg", "sudo apt")

        assert message == text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
            tool="ffmpeg", install_command="sudo apt"
        )
        assert "Missing Tool: ffmpeg" in message
        assert "sudo apt" in message


class TestExecuteConversion:
    """Running a conversion command through the executor."""

    def test_successful_command(self) -> None:
        """A command that exits with zero succeeds."""
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(["echo", "hi"], [], False, "a.png", "JPEG")

        assert result.success is True
        assert result.cancelled is False

    def test_failing_command_returns_the_tool_error(self) -> None:
        """The error text of the tool is carried in the result."""
        manager = ConversionManager(batch_mode=True)
        command = ["sh", "-c", "echo bad >&2; exit 2"]

        result = manager.execute_conversion(command, [], False, "a.png", "JPEG")

        assert result.success is False
        assert result.error_message == "bad\n"
        assert result.cancelled is False

    def test_chained_commands_take_priority_over_the_main_command(self) -> None:
        """When a chain is given the main command is not executed on its own."""
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(["false"], [["true"]], False, "a", "B")

        assert result.success is True

    def test_chain_with_cd_runs_in_the_requested_directory(
        self, tmp_path: Path
    ) -> None:
        """The manager passes its shell builtins to the executor."""
        manager = ConversionManager(batch_mode=True)
        chain = [["cd", str(tmp_path)], ["touch", "made.txt"]]

        result = manager.execute_conversion(chain[0], chain, False, "a", "B")

        assert result.success is True
        assert (tmp_path / "made.txt").exists()

    def test_shell_pair_runs_the_command_string(self, tmp_path: Path) -> None:
        """For a shell command the second element is what gets executed."""
        marker = tmp_path / "marker.txt"
        pair = ["sh", f"echo done > '{marker}'"]
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(pair, [], True, "a", "B")

        assert result.success is True
        assert marker.read_text() == "done\n"

    def test_single_element_shell_command_runs_through_the_shell(
        self, tmp_path: Path
    ) -> None:
        """A shell command given as one string works too."""
        marker = tmp_path / "marker.txt"
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(
            [f"echo done > '{marker}'"], [], True, "a", "B"
        )

        assert result.success is True
        assert marker.read_text() == "done\n"

    def test_unexpected_exception_becomes_an_error_result(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Nothing escapes ``execute_conversion``."""
        monkeypatch.setattr(
            manager_module,
            "CommandExecutor",
            MagicMock(side_effect=RuntimeError("boom")),
        )

        result = ConversionManager(batch_mode=True).execute_conversion(
            ["echo"], [], False, "a", "B"
        )

        assert result.success is False
        assert result.error_message == "Conversion execution failed: boom"
        assert result.cancelled is False

    def test_external_cancel_check_prevents_the_command_from_running(
        self, tmp_path: Path
    ) -> None:
        """A cancel request from outside stops the conversion before it starts."""
        marker = tmp_path / "must-not-exist"
        manager = ConversionManager(batch_mode=True, external_cancel_check=lambda: True)

        result = manager.execute_conversion(
            ["touch", str(marker)], [], False, "a", "B"
        )

        assert result.success is False
        assert result.cancelled is True
        assert not marker.exists()

    def test_executor_and_progress_manager_are_configured(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """Both helpers receive the batch flag; the executor gets a cancel check."""
        manager = ConversionManager(batch_mode=True)

        manager.execute_conversion(["echo"], [], False, "a", "B")

        executor_kwargs = stubbed_runtime.executor_class.call_args.kwargs
        progress_kwargs = stubbed_runtime.progress_class.call_args.kwargs
        assert executor_kwargs["batch_mode"] is True
        assert callable(executor_kwargs["cancel_check"])
        assert callable(executor_kwargs["dangerous_command_confirm_fn"])
        assert progress_kwargs["batch_mode"] is True
        assert callable(progress_kwargs["cancel_callback"])

    def test_cancel_check_reflects_the_external_callback(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """The executor's check follows the external callback live."""
        external = {"cancelled": False}
        manager = ConversionManager(
            external_cancel_check=lambda: external["cancelled"]
        )
        manager.execute_conversion(["echo"], [], False, "a", "B")
        cancel_check = stubbed_runtime.executor_class.call_args.kwargs["cancel_check"]

        assert cancel_check() is False
        external["cancelled"] = True
        assert cancel_check() is True

    def test_progress_cancel_callback_sets_the_internal_flag(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """Cancelling from the dialog cancels the executor and notifies the caller."""
        user_callback = MagicMock()
        manager = ConversionManager()
        manager.execute_conversion(["echo"], [], False, "a", "B", user_callback)
        kwargs = stubbed_runtime.executor_class.call_args.kwargs
        cancel_callback = stubbed_runtime.progress_class.call_args.kwargs[
            "cancel_callback"
        ]

        assert kwargs["cancel_check"]() is False
        cancel_callback()

        assert kwargs["cancel_check"]() is True
        user_callback.assert_called_once_with()

    def test_progress_cancel_callback_works_without_a_caller_callback(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """The callback passed to ``execute_conversion`` is optional."""
        ConversionManager().execute_conversion(["echo"], [], False, "a", "B")
        cancel_callback = stubbed_runtime.progress_class.call_args.kwargs[
            "cancel_callback"
        ]

        assert cancel_callback() is None

    def test_dangerous_commands_setting_is_read_from_the_settings(
        self,
        stubbed_runtime: SimpleNamespace,
        override_settings: Callable[..., Any],
    ) -> None:
        """The executor is told whether the user allows dangerous commands."""
        manager = ConversionManager()
        manager.execute_conversion(["echo"], [], False, "a", "B")
        default_kwargs = stubbed_runtime.executor_class.call_args.kwargs

        override_settings(allow_dangerous_commands=True)
        manager.execute_conversion(["echo"], [], False, "a", "B")
        allowed_kwargs = stubbed_runtime.executor_class.call_args.kwargs

        assert default_kwargs["allow_dangerous_commands"] is False
        assert allowed_kwargs["allow_dangerous_commands"] is True

    def test_progress_message_names_the_file_and_the_format(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """The dialog text shows what is being converted."""
        ConversionManager().execute_conversion(["echo"], [], False, "a.png", "JPEG")

        call = stubbed_runtime.progress_class.return_value.execute_with_progress.call_args
        assert call.args[1] == "Converting\na.png to JPEG"
        assert call.kwargs["timeout_ms"] == 100

    @pytest.mark.parametrize(
        ("command", "chained", "shell", "expected_method", "expected_call"),
        [
            (["echo", "hi"], [], False, "execute_single_command", (["echo", "hi"], False)),
            (["sh", "echo hi"], [], True, "execute_single_command", ("echo hi", True)),
            (["echo hi"], [], True, "execute_single_command", (["echo hi"], True)),
            (
                ["a"],
                [["a"], ["b"]],
                False,
                "execute_chained_commands",
                ([["a"], ["b"]], ConversionManager.SHELL_BUILTINS),
            ),
        ],
        ids=["plain", "shell-pair", "shell-single-element", "chain"],
    )
    def test_execution_function_dispatches_to_the_right_executor_method(
        self,
        stubbed_runtime: SimpleNamespace,
        command: List[str],
        chained: List[List[str]],
        shell: bool,
        expected_method: str,
        expected_call: Any,
    ) -> None:
        """The function handed to the progress manager picks the executor call."""
        ConversionManager().execute_conversion(command, chained, shell, "a", "B")
        execution = stubbed_runtime.progress_class.return_value.execute_with_progress
        execution_function = execution.call_args.args[0]
        executor = stubbed_runtime.executor_class.return_value

        execution_function()

        method = getattr(executor, expected_method)
        if expected_method == "execute_single_command":
            method.assert_called_once_with(expected_call[0], shell=expected_call[1])
        else:
            method.assert_called_once_with(*expected_call)

    def test_command_given_as_text_is_executed_as_text(
        self, stubbed_runtime: SimpleNamespace
    ) -> None:
        """A plain string command is passed on untouched, without a shell."""
        ConversionManager().execute_conversion("echo hi", [], False, "a", "B")
        execution = stubbed_runtime.progress_class.return_value.execute_with_progress
        executor = stubbed_runtime.executor_class.return_value

        execution.call_args.args[0]()

        executor.execute_single_command.assert_called_once_with("echo hi", shell=False)

    def test_interactive_mode_shows_a_progress_window(
        self, progress_window: ProgressWindowController
    ) -> None:
        """Outside batch mode the conversion runs behind the progress dialog."""
        result = ConversionManager().execute_conversion(
            ["echo", "hi"], [], False, "a.png", "JPEG"
        )

        assert result.success is True
        assert progress_window.window.message == "Converting\na.png to JPEG"
        assert progress_window.window.destroyed is True

    def test_dangerous_command_is_blocked_by_default(self) -> None:
        """Without the setting a dangerous command fails with the security message."""
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(
            ["chmod", "--version"], [], False, "a", "B"
        )

        assert result.success is False
        assert "Blocked command 'chmod' detected" in result.error_message

    def test_allowed_dangerous_command_runs_after_the_user_confirms(
        self,
        override_settings: Callable[..., Any],
        dangerous_dialog: MagicMock,
        immediate_idle_add: None,
    ) -> None:
        """With the setting on, a confirmed command is executed."""
        override_settings(allow_dangerous_commands=True)
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(
            ["chmod", "--version"], [], False, "a", "B"
        )

        assert result.success is True
        dangerous_dialog.return_value.run.assert_called_once_with()

    def test_allowed_dangerous_command_is_cancelled_when_the_user_declines(
        self,
        override_settings: Callable[..., Any],
        dangerous_dialog: MagicMock,
        immediate_idle_add: None,
    ) -> None:
        """A refusal turns into a cancelled result."""
        override_settings(allow_dangerous_commands=True)
        dangerous_dialog.return_value.run.return_value = False
        manager = ConversionManager(batch_mode=True)

        result = manager.execute_conversion(
            ["chmod", "--version"], [], False, "a", "B"
        )

        assert result.success is False
        assert result.cancelled is True


class TestDangerousCommandConfirmation:
    """The thread-safe confirmation callback."""

    def test_confirmed_command_returns_true(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None
    ) -> None:
        """A yes from the dialog is passed on."""
        confirm = ConversionManager()._create_dangerous_command_confirm_fn()

        assert confirm("reason text", "chmod --version") is True

    def test_dialog_receives_the_formatted_message_and_the_command(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None
    ) -> None:
        """The dialog shows the reason and the command."""
        confirm = ConversionManager()._create_dangerous_command_confirm_fn()

        confirm("reason text", "chmod --version")

        dangerous_dialog.assert_called_once_with(
            message=text.Security.DANGEROUS_COMMAND_CONFIRM_MESSAGE.format(
                reason="reason text", command="chmod --version"
            ),
            command="chmod --version",
        )

    def test_rejected_command_returns_false(
        self, dangerous_dialog: MagicMock, immediate_idle_add: None
    ) -> None:
        """A no from the dialog is passed on."""
        dangerous_dialog.return_value.run.return_value = False
        confirm = ConversionManager()._create_dangerous_command_confirm_fn()

        assert confirm("reason text", "chmod --version") is False

    def test_worker_waits_for_the_dialog_thread(
        self, dangerous_dialog: MagicMock, threaded_idle_add: None
    ) -> None:
        """The callback blocks until the main loop has run the dialog."""
        confirm = ConversionManager()._create_dangerous_command_confirm_fn()
        started = time.monotonic()

        outcome = run_with_deadline(lambda: confirm("reason", "command"), seconds=3.0)

        assert outcome.finished
        assert outcome.value is True
        assert time.monotonic() - started >= 0.04

    def test_failing_dialog_does_not_block_the_worker_forever(
        self, dangerous_dialog: MagicMock, threaded_idle_add: None
    ) -> None:
        """If the dialog cannot be shown the command must simply not run."""
        dangerous_dialog.side_effect = RuntimeError("no display")
        confirm = ConversionManager()._create_dangerous_command_confirm_fn()

        outcome = run_with_deadline(lambda: confirm("reason", "command"), seconds=0.6)

        assert outcome.finished, "worker thread is blocked waiting for a dialog"
        assert outcome.value is False


class TestHandleCancellation:
    """Notification sent when a conversion is cancelled."""

    def test_sends_the_cancellation_notification(
        self, send_notification_mock: MagicMock
    ) -> None:
        """The user is told which conversion was cancelled."""
        ConversionManager().handle_cancellation("PNG")

        send_notification_mock.assert_called_once_with(
            text.Notifications.SINGLE_CONVERSION_CANCELLED_TITLE,
            text.Notifications.SINGLE_CONVERSION_CANCELLED_MESSAGE.format(
                extension="PNG"
            ),
            "normal",
        )


class TestHandleConversionError:
    """Error notification and message selection."""

    def test_interactive_mode_sends_a_failure_notification(
        self, send_notification_mock: MagicMock
    ) -> None:
        """Outside batch mode the failure is announced on the desktop."""
        result = CommandExecutionResult(success=False, error_message="bad input")

        message = ConversionManager().handle_conversion_error(result, "a.png", "JPEG")

        assert message == "bad input"
        send_notification_mock.assert_called_once_with(
            text.Notifications.FAILURE_TITLE,
            text.Notifications.FAILURE_MESSAGE.format(
                filename="a.png", extension="JPEG"
            ),
            "normal",
        )

    def test_batch_mode_sends_no_notification(
        self, send_notification_mock: MagicMock
    ) -> None:
        """The batch action reports failures itself."""
        result = CommandExecutionResult(success=False, error_message="bad input")

        message = ConversionManager(batch_mode=True).handle_conversion_error(
            result, "a.png", "JPEG", batch_mode=True
        )

        assert message == "bad input"
        send_notification_mock.assert_not_called()

    @pytest.mark.parametrize("error_message", [None, ""], ids=["none", "empty"])
    def test_missing_error_text_gets_a_default_message(
        self, error_message: Any, send_notification_mock: MagicMock
    ) -> None:
        """An empty message is replaced by a generic one."""
        result = CommandExecutionResult(success=False, error_message=error_message)

        message = ConversionManager().handle_conversion_error(
            result, "a.png", "JPEG", batch_mode=True
        )

        assert message == "Conversion failed"


class TestShowMissingToolDialog:
    """Dialog and notification for an uninstalled tool."""

    def test_batch_mode_does_nothing(
        self, error_dialog: MagicMock, send_notification_mock: MagicMock
    ) -> None:
        """No notification and no dialog while converting in batch."""
        ConversionManager(batch_mode=True).show_missing_tool_dialog(
            "ffmpeg", "sudo apt install ffmpeg", batch_mode=True
        )

        error_dialog.assert_not_called()
        send_notification_mock.assert_not_called()

    def test_interactive_mode_notifies_and_shows_the_dialog(
        self, error_dialog: MagicMock, send_notification_mock: MagicMock
    ) -> None:
        """The dialog carries the install command and offers to copy it."""
        ConversionManager().show_missing_tool_dialog("ffmpeg", "sudo apt install ffmpeg")

        send_notification_mock.assert_called_once_with(
            text.Notifications.MISSING_TOOL_TITLE,
            text.Notifications.MISSING_TOOL_MESSAGE.format(tool="ffmpeg"),
            "normal",
        )
        error_dialog.assert_called_once_with(
            message=text.Errors.MISSING_TOOL_MAIN_MESSAGE.format(tool="ffmpeg"),
            error_details=text.Errors.MISSING_TOOL_ERROR_DETAILS.format(
                tool="ffmpeg", install_command="sudo apt install ffmpeg"
            ),
            copy_content="sudo apt install ffmpeg",
            copy_button_label=text.UI.COPY_COMMAND_BUTTON_LABEL,
            copy_confirmation_message=text.UI.INSTALL_COMMAND_COPIED_MESSAGE,
        )
        error_dialog.return_value.run.assert_called_once_with()

    def test_attempted_command_is_appended_to_the_details(
        self, error_dialog: MagicMock
    ) -> None:
        """The command that would have run is shown below the instructions."""
        ConversionManager().show_missing_tool_dialog(
            "ffmpeg",
            "sudo apt install ffmpeg",
            attempted_command="ffmpeg -i a.mp4 a.mp3",
        )

        details = error_dialog.call_args.kwargs["error_details"]
        assert details.endswith(
            "\n\nCommand that would be executed:\nffmpeg -i a.mp4 a.mp3"
        )
        assert details.startswith("Missing Tool: ffmpeg")

    def test_without_an_attempted_command_nothing_is_appended(
        self, error_dialog: MagicMock
    ) -> None:
        """The details are only the translated template."""
        ConversionManager().show_missing_tool_dialog("ffmpeg", "sudo apt install ffmpeg")

        details = error_dialog.call_args.kwargs["error_details"]
        assert "Command that would be executed" not in details


@pytest.mark.parametrize("stem", list(AWKWARD_STEMS.values()), ids=list(AWKWARD_STEMS))
def test_validation_accepts_every_tool_for_awkward_file_names(
    stem: str, limited_path: InstallTools, tmp_path: Path
) -> None:
    """Whatever the file is called, only the tools themselves are checked."""
    from simplyconvertfile.converters import Converter

    limited_path("convert")
    converter = Converter(tmp_path / f"{stem}.png", "JPEG", batch_mode=True)

    error = converter.conversion_manager.validate_tools(
        converter.command, converter.chained_commands
    )

    assert error is None
