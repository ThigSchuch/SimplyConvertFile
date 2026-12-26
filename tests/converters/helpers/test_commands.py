"""Tests for command parsing and template formatting."""

import ast
import shlex
from pathlib import Path
from typing import List

import pytest

from simplyconvertfile.converters.helpers.commands import CommandParser

SOURCE_FILE = Path("/data/in/photo.jpg")
TARGET_FILE = Path("/data/out/photo.png")


class FlakyCommand(str):
    """String whose first containment test fails, to reach the fallback branch."""

    failed = False

    def __contains__(self, item: object) -> bool:
        """Raise once, then behave like a normal string.

        Args:
            item: Text searched for.

        Returns:
            bool: Whether the text is part of the command.

        Raises:
            RuntimeError: On the very first call.
        """
        if not self.failed:
            self.failed = True
            raise RuntimeError("first lookup fails")
        return super().__contains__(item)


def python_string_literals(script: str) -> List[str]:
    """Return the string constants of a Python snippet.

    Args:
        script: Python source code.

    Returns:
        List[str]: Value of every string literal, in source order.
    """
    return [
        node.value
        for node in ast.walk(ast.parse(script))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


class TestIsShellCommand:
    """Truth table of ``CommandParser.is_shell_command``."""

    @pytest.mark.parametrize(
        "command",
        [
            pytest.param("convert in.jpg out.png && mv out.png a.png", id="and"),
            pytest.param("convert in.jpg out.png || echo failed", id="or"),
            pytest.param("true&&true", id="and-without-spaces"),
            pytest.param("true||true", id="or-without-spaces"),
            pytest.param("tar -cf - . | lzma -c", id="pipe"),
            pytest.param("cat in.txt > out.txt", id="redirect-out"),
            pytest.param("cat in.txt >> out.txt", id="redirect-append"),
            pytest.param("sort < in.txt", id="redirect-in"),
            pytest.param("cat << EOF", id="here-document"),
            pytest.param("> out.txt echo hi", id="redirect-out-at-start"),
            pytest.param("   > out.txt", id="redirect-out-at-start-indented"),
            pytest.param(">> out.txt echo hi", id="redirect-append-at-start"),
            pytest.param("< in.txt sort", id="redirect-in-at-start"),
            pytest.param("<< EOF cat", id="here-document-at-start"),
            pytest.param("echo hi >", id="redirect-out-at-end"),
            pytest.param("echo hi >  ", id="redirect-out-at-end-with-trailing-spaces"),
            pytest.param("echo hi >>", id="redirect-append-at-end"),
            pytest.param("sort <", id="redirect-in-at-end"),
            pytest.param("cat <<", id="here-document-at-end"),
            pytest.param("&&", id="only-and"),
            pytest.param("a &&", id="and-at-end"),
            pytest.param("&& b", id="and-at-start"),
        ],
    )
    def test_detects_shell_operators(self, command: str) -> None:
        """Operators outside any quoting require a shell."""
        assert CommandParser.is_shell_command(command) is True

    @pytest.mark.parametrize(
        "command",
        [
            pytest.param("", id="empty"),
            pytest.param("   ", id="blank"),
            pytest.param("ffmpeg -i input.mp4 output.mp3", id="plain"),
            pytest.param("pandoc input.md --metadata=<title>", id="angle-brackets"),
            pytest.param("echo hi>out.txt", id="redirect-without-spaces"),
            pytest.param("sort<in.txt", id="input-redirect-without-spaces"),
            pytest.param("echo hi >out.txt", id="redirect-with-space-before-only"),
            pytest.param("echo hi> out.txt", id="redirect-with-space-after-only"),
            pytest.param("a|b", id="pipe-without-spaces"),
            pytest.param("a |b", id="pipe-with-space-before-only"),
            pytest.param("a| b", id="pipe-with-space-after-only"),
            pytest.param("convert -quality 90 a.jpg b.png", id="options"),
        ],
    )
    def test_plain_commands_do_not_require_a_shell(self, command: str) -> None:
        """Everything without a recognised operator runs directly."""
        assert CommandParser.is_shell_command(command) is False

    @pytest.mark.parametrize(
        "operator", ["&&", "||", " | ", " > ", " >> ", " < ", " << "]
    )
    def test_operator_inside_single_quotes_is_ignored(self, operator: str) -> None:
        """An operator that belongs to a quoted argument needs no shell."""
        command = f"convert 'a{operator}b.png' out.png"

        assert CommandParser.is_shell_command(command) is False

    def test_operator_inside_double_quotes_is_ignored(self) -> None:
        """Double quotes protect operators as well."""
        command = 'convert "a | b.png" out.png'

        assert CommandParser.is_shell_command(command) is False

    def test_real_operator_next_to_a_quoted_one_is_still_detected(self) -> None:
        """Quoting one operator does not hide another."""
        command = "convert 'a > b.png' out.png && mv out.png final.png"

        assert CommandParser.is_shell_command(command) is True

    def test_fallback_looks_for_the_plain_operator_list(self) -> None:
        """If the main analysis fails the broader operator list decides."""
        assert CommandParser.is_shell_command(FlakyCommand("echo hi>out")) is True

    def test_fallback_without_any_operator_returns_false(self) -> None:
        """The fallback is not triggered by ordinary text."""
        assert CommandParser.is_shell_command(FlakyCommand("echo hi")) is False


class TestExtractToolsFromShell:
    """Tool name extraction for dependency checks."""

    def test_single_command(self) -> None:
        """Only the executable is returned, not its arguments."""
        command = "ffmpeg -i input.mp4 output.mp3"

        assert CommandParser.extract_tools_from_shell(command) == ["ffmpeg"]

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("ffmpeg -i a b && rm temp.mp4", ["ffmpeg", "rm"]),
            ("tar -cf - . | lzma -c > out.tar.lzma", ["tar", "lzma"]),
            ("convert a b || echo failed", ["convert", "echo"]),
            ("cd /tmp/x && tar -cf - . | lzop -c", ["cd", "tar", "lzop"]),
            ("a && b || c | d", ["a", "b", "c", "d"]),
            ("rpm2cpio in.rpm | cpio -idmv -D /tmp/x", ["rpm2cpio", "cpio"]),
        ],
        ids=["and", "pipe", "or", "mixed-three-steps", "all-operators", "rpm"],
    )
    def test_chained_commands(self, command: str, expected: List[str]) -> None:
        """Every step contributes its executable."""
        assert CommandParser.extract_tools_from_shell(command) == expected

    @pytest.mark.parametrize(
        "command", ["  ffmpeg -i a b", "\tffmpeg -i a b", "   ffmpeg"]
    )
    def test_leading_whitespace_is_ignored(self, command: str) -> None:
        """Indentation before the first tool does not matter."""
        assert CommandParser.extract_tools_from_shell(command) == ["ffmpeg"]

    @pytest.mark.parametrize(
        "tool_name",
        ["ebook-convert", "pdf_tool", "7z", "x264", "my-tool_2", "A1", "genisoimage"],
    )
    def test_names_with_dashes_underscores_and_digits(self, tool_name: str) -> None:
        """Typical tool names are returned whole."""
        command = f"{tool_name} --version && {tool_name} -h"

        assert CommandParser.extract_tools_from_shell(command) == [tool_name, tool_name]

    def test_whitespace_around_operators_is_flexible(self) -> None:
        """Spaces, tabs and none at all are accepted after an operator."""
        command = "a &&b &&\tc |d"

        assert CommandParser.extract_tools_from_shell(command) == ["a", "b", "c", "d"]

    @pytest.mark.parametrize("command", ["", "   ", "&&", "| |", "&& ||"])
    def test_commands_without_tools(self, command: str) -> None:
        """Nothing that looks like a tool name gives an empty list."""
        assert CommandParser.extract_tools_from_shell(command) == []

    def test_shipped_shell_rule_reports_both_tools(self) -> None:
        """The compressed tar rule needs ``tar`` and ``lzma``."""
        command = CommandParser.format_template(
            "tar -cf - . | lzma -c > '{output}'",
            output_file=Path("/data/out/a.tar.lzma"),
        )

        assert CommandParser.extract_tools_from_shell(command) == ["tar", "lzma"]

    def test_pipe_inside_a_quoted_file_name_is_not_a_pipeline(self) -> None:
        """Only the real executable is reported for a name such as ``A | B``."""
        command = "ffmpeg -i 'Artist | Title.mp3' out.mp3"

        assert CommandParser.extract_tools_from_shell(command) == ["ffmpeg"]

    def test_double_quoted_pipe_is_not_a_pipeline(self) -> None:
        """Double quotes protect the pipe as well."""
        command = 'ffmpeg -i "Artist | Title.mp3" out.mp3'

        assert CommandParser.extract_tools_from_shell(command) == ["ffmpeg"]

    def test_chain_separator_inside_a_quoted_file_name_is_not_a_chain(self) -> None:
        """A quoted ``&&`` does not start another command."""
        command = "convert 'Tom && Jerry.jpg' out.png"

        assert CommandParser.extract_tools_from_shell(command) == ["convert"]

    def test_absolute_path_executable_is_reported(self) -> None:
        """A command given by absolute path still names its tool."""
        tools = CommandParser.extract_tools_from_shell("/usr/bin/ffmpeg -i a b")

        assert [Path(tool).name for tool in tools] == ["ffmpeg"]

    def test_absolute_path_executable_after_an_operator_is_reported(self) -> None:
        """Absolute paths are recognised in later steps as well."""
        tools = CommandParser.extract_tools_from_shell("cd /tmp && /usr/bin/zip -r a .")

        assert [Path(tool).name for tool in tools] == ["cd", "zip"]


