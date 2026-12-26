"""Tests for the conditional debug logger."""

import re
from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.utils import logging as logging_module
from simplyconvertfile.utils.logging import LogColors, Logger

LEVELS = [
    pytest.param("debug", "DEBUG", LogColors.DEBUG, id="debug"),
    pytest.param("info", "INFO", LogColors.INFO, id="info"),
    pytest.param("warning", "WARNING", LogColors.WARNING, id="warning"),
    pytest.param("error", "ERROR", LogColors.ERROR, id="error"),
    pytest.param("critical", "CRITICAL", LogColors.CRITICAL, id="critical"),
]
METHOD_NAMES = ["debug", "info", "warning", "error", "critical"]
FROZEN_MOMENT = datetime(2026, 12, 26, 12, 34, 56, 789000)
FROZEN_TIMESTAMP = "12:34:56.789"
TIMESTAMP_PATTERN = re.compile(r"\d{2}:\d{2}:\d{2}\.\d{3}")


class FormatSpy:
    """Value that records every attempt to turn it into text."""

    def __init__(self) -> None:
        """Start without recorded calls."""
        self.calls: List[str] = []

    def __format__(self, format_spec: str) -> str:
        """Record the call and return a fixed text."""
        self.calls.append("format")
        return "spy"

    def __str__(self) -> str:
        """Record the call and return a fixed text."""
        self.calls.append("str")
        return "spy"


class ExplodingValue:
    """Value whose formatting always fails."""

    def __format__(self, format_spec: str) -> str:
        """Fail like a broken ``__format__`` implementation."""
        raise RuntimeError("cannot be formatted")


class FrozenDatetime(datetime):
    """Datetime whose ``now`` always returns the same moment."""

    @classmethod
    def now(cls, tz: Optional[tzinfo] = None) -> datetime:
        """Return the frozen moment."""
        return FROZEN_MOMENT


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every log entry carry the same time.

    Args:
        monkeypatch: Pytest patching helper.
    """
    monkeypatch.setattr(logging_module, "datetime", FrozenDatetime)


def expected_line(color: str, level: str, message: str) -> str:
    """Build the exact text the logger prints for one entry.

    Args:
        color: ANSI code placed before the level.
        level: Level name shown between brackets.
        message: Already formatted message.

    Returns:
        str: The log entry including its trailing newline.
    """
    return f"[{FROZEN_TIMESTAMP}] {color}[{level}]{LogColors.RESET}: {message}\n"


@pytest.fixture
def quiet_logger(isolated_home: Path) -> Logger:
    """Return a logger created while no DEBUG file exists.

    Args:
        isolated_home: Per-test home directory.

    Returns:
        Logger: Logger whose output is disabled.
    """
    return Logger()


@pytest.fixture
def debug_logger(config_dir: Path) -> Logger:
    """Return a logger created while the DEBUG file exists.

    Args:
        config_dir: Application config directory of the isolated home.

    Returns:
        Logger: Logger whose output is enabled.
    """
    config_dir.mkdir(parents=True)
    (config_dir / "DEBUG").touch()
    return Logger()


def test_every_entry_starts_with_the_time_in_milliseconds(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    """The local time, as HH:MM:SS.mmm in brackets, comes before the level."""
    debug_logger.warning("slow step")

    assert capsys.readouterr().out.startswith(f"[{FROZEN_TIMESTAMP}] ")


def test_milliseconds_are_always_printed(
    debug_logger: Logger,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A moment that falls exactly on a second still shows three digits."""

    class WholeSecondDatetime(FrozenDatetime):
        """Datetime frozen at a moment without fractions of a second."""

        @classmethod
        def now(cls, tz: Optional[tzinfo] = None) -> datetime:
            """Return a moment on a whole second."""
            return datetime(2026, 12, 26, 1, 2, 3)

    monkeypatch.setattr(logging_module, "datetime", WholeSecondDatetime)

    debug_logger.info("tick")

    assert capsys.readouterr().out.startswith("[01:02:03.000] ")


