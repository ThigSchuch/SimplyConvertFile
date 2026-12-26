#!/usr/bin/python3
"""
Command templates and steps for converters.

A template is parsed once into tokens. Placeholders are substituted into the
tokens, never into a command string, so file names with spaces, quotes or
shell characters always stay one argument and never need escaping.
"""

import re
import shlex
from dataclasses import dataclass
from typing import FrozenSet, List, Mapping, Sequence, Tuple, Union

from .constants import CHAIN_OPERATOR, REDIRECT_OPERATORS, SHELL_OPERATORS

_PYTHON_EXECUTABLE = re.compile(r"python[\d.]*")
_PYTHON_SCRIPT_FLAG = "-c"
_PYTHON_ESCAPES = {
    "\\": "\\\\",
    "'": "\\'",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
}
_ESCAPABLE_IN_DOUBLE_QUOTES = frozenset('"\\$`\n')
_OPERATORS_LONGEST_FIRST = sorted(SHELL_OPERATORS, key=len, reverse=True)


@dataclass(frozen=True)
class Token:
    """One word of a command line.

    Attributes:
        text: The word, with quoting already removed.
        is_operator: True for an unquoted shell operator such as ``|`` or ``>``.
    """

    text: str
    is_operator: bool = False


def _match_operator(command: str, position: int) -> str:
    """Return the shell operator that starts at ``position``, or an empty string."""
    for operator in _OPERATORS_LONGEST_FIRST:
        if command.startswith(operator, position):
            return operator
    return ""


def tokenize(command: str) -> List[Token]:
    """Split a command line into tokens with shell quoting rules.

    Single quotes keep everything literal, double quotes only honour a
    backslash before ``"``, ``\\``, ``$`` and a backtick, and an unquoted
    backslash escapes the next character. Operators are only recognised
    outside quotes. Nothing is ever expanded (no variables, globs or ``~``).

    Args:
        command: Command line to split.

    Returns:
        List[Token]: The words and operators, in order.

    Raises:
        ValueError: If a quote is not closed or the line ends with a backslash.
    """
    tokens: List[Token] = []
    word: List[str] = []
    in_word = False
    position = 0

    def finish_word() -> None:
        nonlocal in_word
        if in_word:
            tokens.append(Token("".join(word)))
            word.clear()
            in_word = False

    while position < len(command):
        char = command[position]

        if char.isspace():
            finish_word()
            position += 1
        elif char == "'":
            closing = command.find("'", position + 1)
            if closing == -1:
                raise ValueError("No closing quotation")
            word.append(command[position + 1 : closing])
            in_word = True
            position = closing + 1
        elif char == '"':
            in_word = True
            position += 1
            while True:
                if position >= len(command):
                    raise ValueError("No closing quotation")
                char = command[position]
                if char == '"':
                    position += 1
                    break
                next_char = command[position + 1 : position + 2]
                if char == "\\" and next_char in _ESCAPABLE_IN_DOUBLE_QUOTES:
                    word.append(next_char)
                    position += 2
                else:
                    word.append(char)
                    position += 1
        elif char == "\\":
            if position + 1 >= len(command):
                raise ValueError("No escaped character")
            word.append(command[position + 1])
            in_word = True
            position += 2
        else:
            operator = _match_operator(command, position)
            if operator:
                finish_word()
                tokens.append(Token(operator, is_operator=True))
                position += len(operator)
            else:
                word.append(char)
                in_word = True
                position += 1

    finish_word()
    return tokens


def _is_python(executable: str) -> bool:
    """Return True if ``executable`` names a Python interpreter."""
    return _PYTHON_EXECUTABLE.fullmatch(executable.rsplit("/", 1)[-1]) is not None


def _substitute(
    word: str,
    pattern: "re.Pattern[str]",
    values: Mapping[str, str],
    is_python_script: bool,
) -> str:
    """Replace the placeholders in one word, escaping them for Python if asked."""

    def replace(match: "re.Match[str]") -> str:
        value = values[match.group(1)]
        if is_python_script:
            return "".join(_PYTHON_ESCAPES.get(char, char) for char in value)
        return value

    return pattern.sub(replace, word)