class TestSplitChainedCommands:
    """Splitting multi-step command strings."""

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("a && b", ["a", "b"]),
            ("a && b && c", ["a", "b", "c"]),
            ("  a  &&   b  ", ["a", "b"]),
            ("ffmpeg -i x y && lame y z", ["ffmpeg -i x y", "lame y z"]),
            ("a&&b", ["a&&b"]),
            ("a &&b", ["a &&b"]),
            ("a&& b", ["a&& b"]),
        ],
        ids=[
            "two",
            "three",
            "stripped",
            "with-arguments",
            "no-spaces",
            "space-before-only",
            "space-after-only",
        ],
    )
    def test_splits_on_and_surrounded_by_spaces(
        self, command: str, expected: List[str]
    ) -> None:
        """Only `` && `` separates steps and every step is stripped."""
        assert CommandParser.split_chained_commands(command) == expected

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("ffmpeg -i a b", ["ffmpeg -i a b"]),
            ("  ffmpeg -i a b  ", ["ffmpeg -i a b"]),
            ("", [""]),
            ("   ", [""]),
        ],
        ids=["plain", "padded", "empty", "blank"],
    )
    def test_command_without_separator_is_returned_whole(
        self, command: str, expected: List[str]
    ) -> None:
        """A single command comes back as a one-item list."""
        assert CommandParser.split_chained_commands(command) == expected

    def test_empty_parts_are_kept_as_empty_strings(self) -> None:
        """Callers decide what to do with empty steps."""
        assert CommandParser.split_chained_commands("a &&  && b") == ["a", "", "b"]
        assert CommandParser.split_chained_commands(" && ") == ["", ""]

    def test_separator_inside_a_quoted_argument_does_not_split(self) -> None:
        """A quoted ``&&`` belongs to the argument."""
        command = "convert 'Tom && Jerry.jpg' out.png"

        assert CommandParser.split_chained_commands(command) == [command]


