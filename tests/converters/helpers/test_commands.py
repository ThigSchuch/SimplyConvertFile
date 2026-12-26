"""Tests for command tokenizing, steps and command templates."""

import ast
import shlex
from pathlib import Path
from typing import Dict, List

import pytest

from simplyconvertfile.converters.helpers.commands import (
    CommandTemplate,
    Step,
    Token,
    split_steps,
    tokenize,
)

OPERATORS = ["&&", "||", "|", ";", ">>", ">", "<<", "<"]


def words(command: str) -> List[str]:
    """Return the text of every token of a command line.

    Args:
        command: Command line to tokenize.

    Returns:
        List[str]: Token texts, operators included.
    """
    return [token.text for token in tokenize(command)]


def render(template: str, **values: str) -> List[Step]:
    """Parse a template and fill in the given placeholder values.

    Args:
        template: Command template.
        **values: Value of each placeholder.

    Returns:
        List[Step]: The rendered steps.
    """
    return CommandTemplate.parse(template).render(values)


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


class TestTokenize:
    """Splitting a command line into words and operators."""

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            pytest.param("ls -la", ["ls", "-la"], id="plain"),
            pytest.param("  ls   -la  ", ["ls", "-la"], id="extra-spaces"),
            pytest.param(
                "ls\t-la\n/tmp", ["ls", "-la", "/tmp"], id="tabs-and-newlines"
            ),
            pytest.param("", [], id="empty"),
            pytest.param("   ", [], id="blank"),
            pytest.param("echo 'a b'", ["echo", "a b"], id="single-quotes"),
            pytest.param('echo "a b"', ["echo", "a b"], id="double-quotes"),
            pytest.param("echo ''", ["echo", ""], id="empty-quoted-word"),
            pytest.param("echo a\\ b", ["echo", "a b"], id="escaped-space"),
            pytest.param("-o'/tmp/x y/'", ["-o/tmp/x y/"], id="quote-inside-word"),
            pytest.param("'a'\"b\"c", ["abc"], id="adjacent-quotes"),
            pytest.param("echo 'it'\"'\"'s'", ["echo", "it's"], id="apostrophe-idiom"),
        ],
    )
    def test_quoting(self, command: str, expected: List[str]) -> None:
        """Quotes group words and are removed from the result."""
        assert words(command) == expected

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            pytest.param('echo "a\\"b"', ["echo", 'a"b'], id="escaped-quote"),
            pytest.param('echo "a\\\\b"', ["echo", "a\\b"], id="escaped-backslash"),
            pytest.param('echo "a\\$b"', ["echo", "a$b"], id="escaped-dollar"),
            pytest.param('echo "a\\nb"', ["echo", "a\\nb"], id="other-backslash-kept"),
            pytest.param("echo 'a\\nb'", ["echo", "a\\nb"], id="single-quote-literal"),
        ],
    )
    def test_backslashes_inside_quotes(self, command: str, expected: List[str]) -> None:
        """Only a few characters can be escaped inside double quotes."""
        assert words(command) == expected

    @pytest.mark.parametrize("operator", OPERATORS)
    def test_unquoted_operator_is_an_operator_token(self, operator: str) -> None:
        """Operators are told apart from words."""
        tokens = tokenize(f"a {operator} b")

        assert tokens == [Token("a"), Token(operator, is_operator=True), Token("b")]

    @pytest.mark.parametrize("operator", OPERATORS)
    def test_operator_without_spaces_is_still_an_operator(self, operator: str) -> None:
        """Like in a shell, operators need no surrounding blanks."""
        tokens = tokenize(f"a{operator}b")

        assert tokens == [Token("a"), Token(operator, is_operator=True), Token("b")]

    @pytest.mark.parametrize("operator", OPERATORS)
    @pytest.mark.parametrize("quote", ["'", '"'])
    def test_quoted_operator_is_plain_text(self, operator: str, quote: str) -> None:
        """An operator inside quotes is part of a word, never a separator."""
        tokens = tokenize(f"echo {quote}a {operator} b{quote}")

        assert tokens == [Token("echo"), Token(f"a {operator} b")]

    @pytest.mark.parametrize("operator", OPERATORS)
    def test_escaped_operator_is_plain_text(self, operator: str) -> None:
        """A backslash makes the next character plain text."""
        escaped = "\\".join(operator)

        assert tokenize(f"echo \\{escaped}") == [Token("echo"), Token(operator)]

    def test_longest_operator_wins(self) -> None:
        """``&&`` is one token, not two, and ``>>`` is not ``>`` twice."""
        assert [token.text for token in tokenize("a && b >> c")] == [
            "a",
            "&&",
            "b",
            ">>",
            "c",
        ]

    def test_single_ampersand_is_not_an_operator(self) -> None:
        """Backgrounding is not supported, so ``&`` stays text."""
        assert tokenize("tar & jerry") == [Token("tar"), Token("&"), Token("jerry")]

    @pytest.mark.parametrize("command", ["echo 'open", 'echo "open', 'echo "a\\"'])
    def test_unclosed_quote_raises(self, command: str) -> None:
        """A quote that never closes is an error, not a silent word."""
        with pytest.raises(ValueError, match="No closing quotation"):
            tokenize(command)

    def test_trailing_backslash_raises(self) -> None:
        """A backslash needs a character to escape."""
        with pytest.raises(ValueError, match="No escaped character"):
            tokenize("echo a\\")

    @pytest.mark.parametrize("word", ["$HOME", "~", "*.png", "$(date)", "`date`", "#x"])
    def test_nothing_is_expanded(self, word: str) -> None:
        """Variables, globs, substitutions and ``~`` stay literal."""
        assert words(f"echo {word}") == ["echo", word]

    def test_unicode_survives(self) -> None:
        """Non-ASCII names are not touched."""
        assert words("echo 'Müller 日本語'") == ["echo", "Müller 日本語"]