def test_the_real_clock_gives_a_millisecond_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the frozen clock the timestamp keeps the HH:MM:SS.mmm shape."""
    monkeypatch.setattr(logging_module, "datetime", datetime)

    assert TIMESTAMP_PATTERN.fullmatch(Logger._timestamp())


def test_log_colors_are_the_documented_ansi_codes() -> None:
    """The colour table keeps the codes documented in the class docstring."""
    assert LogColors.RESET == "\033[0m"
    assert LogColors.DEBUG == "\033[36m"
    assert LogColors.INFO == "\033[32m"
    assert LogColors.WARNING == "\033[33m"
    assert LogColors.ERROR == "\033[31m"
    assert LogColors.CRITICAL == "\033[31;1m"


def test_debug_file_path_is_in_the_user_config_directory(isolated_home: Path) -> None:
    """The trigger file lives at ``~/.config/simplyconvertfile/DEBUG``."""
    expected_path = isolated_home / ".config" / "simplyconvertfile" / "DEBUG"

    assert Logger()._debug_file_path == expected_path


def test_creating_a_logger_does_not_touch_the_filesystem(isolated_home: Path) -> None:
    """Building a logger neither creates the config directory nor the DEBUG file."""
    Logger()

    assert list(isolated_home.iterdir()) == []


def test_context_logger_was_built_against_the_session_home(
    context: AppContext, session_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The logger in the context points at the throw-away home and stays silent."""
    expected_path = session_home / ".config" / "simplyconvertfile" / "DEBUG"

    context.logger.info("never shown {}", "anywhere")

    assert isinstance(context.logger, Logger)
    assert context.logger._debug_file_path == expected_path
    assert capsys.readouterr().out == ""


def test_importing_the_module_creates_no_shared_logger() -> None:
    """Loggers are created by the application context, not at import time."""
    assert not hasattr(logging_module, "logger")


def test_an_explicit_debug_file_path_is_used(tmp_path: Path) -> None:
    """A path passed to the constructor replaces the default location."""
    trigger_file = tmp_path / "DEBUG"

    assert Logger(trigger_file)._debug_file_path == trigger_file


@pytest.mark.parametrize("method_name", METHOD_NAMES)
def test_disabled_logger_prints_nothing(
    quiet_logger: Logger, capsys: pytest.CaptureFixture[str], method_name: str
) -> None:
    """Without a DEBUG file no level writes to stdout or stderr."""
    getattr(quiet_logger, method_name)("Processing {}", "a.jpg")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_disabled_logger_does_not_format_its_arguments(quiet_logger: Logger) -> None:
    """A disabled logger returns before touching the arguments."""
    spy = FormatSpy()

    quiet_logger.debug("value: {}", spy)

    assert spy.calls == []


@pytest.mark.parametrize("content", ["", "1\n", "any text"])
def test_debug_file_content_is_irrelevant(
    config_dir: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    """Only the existence of the DEBUG file turns logging on."""
    config_dir.mkdir(parents=True)
    (config_dir / "DEBUG").write_text(content)

    Logger().info("enabled")

    assert capsys.readouterr().out == expected_line(LogColors.INFO, "INFO", "enabled")


@pytest.mark.parametrize(("method_name", "level", "color"), LEVELS)
def test_enabled_logger_prints_coloured_level_prefix_and_message(
    debug_logger: Logger,
    capsys: pytest.CaptureFixture[str],
    method_name: str,
    level: str,
    color: str,
) -> None:
    """Every level prints ``<colour>[LEVEL]<reset>: message`` on stdout."""
    getattr(debug_logger, method_name)("Processing {} as {}", "a.jpg", "PNG")

    captured = capsys.readouterr()
    assert captured.out == expected_line(color, level, "Processing a.jpg as PNG")
    assert captured.err == ""


@pytest.mark.parametrize(
    "message",
    [
        pytest.param("{}", id="empty-braces"),
        pytest.param("{0} and {name}", id="indexed-and-named"),
        pytest.param("{{escaped}}", id="escaped-braces"),
        pytest.param("{", id="lone-open-brace"),
        pytest.param("}", id="lone-close-brace"),
        pytest.param("{:d}", id="format-spec"),
        pytest.param("100% done", id="percent-sign"),
        pytest.param('{"key": "value"}', id="json-like-text"),
    ],
)
def test_message_without_arguments_is_printed_untouched(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str], message: str
) -> None:
    """Braces are not interpreted when no arguments are given."""
    debug_logger.info(message)

    assert capsys.readouterr().out == expected_line(LogColors.INFO, "INFO", message)