class TestParseCommand:
    """Conversion of command strings into argument vectors."""

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("ls -la", ["ls", "-la"]),
            ("ffmpeg -i 'a b.mp4' out.mp3", ["ffmpeg", "-i", "a b.mp4", "out.mp3"]),
            ('echo "c d" e\\ f', ["echo", "c d", "e f"]),
            ("  ls   -la  ", ["ls", "-la"]),
            ("convert 'it'\"'\"'s.jpg' b", ["convert", "it's.jpg", "b"]),
            ("mv 'a;b' c", ["mv", "a;b", "c"]),
        ],
        ids=[
            "simple",
            "quoted-space",
            "double-quotes-and-escape",
            "padded",
            "apostrophe",
            "semicolon",
        ],
    )
    def test_plain_commands_are_split_like_a_shell_would(
        self, command: str, expected: List[str]
    ) -> None:
        """Plain commands become argument vectors without a shell."""
        assert CommandParser.parse_command(command) == (expected, False)

    @pytest.mark.parametrize(
        ("command", "expected_tool"),
        [
            ("tar -cf - . | lzma -c > out.tar.lzma", "tar"),
            ("echo hello > file.txt", "echo"),
            ("   cat in.txt | sort", "cat"),
            ("a && b", "a"),
            ("cat << EOF", "cat"),
        ],
        ids=["pipeline", "redirect", "indented", "and", "here-document"],
    )
    def test_shell_commands_return_the_first_tool_and_the_full_string(
        self, command: str, expected_tool: str
    ) -> None:
        """Shell commands are passed on whole, labelled with their first word."""
        assert CommandParser.parse_command(command) == ([expected_tool, command], True)

    @pytest.mark.parametrize(
        "command", ["", "   ", "\t\n"], ids=["empty", "spaces", "whitespace"]
    )
    def test_empty_commands_give_an_empty_vector(self, command: str) -> None:
        """Nothing to run means an empty vector and no shell."""
        assert CommandParser.parse_command(command) == ([], False)

    def test_unbalanced_quote_in_a_plain_command_raises(self) -> None:
        """``shlex`` errors are not swallowed."""
        with pytest.raises(ValueError, match="No closing quotation"):
            CommandParser.parse_command("echo 'unterminated")

    def test_shell_commands_are_not_tokenised(self) -> None:
        """The shell branch never runs ``shlex``, so odd quoting is passed on."""
        command = "echo 'unterminated | cat"

        assert CommandParser.parse_command(command) == (["echo", command], True)