class TestStep:
    """The step value: argv, operators, shell need and display."""

    def test_from_argv_never_creates_operators(self) -> None:
        """Every element is a plain word, even if it looks like an operator."""
        step = Step.from_argv(["echo", "&&", "|", ">"])

        assert step.argv == ["echo", "&&", "|", ">"]
        assert step.uses_shell is False

    def test_from_argv_converts_elements_to_text(self) -> None:
        """Path objects and numbers are accepted."""
        step = Step.from_argv(["convert", Path("/a/b.png"), 90])  # type: ignore[list-item]

        assert step.argv == ["convert", "/a/b.png", "90"]

    def test_parse_reads_one_command_line(self) -> None:
        """``parse`` tokenizes with the shell rules."""
        step = Step.parse("tar -cf - . | lzma -c > 'out file.lzma'")

        assert step.argv == [
            "tar",
            "-cf",
            "-",
            ".",
            "|",
            "lzma",
            "-c",
            ">",
            "out file.lzma",
        ]

    def test_parse_rejects_an_unclosed_quote(self) -> None:
        """Parse errors surface as ``ValueError``."""
        with pytest.raises(ValueError):
            Step.parse("echo 'x")

    @pytest.mark.parametrize("operator", ["|", "||", "&&", ";", ">", ">>", "<", "<<"])
    def test_a_step_with_an_operator_uses_the_shell(self, operator: str) -> None:
        """Pipes, redirects and sequencing need a shell."""
        assert Step.parse(f"a {operator} b").uses_shell is True

    def test_a_quoted_operator_does_not_need_the_shell(self) -> None:
        """Operator characters inside a word are plain arguments."""
        assert Step.parse("echo '|' '&&' '>'").uses_shell is False

    def test_commands_split_a_pipeline(self) -> None:
        """Each side of a pipe is its own command."""
        step = Step.parse("rpm2cpio 'a b.rpm' | cpio -idmv -D /tmp/x")

        assert step.commands == [
            ["rpm2cpio", "a b.rpm"],
            ["cpio", "-idmv", "-D", "/tmp/x"],
        ]

    @pytest.mark.parametrize("operator", ["&&", "||", ";"])
    def test_commands_split_sequences(self, operator: str) -> None:
        """Sequencing operators separate commands too."""
        assert Step.parse(f"a 1 {operator} b 2").commands == [["a", "1"], ["b", "2"]]

    @pytest.mark.parametrize("operator", [">", ">>", "<", "<<"])
    def test_redirect_target_is_not_a_command_word(self, operator: str) -> None:
        """The file after a redirect belongs to the shell, not to the command."""
        step = Step.parse(f"cat 'in file' {operator} 'out file'")

        assert step.commands == [["cat", "in file"]]

    def test_commands_skip_empty_segments(self) -> None:
        """A leading, trailing or doubled operator makes no empty command."""
        assert Step.parse("| a ; ; b |").commands == [["a"], ["b"]]

    def test_executables_are_the_first_word_of_each_command(self) -> None:
        """``executables`` feeds the dependency check."""
        step = Step.parse("tar -cf - . | lzma -c > out && ls")

        assert step.executables == ["tar", "lzma", "ls"]

    def test_executables_of_an_empty_step(self) -> None:
        """An empty step runs nothing."""
        assert Step(()).executables == []

    def test_command_line_quotes_words_and_keeps_operators(self) -> None:
        """The line can be pasted into a shell and means the same thing."""
        step = Step.parse("tar -cf - . | lzma -c > 'my out.lzma'")

        assert step.command_line == "tar -cf - . | lzma -c > 'my out.lzma'"

    @pytest.mark.parametrize(
        "argv",
        [
            ["echo", "plain"],
            ["echo", "a b", "it's", 'say "hi"', "$5", "a;b", "a|b", "a&&b", ""],
            ["echo", "Müller 日本語", "line\nbreak", "tab\there"],
        ],
    )
    def test_command_line_round_trips_through_a_shell_parser(
        self, argv: List[str]
    ) -> None:
        """Whatever the words contain, splitting the line gives them back."""
        step = Step.from_argv(argv)

        assert shlex.split(step.command_line) == argv
        assert Step.parse(step.command_line).argv == argv

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("cd /tmp/x", True),
            ("cd '/tmp/x y'", True),
            ("cd", False),
            ("cd a b", False),
            ("ls /tmp", False),
            ("cd /tmp | cat", False),
        ],
    )
    def test_change_directory_step(self, command: str, expected: bool) -> None:
        """Only a plain ``cd <directory>`` is recognised."""
        assert Step.parse(command).is_change_directory is expected

    def test_steps_are_immutable_values(self) -> None:
        """Equal steps compare equal and cannot be edited."""
        assert Step.parse("a b") == Step.from_argv(["a", "b"])
        with pytest.raises(AttributeError):
            Step.parse("a b").tokens = ()  # type: ignore[misc]