@dataclass(frozen=True)
class Step:
    """One command of a conversion, as an argument vector.

    A step that contains pipes or redirects keeps those operators as tokens and
    runs through a shell, with every other token quoted. Any other step runs
    directly from its argument list.

    Attributes:
        tokens: The words and operators of the step.
    """

    tokens: Tuple[Token, ...]

    @classmethod
    def from_argv(cls, argv: Sequence[str]) -> "Step":
        """Build a step from plain arguments, none of which is an operator.

        Args:
            argv: The executable followed by its arguments.

        Returns:
            Step: The step.
        """
        return cls(tuple(Token(str(argument)) for argument in argv))

    @classmethod
    def parse(cls, command: str) -> "Step":
        """Build a step from one command line.

        Args:
            command: Command line without ``&&`` chains.

        Returns:
            Step: The step.

        Raises:
            ValueError: If the line has an unclosed quote.
        """
        return cls(tuple(tokenize(command)))

    @property
    def argv(self) -> List[str]:
        """Return every word of the step."""
        return [token.text for token in self.tokens]

    @property
    def uses_shell(self) -> bool:
        """Return True when the step has operators and needs a shell."""
        return any(token.is_operator for token in self.tokens)

    @property
    def commands(self) -> List[List[str]]:
        """Return the argument list of each command the step runs.

        The step is split at ``|``, ``||``, ``&&`` and ``;``. A redirect
        operator and the file after it are not part of any command.

        Returns:
            List[List[str]]: One argument list per command, without empty ones.
        """
        commands: List[List[str]] = [[]]
        skip_next = False

        for token in self.tokens:
            if skip_next:
                skip_next = False
            elif not token.is_operator:
                commands[-1].append(token.text)
            elif token.text in REDIRECT_OPERATORS:
                skip_next = True
            else:
                commands.append([])

        return [command for command in commands if command]

    @property
    def executables(self) -> List[str]:
        """Return the program each command of the step runs."""
        return [command[0] for command in self.commands]

    @property
    def command_line(self) -> str:
        """Return the step as one shell line, quoting every word."""
        return " ".join(
            token.text if token.is_operator else shlex.quote(token.text)
            for token in self.tokens
        )

    @property
    def is_change_directory(self) -> bool:
        """Return True for a plain ``cd <directory>`` step."""
        return not self.uses_shell and len(self.tokens) == 2 and self.argv[0] == "cd"


def split_steps(tokens: Sequence[Token]) -> List[Step]:
    """Split tokens into steps at every ``&&``.

    Args:
        tokens: The tokens of one or more chained commands.

    Returns:
        List[Step]: The steps, without empty ones.
    """
    steps: List[List[Token]] = [[]]

    for token in tokens:
        if token.is_operator and token.text == CHAIN_OPERATOR:
            steps.append([])
        else:
            steps[-1].append(token)

    return [Step(tuple(step_tokens)) for step_tokens in steps if step_tokens]


class CommandTemplate:
    """A command template parsed once, ready to be filled with file paths.

    Attributes:
        placeholders: Names of the ``{placeholders}`` the template uses.
    """

    def __init__(self, steps: List[Step]) -> None:
        """Store the parsed steps.

        Args:
            steps: The steps of the template, with placeholders still in place.
        """
        self._steps = steps
        self.placeholders: FrozenSet[str] = frozenset(
            name
            for step in steps
            for token in step.tokens
            if not token.is_operator
            for name in re.findall(r"\{(\w+)\}", token.text)
        )

    @classmethod
    def parse(cls, template: Union[str, Sequence[str]]) -> "CommandTemplate":
        """Parse a template, a string or a list of command lines.

        Args:
            template: One command line, or a list of lines run in order.

        Returns:
            CommandTemplate: The parsed template.

        Raises:
            ValueError: If a line has an unclosed quote.
        """
        lines = [template] if isinstance(template, str) else list(template)
        steps: List[Step] = []

        for line in lines:
            steps.extend(split_steps(tokenize(line)))

        return cls(steps)

    def uses(self, placeholder: str) -> bool:
        """Return True if the template contains ``{placeholder}``."""
        return placeholder in self.placeholders

    def render(self, values: Mapping[str, str]) -> List[Step]:
        """Fill the placeholders and return the steps.

        Placeholders without a value are left as they are. Inside the script of
        a ``python -c`` command the values are escaped as Python string
        contents, so they are safe between single or double quotes.

        Args:
            values: Value of each placeholder name.

        Returns:
            List[Step]: The steps with every known placeholder replaced.
        """
        return [self._render_step(step, values) for step in self._steps]

    @staticmethod
    def _render_step(step: Step, values: Mapping[str, str]) -> Step:
        """Fill the placeholders of one step."""
        if not values:
            return step

        pattern = re.compile(r"\{(" + "|".join(map(re.escape, values)) + r")\}")
        rendered: List[Token] = []
        command_start = 0

        for index, token in enumerate(step.tokens):
            if token.is_operator:
                rendered.append(token)
                command_start = index + 1
                continue

            is_python_script = (
                index > command_start
                and step.tokens[index - 1].text == _PYTHON_SCRIPT_FLAG
                and _is_python(step.tokens[command_start].text)
            )
            rendered.append(
                Token(_substitute(token.text, pattern, values, is_python_script))
            )

        return Step(tuple(rendered))