class TestFormatTemplate:
    """Placeholder substitution."""

    def test_input_placeholders(self) -> None:
        """``input``, ``input_name`` and ``input_stem`` come from the input file."""
        result = CommandParser.format_template(
            "{input}|{input_name}|{input_stem}",
            input_file=Path("/data/in/archive.tar.gz"),
        )

        assert result == "/data/in/archive.tar.gz|archive.tar.gz|archive.tar"

    def test_output_placeholders(self) -> None:
        """``output`` and ``output_dir`` come from the output file."""
        result = CommandParser.format_template(
            "{output}|{output_dir}", output_file=Path("/data/out/photo.png")
        )

        assert result == "/data/out/photo.png|/data/out"

    def test_temporary_placeholders(self) -> None:
        """``temp_file`` and ``temp_dir`` come from their arguments."""
        result = CommandParser.format_template(
            "{temp_file}|{temp_dir}",
            temp_file=Path("/tmp/work.tmp"),
            temp_dir=Path("/tmp/work"),
        )

        assert result == "/tmp/work.tmp|/tmp/work"

    def test_every_placeholder_in_one_template(self) -> None:
        """All seven built-in placeholders can be mixed."""
        result = CommandParser.format_template(
            "{input} {input_name} {input_stem} {output} {output_dir} "
            "{temp_file} {temp_dir}",
            input_file=SOURCE_FILE,
            output_file=TARGET_FILE,
            temp_file=Path("/tmp/x.tmp"),
            temp_dir=Path("/tmp/x"),
        )

        assert result == (
            "/data/in/photo.jpg photo.jpg photo /data/out/photo.png /data/out "
            "/tmp/x.tmp /tmp/x"
        )

    def test_extra_keyword_arguments_are_substituted(self) -> None:
        """Custom placeholders use the keyword name."""
        result = CommandParser.format_template(
            "libreoffice --convert-to {format} '{input}'",
            input_file=SOURCE_FILE,
            format="pdf",
        )

        assert result == "libreoffice --convert-to pdf '/data/in/photo.jpg'"

    def test_path_keyword_arguments_are_converted_to_text(self) -> None:
        """``Path`` values become plain strings."""
        result = CommandParser.format_template("cd {where}", where=Path("/a b/c"))

        assert result == "cd /a b/c"

    def test_other_keyword_values_are_converted_to_text(self) -> None:
        """Numbers and similar values are formatted with ``str``."""
        result = CommandParser.format_template(
            "-q {quality} -r {rate}", quality=90, rate=1.5
        )

        assert result == "-q 90 -r 1.5"

    def test_keyword_arguments_override_derived_values(self) -> None:
        """An explicit keyword wins over the value derived from a file."""
        result = CommandParser.format_template(
            "{output_dir}", output_file=TARGET_FILE, output_dir="/other"
        )

        assert result == "/other"

    def test_placeholders_without_a_value_are_left_untouched(self) -> None:
        """Missing values keep the placeholder text."""
        result = CommandParser.format_template(
            "{input} {temp_dir} {temp_file} {output}", input_file=SOURCE_FILE
        )

        assert result == "/data/in/photo.jpg {temp_dir} {temp_file} {output}"

    def test_repeated_placeholders_are_all_replaced(self) -> None:
        """Every occurrence is substituted."""
        result = CommandParser.format_template(
            "cp '{input}' '{input}.bak' && echo {input_stem} {input_stem}",
            input_file=SOURCE_FILE,
        )

        assert result == (
            "cp '/data/in/photo.jpg' '/data/in/photo.jpg.bak' && echo photo photo"
        )

    def test_adjacent_placeholders(self) -> None:
        """Placeholders without anything between them are replaced independently."""
        result = CommandParser.format_template(
            "{input}{output}{input_stem}",
            input_file=Path("/i/a.jpg"),
            output_file=Path("/o/b.png"),
        )

        assert result == "/i/a.jpg/o/b.pnga"

    def test_unknown_braces_are_left_untouched(self) -> None:
        """Python dict literals and similar text survive the substitution."""
        template = "python3 -c \"d={'a': 1}; print(d['a'], {})\" '{input}'"

        result = CommandParser.format_template(template, input_file=SOURCE_FILE)

        assert result == (
            "python3 -c \"d={'a': 1}; print(d['a'], {})\" '/data/in/photo.jpg'"
        )

    def test_unknown_placeholder_is_left_untouched_next_to_known_ones(self) -> None:
        """Only known names are replaced."""
        result = CommandParser.format_template(
            "{input} {unknown} {format}", input_file=SOURCE_FILE
        )

        assert result == "/data/in/photo.jpg {unknown} {format}"

    def test_empty_arguments_return_the_template_unchanged(self) -> None:
        """Without any value there is nothing to substitute."""
        template = "convert '{input}' '{output}'"

        assert CommandParser.format_template(template) == template

    def test_template_without_placeholders_is_returned_unchanged(self) -> None:
        """Values that match nothing leave the template alone."""
        template = "ffmpeg -version"

        result = CommandParser.format_template(template, input_file=SOURCE_FILE)

        assert result == template

    def test_empty_template(self) -> None:
        """An empty template stays empty."""
        assert CommandParser.format_template("", input_file=SOURCE_FILE) == ""

    def test_value_that_looks_like_a_placeholder_is_not_substituted_again(self) -> None:
        """Substitution is a single pass."""
        result = CommandParser.format_template(
            "{input} {output}",
            input_file=Path("/data/{output}/a.jpg"),
            output_file=Path("/o/b.png"),
        )

        assert result == "/data/{output}/a.jpg /o/b.png"

    def test_formatting_does_not_modify_its_arguments(self) -> None:
        """Paths stay as they were."""
        source = Path("/data/in/it's.jpg")

        CommandParser.format_template("'{input}'", input_file=source)

        assert source == Path("/data/in/it's.jpg")