class TestSplitSteps:
    """Splitting tokens at ``&&``."""

    def test_splits_at_every_chain_operator(self) -> None:
        """Each ``&&`` starts a new step."""
        steps = split_steps(tokenize("a 1 && b 2 && c 3"))

        assert [step.argv for step in steps] == [["a", "1"], ["b", "2"], ["c", "3"]]

    def test_other_operators_stay_inside_the_step(self) -> None:
        """Pipes and redirects belong to one step."""
        steps = split_steps(tokenize("a | b > out && c"))

        assert [step.argv for step in steps] == [["a", "|", "b", ">", "out"], ["c"]]

    def test_quoted_chain_operator_does_not_split(self) -> None:
        """A name containing ``&&`` is one argument."""
        steps = split_steps(tokenize("echo 'a && b' && ls"))

        assert [step.argv for step in steps] == [["echo", "a && b"], ["ls"]]

    def test_empty_steps_are_dropped(self) -> None:
        """Leading, trailing and doubled ``&&`` create nothing."""
        steps = split_steps(tokenize("&& a &&  && b &&"))

        assert [step.argv for step in steps] == [["a"], ["b"]]

    def test_nothing_gives_no_steps(self) -> None:
        """An empty line has no step."""
        assert split_steps([]) == []


class TestCommandTemplateParse:
    """Reading a template once."""

    def test_string_template_is_one_step(self) -> None:
        """A plain command is a single step."""
        template = CommandTemplate.parse("convert '{input}' '{output}'")

        assert [step.argv for step in template.render({})] == [
            ["convert", "{input}", "{output}"]
        ]

    def test_list_template_is_one_step_per_line(self) -> None:
        """A list runs its lines in order."""
        template = CommandTemplate.parse(["a '{input}'", "b '{output}'"])

        assert [step.argv for step in template.render({})] == [
            ["a", "{input}"],
            ["b", "{output}"],
        ]

    def test_chain_operator_inside_a_line_splits_it(self) -> None:
        """``&&`` in a line behaves like two lines."""
        template = CommandTemplate.parse(["a 1 && b 2", "c 3"])

        assert [step.argv for step in template.render({})] == [
            ["a", "1"],
            ["b", "2"],
            ["c", "3"],
        ]

    def test_blank_template_has_no_steps(self) -> None:
        """Nothing to run."""
        assert CommandTemplate.parse("   ").render({}) == []
        assert CommandTemplate.parse([]).render({}) == []

    def test_unclosed_quote_raises(self) -> None:
        """The template cannot be used."""
        with pytest.raises(ValueError):
            CommandTemplate.parse("echo '{input}")

    def test_placeholders_are_collected_from_every_step(self) -> None:
        """``placeholders`` lists each name once."""
        template = CommandTemplate.parse(
            [
                "a '{input}' -o '{temp_dir}'",
                "mv '{temp_dir}/{input_stem}.pdf' '{output}'",
            ]
        )

        assert template.placeholders == {"input", "temp_dir", "input_stem", "output"}

    def test_uses_tells_whether_a_placeholder_is_present(self) -> None:
        """``uses`` is what decides whether a temporary file is created."""
        template = CommandTemplate.parse("a '{temp_file}' '{output}'")

        assert template.uses("temp_file") is True
        assert template.uses("temp_dir") is False

    def test_placeholder_inside_a_quoted_operator_is_still_found(self) -> None:
        """Placeholders are read from words, whatever their quoting."""
        assert CommandTemplate.parse("echo '{a} | {b}'").placeholders == {"a", "b"}

    def test_operator_tokens_have_no_placeholders(self) -> None:
        """Only words can be placeholders."""
        assert CommandTemplate.parse("a | b").placeholders == frozenset()