@pytest.mark.parametrize(
    ("message", "arguments", "expected"),
    [
        pytest.param("{} -> {}", ("a.jpg", "b.png"), "a.jpg -> b.png", id="two"),
        pytest.param("{0}{0}", ("ab",), "abab", id="repeated-index"),
        pytest.param(
            "{1} before {0}", ("last", "first"), "first before last", id="swap"
        ),
        pytest.param("{!r}", ("text",), "'text'", id="repr-conversion"),
        pytest.param("{:>5}|", ("ab",), "   ab|", id="width-spec"),
        pytest.param("{:.1f}", (3.14159,), "3.1", id="float-spec"),
        pytest.param("count: {}", (3,), "count: 3", id="integer"),
        pytest.param("{}", (None,), "None", id="none"),
        pytest.param("{{kept}} {}", ("x",), "{kept} x", id="escaped-braces"),
        pytest.param(
            "path: {}", (Path("/tmp/a b.jpg"),), "path: /tmp/a b.jpg", id="path"
        ),
        pytest.param(
            "{} → {}", ("ç.jpg", "日本.png"), "ç.jpg → 日本.png", id="unicode"
        ),
        pytest.param("plain text", ("unused",), "plain text", id="no-placeholder"),
        pytest.param("only {}", ("first", "second"), "only first", id="extra-argument"),
    ],
)
def test_arguments_are_formatted_into_the_message(
    debug_logger: Logger,
    capsys: pytest.CaptureFixture[str],
    message: str,
    arguments: Tuple[Any, ...],
    expected: str,
) -> None:
    """Positional arguments follow ``str.format`` semantics."""
    debug_logger.warning(message, *arguments)

    assert capsys.readouterr().out == expected_line(
        LogColors.WARNING, "WARNING", expected
    )


@pytest.mark.parametrize(
    ("message", "arguments"),
    [
        pytest.param("{} {}", (1,), id="too-few-arguments"),
        pytest.param("{:d}", ("text",), id="format-code-does-not-fit-the-type"),
        pytest.param("{:zz}", (1,), id="unknown-format-spec"),
        pytest.param("{name}", (1,), id="named-field-without-keyword"),
        pytest.param("{", (1,), id="unbalanced-open-brace"),
        pytest.param("}", (1,), id="unbalanced-close-brace"),
        pytest.param("{0.missing}", (1,), id="missing-attribute"),
        pytest.param("{0[1]}", (1,), id="bad-index"),
        pytest.param("{!x}", (1,), id="unknown-conversion"),
        pytest.param("{}", (ExplodingValue(),), id="argument-fails-to-format"),
        pytest.param(None, (1,), id="message-is-not-a-string"),
    ],
)
def test_formatting_errors_never_raise_and_print_nothing(
    debug_logger: Logger,
    capsys: pytest.CaptureFixture[str],
    message: Any,
    arguments: Tuple[Any, ...],
) -> None:
    """A broken format string drops the entry instead of raising."""
    debug_logger.error(message, *arguments)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_non_string_message_without_arguments_is_printed_as_text(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    """Objects given without arguments are rendered with their string form."""
    debug_logger.info(42)

    assert capsys.readouterr().out == expected_line(LogColors.INFO, "INFO", "42")


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(OSError("stdout closed"), id="os-error"),
        pytest.param(BrokenPipeError(), id="broken-pipe"),
        pytest.param(ValueError("I/O operation on closed file"), id="closed-file"),
        pytest.param(
            UnicodeEncodeError("ascii", "é", 0, 1, "ordinal not in range(128)"),
            id="unencodable-text",
        ),
    ],
)
def test_print_failures_are_swallowed(
    debug_logger: Logger, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    """Errors raised while writing the entry never reach the caller."""
    attempts: List[Tuple[Any, ...]] = []

    def failing_print(*arguments: Any, **keywords: Any) -> None:
        """Record the attempt and fail like a closed stdout."""
        attempts.append(arguments)
        raise failure

    monkeypatch.setattr(logging_module, "print", failing_print, raising=False)

    debug_logger.critical("cannot be written {}", "anywhere")

    assert len(attempts) == 1


@pytest.mark.parametrize("level", ["TRACE", "NOTICE", "debug", ""])
def test_unknown_level_uses_the_reset_colour(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str], level: str
) -> None:
    """Levels without a colour fall back to the reset code."""
    debug_logger._print_log_message(level, "message {}", 1)

    assert capsys.readouterr().out == expected_line(LogColors.RESET, level, "message 1")


