"""Tests for the converter tool validator."""

from pathlib import Path
from types import SimpleNamespace
from typing import Callable, List, Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.commands import (
    CommandTemplate,
    Step,
    split_steps,
    tokenize,
)
from simplyconvertfile.converters.helpers.validation import ToolValidator
from simplyconvertfile.utils import dependencies as dependencies_module
from simplyconvertfile.utils.dependencies import DependencyManager

MANUAL_MESSAGE = "No installation instructions available. Please install '{}' manually."


def check_command_line(validator: ToolValidator, command: str) -> bool:
    """Check the tools of a command line the way a conversion runs it."""
    return validator.check_steps(split_steps(tokenize(command)))


@pytest.fixture
def installed_tools(
    monkeypatch: pytest.MonkeyPatch, context: AppContext
) -> Callable[..., MagicMock]:
    """Control which executables exist and which package manager is detected.

    Args:
        monkeypatch: Pytest fixture used to patch the dependency module.

    Returns:
        Callable[..., MagicMock]: Function taking the names of the installed tools
            and an optional ``package_manager`` keyword; it returns the mock that
            replaces ``shutil.which`` so tests can inspect the lookups.
    """

    def configure(
        *tool_names: str, package_manager: Optional[str] = "apt"
    ) -> MagicMock:
        available = set(tool_names)
        if package_manager:
            available.add(package_manager)
        which = MagicMock(
            side_effect=lambda name, *args, **kwargs: (
                f"/usr/bin/{name}" if name in available else None
            )
        )
        monkeypatch.setattr(dependencies_module, "shutil", SimpleNamespace(which=which))
        monkeypatch.setattr(context.dependencies, "_detected_manager", None)
        DependencyManager.get_install_command.cache_clear()
        DependencyManager.get_install_instructions.cache_clear()
        return which

    return configure


class TestInitialisation:
    """Constructor state."""

    def test_defaults(self, context: AppContext) -> None:
        """A validator is in single-file mode with no dialog callback."""
        validator = ToolValidator(context)

        assert validator.batch_mode is False
        assert validator.show_missing_dialog_fn is None
        assert validator._dialog_shown is False

    def test_arguments_are_stored(self, context: AppContext) -> None:
        """Batch mode and the callback are kept."""
        callback = MagicMock()

        validator = ToolValidator(
            context, batch_mode=True, show_missing_dialog_fn=callback
        )

        assert validator.batch_mode is True
        assert validator.show_missing_dialog_fn is callback