class TestCommandTemplateRender:
    """Filling a parsed template with values."""

    VALUES: Dict[str, str] = {
        "input": "/data/in/photo.jpg",
        "output": "/data/out/p.png",
    }

    def test_placeholders_are_replaced(self) -> None:
        """Every known placeholder becomes its value."""
        steps = render("convert '{input}' '{output}'", **self.VALUES)

        assert steps[0].argv == ["convert", "/data/in/photo.jpg", "/data/out/p.png"]

    def test_the_template_can_be_rendered_again_with_other_values(self) -> None:
        """Rendering does not change the parsed template."""
        template = CommandTemplate.parse("cp '{input}' '{output}'")

        first = template.render({"input": "a", "output": "b"})
        second = template.render({"input": "c", "output": "d"})

        assert first[0].argv == ["cp", "a", "b"]
        assert second[0].argv == ["cp", "c", "d"]

    def test_repeated_placeholders_are_all_replaced(self) -> None:
        """The same name can appear many times."""
        steps = render("echo '{input}' '{input}' x-{input}", input="A")

        assert steps[0].argv == ["echo", "A", "A", "x-A"]

    def test_adjacent_placeholders_form_one_word(self) -> None:
        """``{a}{b}`` is a single argument."""
        steps = render("echo '{input_stem}.{format}'", input_stem="doc", format="pdf")

        assert steps[0].argv == ["echo", "doc.pdf"]

    def test_placeholder_without_a_value_is_left_alone(self) -> None:
        """Unknown names reach the tool untouched, like braces in scripts."""
        steps = render("echo '{input}' '{missing}'", input="A")

        assert steps[0].argv == ["echo", "A", "{missing}"]

    def test_braces_that_are_not_placeholders_are_left_alone(self) -> None:
        """``awk '{print $1}'`` keeps its braces."""
        steps = render("awk '{print $1}' '{input}'", input="A")

        assert steps[0].argv == ["awk", "{print $1}", "A"]

    def test_without_values_the_steps_are_unchanged(self) -> None:
        """An empty mapping renders nothing."""
        assert render("echo '{input}'")[0].argv == ["echo", "{input}"]

    def test_a_value_that_looks_like_a_placeholder_is_not_replaced_again(self) -> None:
        """Substituted text is never scanned."""
        steps = render("echo '{input}' '{output}'", input="{output}", output="B")

        assert steps[0].argv == ["echo", "{output}", "B"]

    @pytest.mark.parametrize("name", ["a.b", "a+b", "a|b", "a(b)", "a[b]"])
    def test_names_with_regex_characters_match_literally(self, name: str) -> None:
        """Placeholder names are not patterns."""
        steps = render(f"echo '{{{name}}}' '{{axb}}'", **{name: "V"})

        assert steps[0].argv == ["echo", "V", "{axb}"]

    @pytest.mark.parametrize("value", ["\\1", "\\g<0>", "$&", "{input}", "%s", "{0}"])
    def test_special_looking_values_are_inserted_verbatim(self, value: str) -> None:
        """Values are text, never replacement patterns."""
        assert render("echo '{input}'", input=value)[0].argv == ["echo", value]

    def test_operators_are_kept_between_the_filled_words(self) -> None:
        """A pipeline keeps its operators and gets its values."""
        steps = render("tar -cf - . | lzma -c > '{output}'", output="/o/x y.lzma")

        assert steps[0].tokens[-2:] == (
            Token(">", is_operator=True),
            Token("/o/x y.lzma"),
        )
        assert steps[0].uses_shell is True

    def test_a_value_with_an_operator_stays_a_plain_word(self) -> None:
        """A file called ``a | b`` cannot become a pipe."""
        steps = render("echo '{input}'", input="a | b && c > d")

        assert steps[0].uses_shell is False
        assert steps[0].commands == [["echo", "a | b && c > d"]]

    def test_a_value_with_a_chain_operator_does_not_add_a_step(self) -> None:
        """Rendering never changes the number of steps."""
        steps = render("echo '{input}' && ls", input="a && rm -rf /")

        assert [step.argv for step in steps] == [["echo", "a && rm -rf /"], ["ls"]]

    def test_values_round_trip_through_the_shell_line(self) -> None:
        """What the shell would run has the same words as the argument list."""
        steps = render("tar -cf - . | lzma -c > '{output}'", output="it's (a) $5.lzma")

        assert shlex.split(steps[0].command_line)[-1] == "it's (a) $5.lzma"