def test_entries_are_printed_in_call_order(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    """Consecutive calls produce consecutive lines."""
    debug_logger.debug("one")
    debug_logger.warning("two {}", 2)
    debug_logger.critical("three")

    assert capsys.readouterr().out == (
        expected_line(LogColors.DEBUG, "DEBUG", "one")
        + expected_line(LogColors.WARNING, "WARNING", "two 2")
        + expected_line(LogColors.CRITICAL, "CRITICAL", "three")
    )


def test_empty_and_multiline_messages_are_printed_as_given(
    debug_logger: Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    """The logger adds exactly one newline and never rewraps the text."""
    debug_logger.info("")
    debug_logger.info("first line\nsecond line")

    assert capsys.readouterr().out == (
        expected_line(LogColors.INFO, "INFO", "")
        + expected_line(LogColors.INFO, "INFO", "first line\nsecond line")
    )


def test_debug_file_created_later_is_ignored_by_the_same_instance(
    config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The DEBUG check is cached after the first log call of an instance."""
    config_dir.mkdir(parents=True)
    cached_logger = Logger()
    cached_logger.info("before")

    (config_dir / "DEBUG").touch()
    cached_logger.info("after")

    assert capsys.readouterr().out == ""


def test_debug_file_removed_later_is_ignored_by_the_same_instance(
    debug_logger: Logger, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An enabled logger keeps logging after the DEBUG file disappears."""
    debug_logger.info("first")
    (config_dir / "DEBUG").unlink()
    debug_logger.info("second")

    assert capsys.readouterr().out == (
        expected_line(LogColors.INFO, "INFO", "first")
        + expected_line(LogColors.INFO, "INFO", "second")
    )


def test_clearing_the_cache_makes_the_logger_check_the_file_again(
    config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``cache_clear`` is how a running logger notices a new DEBUG file."""
    config_dir.mkdir(parents=True)
    cached_logger = Logger()
    cached_logger.info("before")

    (config_dir / "DEBUG").touch()
    Logger._is_debug_enabled.cache_clear()
    cached_logger.info("after")

    assert capsys.readouterr().out == expected_line(LogColors.INFO, "INFO", "after")


def test_new_instance_sees_a_debug_file_created_after_an_older_instance(
    config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each instance runs its own first check."""
    config_dir.mkdir(parents=True)
    early_logger = Logger()
    early_logger.info("early")
    (config_dir / "DEBUG").touch()

    Logger().info("late")

    assert capsys.readouterr().out == expected_line(LogColors.INFO, "INFO", "late")


def test_debug_file_is_checked_only_once_per_instance(debug_logger: Logger) -> None:
    """Repeated log calls reuse the cached answer."""
    exists = MagicMock(return_value=True)
    debug_logger._debug_file_path = SimpleNamespace(exists=exists)

    for call_number in range(5):
        debug_logger.info("call {}", call_number)

    assert exists.call_count == 1


def test_interleaved_instances_each_respect_their_own_debug_file(
    tmp_path: Path, isolated_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Instances with different trigger files never contaminate each other."""
    present_file = tmp_path / "present"
    present_file.touch()
    enabled_logger = Logger()
    enabled_logger._debug_file_path = present_file
    disabled_logger = Logger()
    disabled_logger._debug_file_path = tmp_path / "absent"

    for call_number in range(3):
        enabled_logger.info("enabled {}", call_number)
        disabled_logger.info("disabled {}", call_number)

    assert capsys.readouterr().out == "".join(
        expected_line(LogColors.INFO, "INFO", f"enabled {call_number}")
        for call_number in range(3)
    )
