"""Tests for the dangerous command sanitizer."""

import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Union
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.config import settings_manager
from simplyconvertfile.converters.helpers import sanitizer as sanitizer_module
from simplyconvertfile.converters.helpers.commands import CommandTemplate, Step
from simplyconvertfile.converters.helpers.constants import DANGEROUS_COMMANDS
from simplyconvertfile.converters.helpers.sanitizer import CommandSanitizer
from simplyconvertfile.converters.helpers.template_processor import TemplateProcessor

EXPECTED_CATEGORIES = {
    "sudo": "privilege escalation",
    "su": "privilege escalation",
    "pkexec": "privilege escalation",
    "doas": "privilege escalation",
    "rm": "file deletion",
    "rmdir": "directory deletion",
    "shred": "file destruction",
    "unlink": "file deletion",
    "truncate": "file truncation",
    "dd": "raw disk operation",
    "mkfs": "filesystem creation",
    "fdisk": "disk partitioning",
    "parted": "disk partitioning",
    "wipefs": "filesystem signature removal",
    "blkdiscard": "block device discard",
    "shutdown": "system shutdown",
    "reboot": "system reboot",
    "poweroff": "system power off",
    "halt": "system halt",
    "init": "system init control",
    "systemctl": "system service control",
    "curl": "network access",
    "wget": "network download",
    "nc": "network connection",
    "ncat": "network connection",
    "netcat": "network connection",
    "ssh": "remote shell access",
    "scp": "remote file copy",
    "rsync": "remote file sync",
    "ftp": "file transfer",
    "chmod": "permission change",
    "chown": "ownership change",
    "chgrp": "group ownership change",
    "eval": "shell code execution",
    "exec": "shell code execution",
}

POSITIONS: Dict[str, Callable[[str], str]] = {
    "first": lambda name: f"{name} --version",
    "after-and": lambda name: f"ffmpeg -i in.mp4 out.mp3 && {name} --version",
    "after-or": lambda name: f"ffmpeg -i in.mp4 out.mp3 || {name} --version",
    "after-pipe": lambda name: f"cat in.txt | {name} --version",
    "after-semicolon": lambda name: f"cat in.txt ; {name} --version",
    "after-and-without-spaces": lambda name: f"true&&{name} --version",
    "after-pipe-without-spaces": lambda name: f"true|{name} --version",
    "after-semicolon-without-spaces": lambda name: f"true;{name} --version",
    "absolute-path": lambda name: f"/usr/bin/{name} --version",
    "after-env-assignment": lambda name: f"LC_ALL=C {name} --version",
    "after-several-env-assignments": lambda name: f"A=1 B=two {name} --version",
}

SINGLE_COMMAND_POSITIONS = {
    "first",
    "absolute-path",
    "after-env-assignment",
    "after-several-env-assignments",
}

SAFE_COMMANDS = {
    "ffmpeg": "ffmpeg -i in.mp4 -vn -codec:a libmp3lame -q:a 0 out.mp3",
    "convert": "convert in.jpg -auto-orient out.png",
    "7z": "7z x in.rar -o/tmp/work -bb0",
    "pandoc": "pandoc in.md -o out.pdf",
    "libreoffice": "libreoffice --headless --convert-to pdf --outdir /tmp/w in.docx",
    "python3": 'python3 -c "print(1)"',
    "tar": "tar -cf out.tar .",
    "zip": "zip -r -9 out.zip .",
    "mv": "mv /tmp/work/in.pdf out.pdf",
    "cp": "cp in.txt out.txt",
    "cat": "cat in.csv",
    "test": "test -f /tmp/work/in.pdf",
    "cd": "cd /tmp/work",
    "ar": "ar x in.deb --output=/tmp/work",
    "genisoimage": "genisoimage -o out.iso -R -J -joliet-long /tmp/work",
    "rar": "rar a -m5 out.rar .",
    "rpm2cpio": "rpm2cpio in.rpm",
    "ebook-convert": "ebook-convert in.mobi out.epub --enable-heuristics",
    "pdftotext": "pdftotext in.pdf out.txt",
    "perl": "perl -e 1",
    "ruby": "ruby -e 1",
    "bash": "bash script.sh",
    "sh": "sh script.sh",
}