class TestAwkwardNames:
    """Ordinary but awkward names must reach the tool unchanged."""

    def test_input_and_output(self, awkward_stem: str) -> None:
        """Each path is exactly one argument."""
        source = Path("/data/in") / f"{awkward_stem}.jpg"
        target = Path("/data/out") / f"{awkward_stem}.png"

        steps = render(
            "convert '{input}' '{output}'", input=str(source), output=str(target)
        )

        assert steps[0].argv == ["convert", str(source), str(target)]

    def test_name_placeholders(self, awkward_stem: str) -> None:
        """``input_name`` and ``input_stem`` work too."""
        steps = render(
            "echo '{input_name}' '{input_stem}'",
            input_name=f"{awkward_stem}.jpg",
            input_stem=awkward_stem,
        )

        assert steps[0].argv == ["echo", f"{awkward_stem}.jpg", awkward_stem]

    def test_directory_placeholders_in_a_chain(self, awkward_stem: str) -> None:
        """Awkward folder names keep each step apart."""
        folder = f"/data/{awkward_stem}"

        steps = render(
            "cd '{output_dir}' && ls '{temp_dir}' '{temp_file}'",
            output_dir=folder,
            temp_dir=f"{folder}/work",
            temp_file=f"{folder}/work.tmp",
        )

        assert [step.argv for step in steps] == [
            ["cd", folder],
            ["ls", f"{folder}/work", f"{folder}/work.tmp"],
        ]

    def test_a_pipeline_keeps_the_names_whole(self, awkward_stem: str) -> None:
        """Quoting the shell line is exact for every awkward name."""
        output = f"/data/out/{awkward_stem}.lzma"

        steps = render("tar -cf - . | lzma -c > '{output}'", output=output)

        assert shlex.split(steps[0].command_line)[-1] == output
        assert steps[0].commands == [["tar", "-cf", "-", "."], ["lzma", "-c"]]