class TestSubstituteWithEscaping:
    """Context-aware escaping done by ``_substitute_with_escaping``."""

    def test_no_arguments_returns_the_template(self) -> None:
        """An empty mapping short-circuits."""
        assert CommandParser._substitute_with_escaping("echo {input}", {}) == (
            "echo {input}"
        )

    def test_no_matching_placeholder_returns_the_template(self) -> None:
        """A mapping that matches nothing short-circuits."""
        template = "echo {other}"

        assert CommandParser._substitute_with_escaping(template, {"input": "a"}) == (
            template
        )

    def test_apostrophe_is_escaped_for_the_single_quote_context(self) -> None:
        """A shell word in single quotes needs ``'"'"'`` for an apostrophe."""
        result = CommandParser._substitute_with_escaping(
            "cp '{input}' x", {"input": "/d/it's.jpg"}
        )

        assert result == "cp '/d/it'\"'\"'s.jpg' x"
        assert shlex.split(result) == ["cp", "/d/it's.jpg", "x"]

    def test_apostrophe_is_escaped_for_an_odd_double_quote_context(self) -> None:
        """Inside a double-quoted string the apostrophe gets a backslash."""
        result = CommandParser._substitute_with_escaping(
            "python3 -c \"open('{input}')\"", {"input": "/d/it's.jpg"}
        )

        assert result == "python3 -c \"open('/d/it\\'s.jpg')\""
        script = shlex.split(result)[2]
        assert python_string_literals(script) == ["/d/it's.jpg"]

    def test_quote_context_is_decided_for_every_occurrence(self) -> None:
        """The same key is escaped differently in different contexts."""
        template = "cp '{input}' \"{input}\" '{input}'"

        result = CommandParser._substitute_with_escaping(template, {"input": "it's"})

        assert result == "cp 'it'\"'\"'s' \"it\\'s\" 'it'\"'\"'s'"

    def test_context_is_counted_on_the_template_not_on_substituted_values(
        self,
    ) -> None:
        """Double quotes inside a value do not shift later placeholders."""
        source = 'say "hi".jpg'
        target = "it's.png"

        result = CommandParser._substitute_with_escaping(
            "convert '{input}' '{output}'", {"input": source, "output": target}
        )

        assert shlex.split(result) == ["convert", source, target]

    @pytest.mark.parametrize(
        "key",
        sorted(CommandParser._PATH_KEYS),
    )
    def test_every_path_key_is_escaped(self, key: str) -> None:
        """Placeholders that hold file system text are escaped."""
        result = CommandParser._substitute_with_escaping(
            f"echo '{{{key}}}'", {key: "it's"}
        )

        assert shlex.split(result) == ["echo", "it's"]

    def test_path_key_set(self) -> None:
        """The escaped keys are the seven built-in placeholders."""
        assert CommandParser._PATH_KEYS == frozenset(
            {
                "input",
                "input_name",
                "input_stem",
                "output",
                "output_dir",
                "temp_file",
                "temp_dir",
            }
        )

    @pytest.mark.parametrize(
        "template",
        ["echo '{format}'", "python3 -c \"print('{format}')\""],
        ids=["single-quote-context", "double-quote-context"],
    )
    def test_non_path_keys_are_inserted_verbatim(self, template: str) -> None:
        """Custom placeholders are the template author's responsibility."""
        result = CommandParser._substitute_with_escaping(template, {"format": "it's"})

        assert "it's" in result
        assert "'\"'\"'" not in result
        assert "\\'" not in result

    def test_value_without_apostrophe_is_not_changed(self) -> None:
        """Only apostrophes trigger escaping."""
        result = CommandParser._substitute_with_escaping(
            "echo '{input}'", {"input": "/d/a b (1) & c.jpg"}
        )

        assert result == "echo '/d/a b (1) & c.jpg'"

    @pytest.mark.parametrize(
        "key",
        ["a.b", "a+b", "a|b", "(x)", "[y]", "x*", "x?", "^x$", "a\\b", "x{2}"],
    )
    def test_keys_with_regex_characters_match_literally(self, key: str) -> None:
        """Keys are escaped before they are used in the search pattern."""
        template = f"<{{{key}}}> <{{aXb}}> <{{ab}}>"

        result = CommandParser._substitute_with_escaping(template, {key: "VALUE"})

        assert result == "<VALUE> <{aXb}> <{ab}>"

    @pytest.mark.parametrize(
        "value",
        ["a\\1b", "\\g<0>", "$1", ".*", "\\", "(?P<x>y)", "%s %d {0}"],
    )
    def test_values_with_regex_or_format_characters_are_inserted_verbatim(
        self, value: str
    ) -> None:
        """Replacement text is never interpreted."""
        result = CommandParser._substitute_with_escaping("[{key}]", {"key": value})

        assert result == f"[{value}]"

    def test_adjacent_placeholders_with_escaping(self) -> None:
        """Back-to-back placeholders keep their own context."""
        result = CommandParser._substitute_with_escaping(
            "'{input}{output}'", {"input": "a'b", "output": "c'd"}
        )

        assert shlex.split(result) == ["a'bc'd"]

    def test_placeholders_at_the_template_edges(self) -> None:
        """Placeholders at position zero and at the very end are replaced."""
        result = CommandParser._substitute_with_escaping(
            "{input} mid {output}", {"input": "a", "output": "b"}
        )

        assert result == "a mid b"

    def test_non_string_values_are_converted_to_text(self) -> None:
        """The mapping may hold numbers."""
        result = CommandParser._substitute_with_escaping(
            "-q {quality}", {"quality": 90}
        )

        assert result == "-q 90"

    @pytest.mark.parametrize(
        ("value", "expected_literal"),
        [
            ("it's", "it's"),
            ("cost $5", "cost $5"),
            ("100% done", "100% done"),
            ("a`b", "a`b"),
            ("résumé 日本語", "résumé 日本語"),
            ("[draft] v2", "[draft] v2"),
            ("R&D; plan | draft", "R&D; plan | draft"),
        ],
    )
    def test_python_script_context_preserves_ordinary_characters(
        self, value: str, expected_literal: str
    ) -> None:
        """Names that are safe inside a double-quoted Python snippet round-trip."""
        template = "python3 -c \"print(open('{input}').read())\""

        result = CommandParser._substitute_with_escaping(template, {"input": value})

        script = shlex.split(result)[2]
        assert python_string_literals(script) == [expected_literal]

    def test_backslash_in_a_name_survives_a_python_script_context(self) -> None:
        """A backslash must not become a Python escape sequence."""
        value = "/data/in/a\\nb.json"
        template = "python3 -c \"print(open('{input}').read())\""

        result = CommandParser._substitute_with_escaping(template, {"input": value})

        assert python_string_literals(shlex.split(result)[2]) == [value]