def check(command: Union[str, Sequence[Any], Step]) -> Optional[str]:
    """Run the sanitizer on a command.

    Args:
        command: Command line, argument list or step to check.

    Returns:
        Optional[str]: The block reason, or None when the command is allowed.
    """
    return CommandSanitizer().check_command(command)


def expected_reason(command_name: str) -> str:
    """Build the reason string expected for a blocked command.

    Args:
        command_name: Name of the blocked command.

    Returns:
        str: Reason with the category label of the command.
    """
    category = EXPECTED_CATEGORIES[command_name]
    return f"Blocked command '{command_name}' detected ({category})"


class TestExpectedTables:
    """The tables in this module cover the real blocklist."""

    def test_category_table_covers_exactly_the_blocklist(self) -> None:
        """A new blocked command needs a new expectation here."""
        assert set(EXPECTED_CATEGORIES) == DANGEROUS_COMMANDS

    def test_safe_commands_are_not_on_the_blocklist(self) -> None:
        """The allowed examples do not collide with the blocklist."""
        assert DANGEROUS_COMMANDS.isdisjoint(SAFE_COMMANDS)


class TestBlockedCommands:
    """Every blocklisted command is stopped wherever it appears."""

    @pytest.mark.parametrize("command_name", sorted(DANGEROUS_COMMANDS))
    @pytest.mark.parametrize("position", POSITIONS)
    def test_blocks_in_every_input_form(self, command_name: str, position: str) -> None:
        """The same reason is reported for every way of passing the command."""
        command_string = POSITIONS[position](command_name)
        forms: Dict[str, Any] = {
            "string": command_string,
            "step": Step.parse(command_string),
        }
        if position in SINGLE_COMMAND_POSITIONS:
            forms["list"] = shlex.split(command_string)

        for form_name, command in forms.items():
            assert check(command) == expected_reason(command_name), form_name

    @pytest.mark.parametrize("command_name", sorted(DANGEROUS_COMMANDS))
    def test_reason_names_the_command_and_its_category(self, command_name: str) -> None:
        """The reason has the documented ``Blocked command ... (category)`` shape."""
        reason = check(f"{command_name} --version")

        assert reason == expected_reason(command_name)
        assert reason.startswith(f"Blocked command '{command_name}' detected (")
        assert reason.endswith(")")

    def test_documented_example_reports_file_deletion(self) -> None:
        """The example from the security documentation gives the documented text."""
        reason = check(
            "ffmpeg -i '/data/in/a.mp4' '/data/out/a.mp3' && rm '/data/in/a.mp4'"
        )

        assert reason == "Blocked command 'rm' detected (file deletion)"

    def test_unknown_category_uses_the_generic_label(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A blocked command without a category is reported as a dangerous operation."""
        monkeypatch.setattr(sanitizer_module, "DANGEROUS_COMMANDS", {"frobnicate"})

        assert check("frobnicate --version") == (
            "Blocked command 'frobnicate' detected (dangerous operation)"
        )

    def test_first_blocked_command_is_reported(self) -> None:
        """Later blocked commands do not replace the first finding."""
        assert check("rm a && sudo b") == expected_reason("rm")
        assert check("sudo rm a") == expected_reason("sudo")

    def test_blocked_command_in_the_middle_of_a_long_chain(self) -> None:
        """Every sub-command is inspected, not only the first and last."""
        command = "cd /tmp/w && 7z x a && curl --version && zip -r b ."

        assert check(command) == expected_reason("curl")

    @pytest.mark.parametrize(
        "command",
        ["  rm --version", "\trm --version", "\nrm --version", "rm --version  \n"],
        ids=["spaces", "tab", "newline", "trailing-whitespace"],
    )
    def test_surrounding_whitespace_does_not_hide_the_command(
        self, command: str
    ) -> None:
        """Whitespace around the command is ignored."""
        assert check(command) == expected_reason("rm")

    def test_blocked_command_is_logged_with_a_truncated_command(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The warning names the command and caps the logged text at 100 characters."""
        logger = MagicMock()
        monkeypatch.setattr(sanitizer_module, "logger", logger)
        command = "rm " + "x" * 200

        check(command)

        logger.warning.assert_called_once()
        assert logger.warning.call_args.args[1:] == ("rm", command[:100])

    def test_safe_command_is_not_logged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Allowed commands leave no warning."""
        logger = MagicMock()
        monkeypatch.setattr(sanitizer_module, "logger", logger)

        check("ffmpeg -i in.mp4 out.mp3")

        logger.warning.assert_not_called()


class TestListInput:
    """Argument vectors are checked by their executable only."""

    def test_plain_argument_list_is_checked_by_its_first_element(self) -> None:
        """A blocked executable at position zero is found."""
        assert check(["rm", "-f", "/data/out/a.mp3"]) == expected_reason("rm")

    def test_elements_are_never_read_as_a_shell_line(self) -> None:
        """No shell reads an argument vector, so a pipe in an element is data."""
        pair = ["tar", "tar -cf - . | rm /data/out/a.tar"]

        assert check(pair) is None

    def test_pair_with_a_safe_shell_string_is_allowed(self) -> None:
        """The second element is just an argument."""
        pair = ["tar", "tar -cf - . | lzma -c > '/data/out/a.tar.lzma'"]

        assert check(pair) is None

    def test_two_element_list_with_blocked_first_item_is_blocked(self) -> None:
        """The first element is the executable."""
        assert check(["rm", "--version"]) == expected_reason("rm")

    def test_non_string_elements_are_converted_to_text(self) -> None:
        """Paths and numbers do not break the check."""
        assert check(["sleep", 5]) is None
        assert check(["rm", Path("/data/out/a.mp3")]) == expected_reason("rm")
        assert check(["ffmpeg", "-i", Path("/data/in/a.mp4"), 3]) is None

    @pytest.mark.parametrize(
        "command",
        [[], [""], ["", ""], ["   "]],
        ids=["empty", "blank", "blanks", "spaces"],
    )
    def test_empty_lists_are_allowed(self, command: List[str]) -> None:
        """Nothing to run means nothing to block."""
        assert check(command) is None

    def test_single_element_list(self) -> None:
        """A one-item vector is its own executable."""
        assert check(["ffmpeg"]) is None
        assert check(["sudo"]) == expected_reason("sudo")

    def test_operators_in_a_list_are_plain_arguments(self) -> None:
        """``&&`` between elements is handed to the tool, it chains nothing."""
        command = ["ffmpeg", "-i", "a.mp4", "&&", "rm", "a.mp4"]

        assert check(command) is None


class TestSteps:
    """Steps from the template pipeline are checked command by command."""

    def test_pipeline_step_checks_every_stage(self) -> None:
        """A blocked tool on the right side of a pipe is found."""
        step = Step.parse("tar -cf - . | rm /data/out/a.tar")

        assert check(step) == expected_reason("rm")

    def test_safe_pipeline_and_redirect_are_allowed(self) -> None:
        """Pipes and redirects of allowed tools pass."""
        step = Step.parse("tar -cf - . | lzma -c > '/data/out/a.tar.lzma'")

        assert check(step) is None

    @pytest.mark.parametrize("operator", [">", ">>", "<"])
    def test_a_redirect_target_is_a_file_not_a_command(self, operator: str) -> None:
        """A file called ``rm`` is only a name."""
        assert check(Step.parse(f"cat in.txt {operator} rm")) is None

    def test_a_blocked_word_in_a_quoted_name_is_not_a_command(self) -> None:
        """Rendering a file name with operators cannot create a second command."""
        step = CommandTemplate.parse("echo '{input}'").render(
            {"input": "a && rm -rf /"}
        )[0]

        assert check(step) is None

    def test_check_steps_returns_the_first_reason(self) -> None:
        """The first dangerous step decides."""
        steps = [Step.parse("ls"), Step.parse("rm a"), Step.parse("sudo b")]

        assert CommandSanitizer().check_steps(steps) == expected_reason("rm")

    def test_check_steps_allows_safe_steps_and_no_steps(self) -> None:
        """Nothing dangerous, nothing reported."""
        assert (
            CommandSanitizer().check_steps([Step.parse("ls"), Step.parse("cd /")])
            is None
        )
        assert CommandSanitizer().check_steps([]) is None

    def test_a_command_line_with_an_unclosed_quote_is_an_error(self) -> None:
        """Text that cannot be read is not silently allowed."""
        with pytest.raises(ValueError):
            check("echo 'open")


class TestAllowedCommands:
    """Commands the application relies on are never blocked."""

    @pytest.mark.parametrize("tool_name", sorted(SAFE_COMMANDS))
    def test_tools_used_by_the_application_pass(self, tool_name: str) -> None:
        """Each conversion tool is allowed as a string and as a vector."""
        command_string = SAFE_COMMANDS[tool_name]

        assert check(command_string) is None
        assert check(shlex.split(command_string)) is None

    @pytest.mark.parametrize(
        "command",
        [
            "ffmpeg -i rm.mp4 out.mp3",
            "ffmpeg -i /data/dd.mp4 /data/shred.mp3",
            "convert sudo.png out.png",
            "cp curl.txt wget.txt",
            "cat rm",
            "mv chmod.txt chown.txt",
            "tar -cf reboot.tar .",
            "echo exec eval",
        ],
        ids=[
            "input-file-named-rm",
            "paths-named-dd-and-shred",
            "input-file-named-sudo",
            "copy-curl-to-wget",
            "cat-rm",
            "move-chmod",
            "archive-named-reboot",
            "echo-exec-eval",
        ],
    )
    def test_blocked_words_used_as_arguments_are_allowed(self, command: str) -> None:
        """Only the executable position matters."""
        assert check(command) is None

    @pytest.mark.parametrize(
        "command",
        [
            "sudoku --new",
            "execute plan",
            "evaluate model",
            "rmx a",
            "curling --help",
            "ncurses6-config --version",
            "rm.sh a",
            "initial-setup --version",
        ],
    )
    def test_names_that_only_contain_a_blocked_word_are_allowed(
        self, command: str
    ) -> None:
        """Matching is on the whole base name."""
        assert check(command) is None

    @pytest.mark.parametrize("command", ["RM -rf x", "Sudo x", "CURL x"])
    def test_matching_is_case_sensitive(self, command: str) -> None:
        """Linux commands are case sensitive, so other spellings are other tools."""
        assert check(command) is None

    @pytest.mark.parametrize("command", ["", " ", "   ", "\n", "\t \n"])
    def test_empty_or_blank_strings_are_allowed(self, command: str) -> None:
        """There is nothing to run."""
        assert check(command) is None

    @pytest.mark.parametrize(
        "command",
        ["&&", " && ", "||", "|", ";", " ; ; ", "&& ||", "a &&  && b"],
    )
    def test_commands_made_only_of_separators_are_allowed(self, command: str) -> None:
        """Empty sub-commands are skipped."""
        assert check(command) is None

    @pytest.mark.parametrize("command", ["FOO=bar", "A=1 B=2", "A=1 B=2 C=3"])
    def test_environment_assignments_alone_are_allowed(self, command: str) -> None:
        """A command made only of assignments has no executable."""
        assert check(command) is None

    def test_shipped_rules_are_never_blocked(self) -> None:
        """No default conversion rule trips the sanitizer."""
        settings = settings_manager.load_settings()
        templates: List[Union[str, List[str]]] = []
        for key, rules in settings.items():
            if key.endswith("_rules") and isinstance(rules, dict):
                templates.extend(rules.get("by_target", {}).values())
                templates.append(rules["default"])
        for rule in settings["special_rules"]:
            if "command" in rule:
                templates.append(rule["command"])
        assert len(templates) > 100

        values = TemplateProcessor("image", "PDF")._placeholder_values(
            Path("/data/in/a.src"),
            Path("/data/out/a.dst"),
            Path("/tmp/work"),
            Path("/tmp/work.tmp"),
        )
        blocked = []
        for template in templates:
            steps = CommandTemplate.parse(template).render(values)
            reason = CommandSanitizer().check_steps(steps)
            if reason:
                blocked.append((template, reason))

        assert blocked == []


class TestQuotedSeparators:
    """Separator characters inside quotes belong to the argument, not the command."""

    @pytest.mark.parametrize(
        "command",
        [
            "ffmpeg -i 'a;b.mp4' out.mp3",
            "ffmpeg -i 'one | two.mp4' out.mp3",
            'ffmpeg -i "one | two.mp4" out.mp3',
            "ffmpeg -i 'Tom && Jerry.mp4' out.mp3",
            "ffmpeg -i 'a || b.mp4' out.mp3",
        ],
        ids=[
            "semicolon",
            "pipe-single-quotes",
            "pipe-double-quotes",
            "and-and",
            "or-or",
        ],
    )
    def test_ordinary_names_with_separators_are_allowed(self, command: str) -> None:
        """Conversions of such files are not blocked."""
        assert check(command) is None

    @pytest.mark.parametrize(
        "separator", [";", " | ", " && ", " || "], ids=["semi", "pipe", "and", "or"]
    )
    def test_text_after_a_quoted_separator_is_not_taken_for_a_command(
        self, monkeypatch: pytest.MonkeyPatch, separator: str
    ) -> None:
        """A quoted file name is never read as a second command."""
        monkeypatch.setattr(sanitizer_module, "DANGEROUS_COMMANDS", {"marker"})
        command = f"ffmpeg -i '/data/in/one{separator}marker two.mp4' out.mp3"

        assert check(command) is None

    @pytest.mark.parametrize(
        "separator", [";", " | ", " && ", " || "], ids=["semi", "pipe", "and", "or"]
    )
    def test_argument_vector_elements_are_not_split(
        self, monkeypatch: pytest.MonkeyPatch, separator: str
    ) -> None:
        """No shell reads an argument vector, so separators in arguments are data."""
        monkeypatch.setattr(sanitizer_module, "DANGEROUS_COMMANDS", {"marker"})
        command = ["ffmpeg", "-i", f"/data/in/one{separator}marker two.mp4", "out.mp3"]

        assert check(command) is None


class TestExtractExecutable:
    """The first-token logic behind the check."""

    @pytest.mark.parametrize(
        ("sub_command", "expected"),
        [
            ("rm -rf x", "rm"),
            ("ffmpeg -i a b", "ffmpeg"),
            ("FOO=bar rm x", "rm"),
            ("A=1 B=two rm x", "rm"),
            ("/usr/bin/rm -rf x", "/usr/bin/rm"),
            ("FOO=bar /bin/rm x", "/bin/rm"),
            ("  rm x", "rm"),
            ("\trm\tx", "rm"),
            ("ffmpeg -i a=b.mp3 out", "ffmpeg"),
            ("--opt=value tool", "--opt=value"),
            ("= rm", "rm"),
            ("tool", "tool"),
        ],
        ids=[
            "plain",
            "with-arguments",
            "one-assignment",
            "two-assignments",
            "absolute-path",
            "assignment-before-path",
            "leading-spaces",
            "tabs",
            "assignment-like-argument",
            "option-with-equals-is-not-an-assignment",
            "lone-equals-is-skipped",
            "single-token",
        ],
    )
    def test_returns_the_first_token_that_is_not_an_assignment(
        self, sub_command: str, expected: str
    ) -> None:
        """Assignments before the executable are skipped."""
        assert (
            CommandSanitizer._extract_executable(shlex.split(sub_command)) == expected
        )

    @pytest.mark.parametrize(
        "sub_command",
        ["", "   ", "\t\n", "FOO=bar", "A=1 B=2"],
        ids=["empty", "spaces", "whitespace", "one-assignment", "assignments"],
    )
    def test_returns_none_without_an_executable(self, sub_command: str) -> None:
        """Nothing parseable gives None."""
        assert CommandSanitizer._extract_executable(shlex.split(sub_command)) is None

    def test_can_be_called_on_an_instance(self) -> None:
        """It is a static method."""
        assert CommandSanitizer()._extract_executable(["rm", "x"]) == "rm"


class TestConstruction:
    """Creating a sanitizer."""

    def test_instances_need_no_arguments_and_hold_no_state(self) -> None:
        """Two instances behave identically."""
        first_sanitizer = CommandSanitizer()
        second_sanitizer = CommandSanitizer()

        assert first_sanitizer.check_command("rm x") == second_sanitizer.check_command(
            "rm x"
        )
        assert first_sanitizer.check_command("ls") is None
