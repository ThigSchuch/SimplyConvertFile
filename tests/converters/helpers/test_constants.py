"""Tests for the shared converter helper constants."""

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.constants import (
    DANGEROUS_COMMAND_CATEGORY_NAMES,
    DANGEROUS_COMMANDS,
    REDIRECT_OPERATORS,
    SHELL_BUILTINS,
    SHELL_OPERATORS,
)
from simplyconvertfile.utils.text import Text

TOOLS_USED_BY_THE_APP = [
    "7z",
    "ar",
    "cat",
    "cd",
    "convert",
    "cp",
    "cpio",
    "ebook-convert",
    "ffmpeg",
    "genisoimage",
    "libreoffice",
    "lzma",
    "lzop",
    "mv",
    "pandoc",
    "pdftohtml",
    "pdftotext",
    "python3",
    "rar",
    "rpm2cpio",
    "tar",
    "test",
    "zip",
]

SPECIFIC_CATEGORY_NAMES = {
    attribute
    for attribute in vars(Text.Security)
    if attribute.startswith("CATEGORY_") and attribute != "CATEGORY_DANGEROUS_OPERATION"
}


def test_shell_operators_lists_every_operator_in_order() -> None:
    """The operator list is exactly the set the tokenizer recognises."""
    assert SHELL_OPERATORS == ["|", "&&", "||", ";", ">", ">>", "<", "<<"]


def test_redirect_operators_are_shell_operators() -> None:
    """The redirects are the operators that take a file."""
    assert REDIRECT_OPERATORS == {">", ">>", "<", "<<"}
    assert REDIRECT_OPERATORS <= set(SHELL_OPERATORS)


def test_shell_builtins_are_the_commands_without_an_executable() -> None:
    """These words are handled by the shell, so they are never looked up as tools."""
    assert SHELL_BUILTINS == {"cd", "export", "source", "alias"}


def test_shell_operators_have_no_duplicates() -> None:
    """Each operator appears once."""
    assert len(set(SHELL_OPERATORS)) == len(SHELL_OPERATORS)


def test_dangerous_commands_is_a_non_empty_set() -> None:
    """The blocklist is a set with entries."""
    assert isinstance(DANGEROUS_COMMANDS, set)
    assert DANGEROUS_COMMANDS


@pytest.mark.parametrize("command_name", sorted(DANGEROUS_COMMANDS))
def test_dangerous_command_names_are_plain_lowercase_base_names(
    command_name: str,
) -> None:
    """Entries are compared against a base name, so they hold no path or space."""
    assert command_name
    assert command_name == command_name.lower()
    assert command_name == command_name.strip()
    assert "/" not in command_name
    assert not any(character.isspace() for character in command_name)


@pytest.mark.parametrize(
    "command_name",
    [
        "rm",
        "sudo",
        "dd",
        "mkfs",
        "curl",
        "wget",
        "chmod",
        "chown",
        "eval",
        "exec",
        "shutdown",
        "reboot",
    ],
)
def test_core_dangerous_commands_are_listed(command_name: str) -> None:
    """The commands that matter most are on the blocklist."""
    assert command_name in DANGEROUS_COMMANDS


def test_every_dangerous_command_has_a_category() -> None:
    """No blocked command falls back to the generic label."""
    assert DANGEROUS_COMMANDS - set(DANGEROUS_COMMAND_CATEGORY_NAMES) == set()


def test_every_category_belongs_to_a_dangerous_command() -> None:
    """The category table holds no stale entries."""
    assert set(DANGEROUS_COMMAND_CATEGORY_NAMES) - DANGEROUS_COMMANDS == set()


def test_category_names_are_translated_security_texts(context: AppContext) -> None:
    """Every name is a ``CATEGORY_*`` message of the text catalogue."""
    names = set(DANGEROUS_COMMAND_CATEGORY_NAMES.values())

    assert names <= SPECIFIC_CATEGORY_NAMES
    for name in names:
        label = getattr(context.text.Security, name)
        assert isinstance(label, str) and label


def test_every_specific_category_is_used() -> None:
    """No translated label is left without a command."""
    assert set(DANGEROUS_COMMAND_CATEGORY_NAMES.values()) == SPECIFIC_CATEGORY_NAMES


def test_generic_category_is_reserved_for_unknown_commands() -> None:
    """The fallback label is not attached to any listed command."""
    assert (
        "CATEGORY_DANGEROUS_OPERATION" not in DANGEROUS_COMMAND_CATEGORY_NAMES.values()
    )


@pytest.mark.parametrize("tool_name", TOOLS_USED_BY_THE_APP)
def test_tools_used_by_the_converters_are_not_blocked(tool_name: str) -> None:
    """The conversion tools the shipped rules call are never blocklisted."""
    assert tool_name not in DANGEROUS_COMMANDS