class TestAwkwardNameRoundTrip:
    """Ordinary but awkward names must reach the tool unchanged."""

    def test_single_quoted_template_round_trips_input_and_output(
        self, awkward_stem: str
    ) -> None:
        """``shlex.split`` of the formatted command gives back the exact paths."""
        source = Path("/data/in") / f"{awkward_stem}.jpg"
        target = Path("/data/out") / f"{awkward_stem}.png"

        command = CommandParser.format_template(
            "convert '{input}' '{output}'", input_file=source, output_file=target
        )

        assert shlex.split(command) == ["convert", str(source), str(target)]

    def test_name_placeholders_round_trip(self, awkward_stem: str) -> None:
        """``input_name`` and ``input_stem`` are safe in single quotes too."""
        source = Path("/data/in") / f"{awkward_stem}.jpg"

        command = CommandParser.format_template(
            "echo '{input_name}' '{input_stem}'", input_file=source
        )

        assert shlex.split(command) == ["echo", f"{awkward_stem}.jpg", awkward_stem]

    def test_directory_placeholders_round_trip(self, awkward_stem: str) -> None:
        """Awkward folder names work for the output and temporary placeholders."""
        folder = Path("/data") / awkward_stem

        command = CommandParser.format_template(
            "cd '{output_dir}' && ls '{temp_dir}' '{temp_file}'",
            output_file=folder / "out.png",
            temp_dir=folder / "work",
            temp_file=folder / "work.tmp",
        )

        assert shlex.split(command) == [
            "cd",
            str(folder),
            "&&",
            "ls",
            str(folder / "work"),
            str(folder / "work.tmp"),
        ]

    def test_chained_template_keeps_every_path(self, awkward_stem: str) -> None:
        """A multi-step template round-trips the paths in each step."""
        source = Path("/data/in") / f"{awkward_stem}.docx"
        target = Path("/data/out") / f"{awkward_stem}.pdf"
        work = Path("/tmp/work")

        command = CommandParser.format_template(
            "libreoffice --convert-to pdf --outdir '{temp_dir}' '{input}' "
            "&& mv '{temp_dir}/{input_stem}.pdf' '{output}'",
            input_file=source,
            output_file=target,
            temp_dir=work,
        )

        words = shlex.split(command)
        assert str(source) in words
        assert f"{work}/{awkward_stem}.pdf" in words
        assert str(target) in words

    @pytest.mark.parametrize("awkward_value", ["a b", "x;y", "100% (1)", "R&D"])
    def test_path_keyword_values_round_trip(self, awkward_value: str) -> None:
        """``Path`` keyword arguments are formatted like text."""
        location = Path("/data") / awkward_value

        command = CommandParser.format_template("ls '{where}'", where=location)

        assert shlex.split(command) == ["ls", str(location)]

    def test_python_script_context_round_trips_awkward_names(
        self, awkward_stem: str
    ) -> None:
        """Names inside the double-quoted Python snippet reach the script intact."""
        source = Path("/data/in") / f"{awkward_stem}.json"
        template = "python3 -c \"print(open('{input}').read())\""

        command = CommandParser.format_template(template, input_file=source)

        argument_vector = shlex.split(command)
        assert python_string_literals(argument_vector[2]) == [str(source)]


class TestInstanceUse:
    """The helpers are static, so an instance behaves like the class."""

    def test_static_helpers_work_on_an_instance(self) -> None:
        """Documented usage creates a parser object first."""
        parser = CommandParser()

        assert parser.is_shell_command("a && b") is True
        assert parser.split_chained_commands("a && b") == ["a", "b"]
        assert parser.extract_tools_from_shell("a | b") == ["a", "b"]