class TestCheckTool:
    """Single tool lookups and the missing tool dialog."""

    def test_installed_tool_is_available_and_shows_no_dialog(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Nothing is reported for a tool that exists."""
        installed_tools("ffmpeg")
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert validator.check_tool("ffmpeg") is True
        callback.assert_not_called()
        assert validator._dialog_shown is False

    def test_missing_tool_shows_the_install_command_once(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The callback receives the package manager command."""
        installed_tools()
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert validator.check_tool("ffmpeg") is False

        callback.assert_called_once_with("sudo apt install ffmpeg")
        assert validator._dialog_shown is True

    def test_package_name_follows_the_detected_package_manager(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The command depends on the distribution."""
        installed_tools(package_manager="dnf")
        callback = MagicMock()

        ToolValidator(context, show_missing_dialog_fn=callback).check_tool("7z")

        callback.assert_called_once_with("sudo dnf install p7zip")

    def test_missing_tool_without_package_manager_gets_manual_instructions(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Without a package manager the user is asked to install it by hand."""
        installed_tools(package_manager=None)
        callback = MagicMock()

        result = ToolValidator(context, show_missing_dialog_fn=callback).check_tool(
            "ffmpeg"
        )

        assert result is False
        callback.assert_called_once_with(MANUAL_MESSAGE.format("ffmpeg"))

    def test_unknown_missing_tool_gets_manual_instructions(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A tool the dependency table does not know cannot be installed by command."""
        installed_tools()
        callback = MagicMock()

        result = ToolValidator(context, show_missing_dialog_fn=callback).check_tool(
            "mystery"
        )

        assert result is False
        callback.assert_called_once_with(MANUAL_MESSAGE.format("mystery"))

    def test_batch_mode_reports_missing_tools_without_a_dialog(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Batch conversions never interrupt the user."""
        installed_tools()
        callback = MagicMock()
        validator = ToolValidator(
            context, batch_mode=True, show_missing_dialog_fn=callback
        )

        assert validator.check_tool("ffmpeg") is False

        callback.assert_not_called()
        assert validator._dialog_shown is False

    def test_missing_tool_without_callback_is_reported_silently(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The result is still False when nobody can be told."""
        installed_tools()
        validator = ToolValidator(context)

        assert validator.check_tool("ffmpeg") is False
        assert validator._dialog_shown is False

    def test_dialog_is_shown_for_the_first_missing_tool_only(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Several missing tools produce one dialog."""
        installed_tools()
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert validator.check_tool("ffmpeg") is False
        assert validator.check_tool("pandoc") is False
        assert validator.check_tool("ffmpeg") is False

        callback.assert_called_once_with("sudo apt install ffmpeg")

    def test_installed_tool_is_still_available_after_a_dialog(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Having shown a dialog does not affect later lookups."""
        installed_tools("convert")
        validator = ToolValidator(context, show_missing_dialog_fn=MagicMock())

        validator.check_tool("ffmpeg")

        assert validator.check_tool("convert") is True

    def test_validators_track_their_dialog_independently(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The shown flag is per instance."""
        installed_tools()
        first_callback = MagicMock()
        second_callback = MagicMock()

        ToolValidator(context, show_missing_dialog_fn=first_callback).check_tool(
            "ffmpeg"
        )
        ToolValidator(context, show_missing_dialog_fn=second_callback).check_tool(
            "ffmpeg"
        )

        first_callback.assert_called_once()
        second_callback.assert_called_once()

    def test_real_path_lookup_with_a_fake_executable(
        self, fake_bin: Callable[[str, str], Path], context: AppContext
    ) -> None:
        """An executable found on ``PATH`` counts as installed."""
        fake_bin("scf-demo-tool", "exit 0")
        callback = MagicMock()

        assert ToolValidator(context, show_missing_dialog_fn=callback).check_tool(
            "scf-demo-tool"
        )

        callback.assert_not_called()


class TestCheckTools:
    """Several tools at once."""

    def test_all_available(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """True when every tool exists."""
        installed_tools("ffmpeg", "ffprobe", "lame")

        assert ToolValidator(context).check_tools(["ffmpeg", "ffprobe", "lame"]) is True

    def test_one_missing(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A single missing tool makes the result False."""
        installed_tools("ffmpeg", "lame")

        assert (
            ToolValidator(context).check_tools(["ffmpeg", "ffprobe", "lame"]) is False
        )

    def test_all_missing(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """No tool installed gives False."""
        installed_tools()

        assert ToolValidator(context).check_tools(["ffmpeg", "lame"]) is False

    def test_empty_list_is_valid(self, context: AppContext) -> None:
        """Nothing is required, so nothing can be missing."""
        assert ToolValidator(context).check_tools([]) is True

    def test_stops_at_the_first_missing_tool(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Later tools are not looked up after a failure."""
        which = installed_tools("ffmpeg")
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert validator.check_tools(["ffmpeg", "pandoc", "convert"]) is False

        looked_up = [call.args[0] for call in which.call_args_list]
        assert "pandoc" in looked_up
        assert "convert" not in looked_up
        callback.assert_called_once_with("sudo apt install pandoc")

    def test_duplicates_are_harmless(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Repeated names behave like a single entry."""
        installed_tools("ffmpeg")

        assert ToolValidator(context).check_tools(["ffmpeg", "ffmpeg"]) is True

    def test_accepts_any_iterable_of_names(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Tuples work too."""
        installed_tools("ffmpeg", "lame")

        assert ToolValidator(context).check_tools(("ffmpeg", "lame")) is True


class TestCheckShellCommand:
    """Tool checks for shell command strings."""

    @pytest.mark.parametrize(
        ("command", "tools"),
        [
            ("ffmpeg -i in.mp4 out.mp3", ["ffmpeg"]),
            ("ffmpeg -i in.mp4 out.mp3 && lame out.mp3 final.mp3", ["ffmpeg", "lame"]),
            ("tar -cf - . | lzma -c > out.tar.lzma", ["tar", "lzma"]),
            ("convert a b || ffmpeg -i a b", ["convert", "ffmpeg"]),
        ],
        ids=["single", "and", "pipe-and-redirect", "or"],
    )
    def test_all_tools_installed(
        self,
        installed_tools: Callable[..., MagicMock],
        command: str,
        tools: List[str],
        context: AppContext,
    ) -> None:
        """Every tool named in the command exists."""
        installed_tools(*tools)

        assert check_command_line(ToolValidator(context), command) is True

    def test_missing_tool_in_a_later_step_fails_the_check(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Every step is inspected, not just the first."""
        installed_tools("tar")
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert check_command_line(validator, "tar -cf - . | xz -c > a.tar.xz") is False

        callback.assert_called_once_with("sudo apt install xz-utils")

    def test_command_without_tools_is_valid(self, context: AppContext) -> None:
        """An empty command has no requirements."""
        assert check_command_line(ToolValidator(context), "") is True

    def test_pipe_inside_a_quoted_file_name_does_not_require_another_tool(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A name such as ``Artist | Title`` must not be taken for a pipeline."""
        installed_tools("ffmpeg")
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        result = check_command_line(validator, "ffmpeg -i 'Artist | Title.mp3' out.mp3")

        assert result is True
        callback.assert_not_called()


class TestChainedCommandLines:
    """Tool checks for command lines with ``&&`` chains."""

    def test_every_step_tool_is_checked(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The first word of each step must be available."""
        installed_tools("ffmpeg", "lame")

        assert (
            check_command_line(ToolValidator(context), "ffmpeg -i a b && lame b c")
            is True
        )

    def test_missing_tool_in_the_second_step(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A missing tool anywhere in the chain fails it."""
        installed_tools("ffmpeg")
        callback = MagicMock()
        validator = ToolValidator(context, show_missing_dialog_fn=callback)

        assert check_command_line(validator, "ffmpeg -i a b && pandoc b c") is False

        callback.assert_called_once_with("sudo apt install pandoc")

    def test_single_command_without_a_chain(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A chain of one step is valid."""
        installed_tools("ffmpeg")

        assert check_command_line(ToolValidator(context), "ffmpeg -i a b") is True

    @pytest.mark.parametrize(
        "command", ["", "   ", " && "], ids=["empty", "blank", "only-separator"]
    )
    def test_empty_steps_are_skipped(self, command: str, context: AppContext) -> None:
        """Nothing to run means nothing is required."""
        assert check_command_line(ToolValidator(context), command) is True

    def test_empty_step_between_two_commands_is_ignored(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Only real steps contribute a tool."""
        installed_tools("a", "b")

        assert check_command_line(ToolValidator(context), "a &&  && b") is True

    def test_indented_steps_are_stripped_before_the_tool_is_read(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Leading whitespace does not hide the tool name."""
        installed_tools("ffmpeg")

        assert check_command_line(ToolValidator(context), "   ffmpeg -i a b") is True

    def test_shell_builtins_are_not_treated_as_tools(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """The shipped archive rule uses ``cd``, which is not an executable."""
        installed_tools("7z", "zip")
        steps = CommandTemplate.parse(
            "7z x '{input}' -o'{temp_dir}/' -bb0 && cd '{temp_dir}' "
            "&& zip -r -9 '{output}' ."
        ).render(
            {
                "input": "/data/in/a.rar",
                "output": "/data/out/a.zip",
                "temp_dir": "/tmp/work",
            }
        )

        assert ToolValidator(context).check_steps(steps) is True


class TestCheckSteps:
    """Tool checks for the steps of a conversion."""

    def test_every_tool_of_every_step_is_checked(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Both sides of a pipe and every step count."""
        installed_tools("tar", "ls")
        steps = [Step.parse("tar -cf - . | lzma -c > out"), Step.parse("ls")]
        callback = MagicMock()

        assert (
            ToolValidator(context, show_missing_dialog_fn=callback).check_steps(steps)
            is False
        )

        callback.assert_called_once_with("sudo apt install xz-utils")

    def test_available_tools_pass(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """A conversion whose tools exist is valid."""
        installed_tools("ffmpeg", "mv")

        steps = [
            Step.from_argv(["ffmpeg", "-i", "a", "b"]),
            Step.from_argv(["mv", "b", "c"]),
        ]

        assert ToolValidator(context).check_steps(steps) is True

    def test_no_steps_need_no_tools(self, context: AppContext) -> None:
        """Nothing to run."""
        assert ToolValidator(context).check_steps([]) is True

    def test_a_name_that_looks_like_a_tool_is_not_checked(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """Only the first word of each command is a tool."""
        installed_tools("echo")
        steps = [Step.from_argv(["echo", "a | pandoc", "&& rm"])]

        assert ToolValidator(context).check_steps(steps) is True

    def test_a_redirect_target_is_not_a_tool(
        self, installed_tools: Callable[..., MagicMock], context: AppContext
    ) -> None:
        """``> pandoc`` writes a file called pandoc."""
        installed_tools("cat")

        assert (
            ToolValidator(context).check_steps([Step.parse("cat a > pandoc")]) is True
        )