class TestPythonScriptContext:
    """Values inside the script of ``python -c`` are escaped for Python."""

    TEMPLATE = "python3 -c \"print(open('{input}').read())\""

    @pytest.mark.parametrize(
        "value",
        [
            "it's",
            'say "hi"',
            "cost $5",
            "100% done",
            "a`b",
            "résumé 日本語",
            "[draft] v2",
            "R&D; plan | draft",
            "/data/in/a\\nb.json",
            "trailing backslash\\",
            "both ' and \" and \\",
        ],
    )
    def test_the_script_sees_the_exact_value(self, value: str) -> None:
        """The string literal in the script evaluates to the original name."""
        step = render(self.TEMPLATE, input=value)[0]

        script = step.argv[2]
        assert python_string_literals(script) == [value]

    def test_every_awkward_name_survives(self, awkward_stem: str) -> None:
        """The shared awkward names also round-trip."""
        source = f"/data/in/{awkward_stem}.json"

        script = render(self.TEMPLATE, input=source)[0].argv[2]

        assert python_string_literals(script) == [source]

    def test_a_line_break_in_a_name_cannot_end_the_literal(self) -> None:
        """Newlines become escapes, so the script still parses."""
        script = render(self.TEMPLATE, input="a\nb\rc")[0].argv[2]

        assert python_string_literals(script) == ["a\nb\rc"]

    def test_double_quoted_literals_are_safe_too(self) -> None:
        """Both quote styles are escaped."""
        template = "python3 -c 'print(open(\"{input}\").read())'"

        script = render(template, input="a\"b'c")[0].argv[2]

        assert python_string_literals(script) == ["a\"b'c"]

    @pytest.mark.parametrize(
        "executable", ["python", "python3", "python3.12", "/usr/bin/python3"]
    )
    def test_any_python_interpreter_is_recognised(self, executable: str) -> None:
        """The version suffix and the directory do not matter."""
        step = render(f"{executable} -c \"x = '{{input}}'\"", input="it's")[0]

        assert python_string_literals(step.argv[2]) == ["it's"]

    def test_other_arguments_of_python_are_not_escaped(self) -> None:
        """Only the script after ``-c`` is Python source."""
        step = render("python3 script.py '{input}'", input="it's")[0]

        assert step.argv == ["python3", "script.py", "it's"]

    def test_other_tools_are_not_escaped(self) -> None:
        """``-c`` of another program is not a Python script."""
        step = render("lzma -c '{input}'", input="it's")[0]

        assert step.argv == ["lzma", "-c", "it's"]

    def test_the_script_of_a_later_command_in_a_pipeline_is_escaped(self) -> None:
        """Each command of a shell step is looked at on its own."""
        step = render(
            "cat '{input}' | python3 -c \"print('{output}')\"",
            input="it's",
            output="it's",
        )[0]

        assert step.argv[1] == "it's"
        assert python_string_literals(step.argv[-1]) == ["it's"]

    def test_a_script_without_placeholders_is_unchanged(self) -> None:
        """Nothing to escape."""
        step = render("python3 -c \"print('hi')\"", input="x")[0]

        assert step.argv == ["python3", "-c", "print('hi')"]
