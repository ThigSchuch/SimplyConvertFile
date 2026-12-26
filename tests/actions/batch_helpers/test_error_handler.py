"""Tests for the batch error collector."""

from pathlib import Path
from typing import Optional
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.actions.batch_helpers import BatchErrorHandler
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter
from simplyconvertfile.core import ConverterFactory

SEPARATOR = "\n\n" + "─" * 60 + "\n\n"


@pytest.fixture
def handler(context: AppContext) -> BatchErrorHandler:
    """Return an empty error handler.

    Returns:
        BatchErrorHandler: A fresh instance.
    """
    return BatchErrorHandler(context)


def make_converter(file_path: Path, target_format: str = "PNG") -> MagicMock:
    """Build a converter double that only carries the fields the handler reads.

    Args:
        file_path: Source file of the conversion.
        target_format: Target format of the conversion.

    Returns:
        MagicMock: Double shaped like ``Converter``.
    """
    converter = MagicMock(spec=Converter)
    converter.file = file_path
    converter.format = target_format
    return converter


def test_new_handler_has_no_errors(handler: BatchErrorHandler) -> None:
    """Nothing is recorded, counted or formatted before the first error."""
    assert handler.errors == []
    assert handler.has_errors() is False
    assert handler.get_error_count() == 0
    assert handler.get_formatted_errors() == ""


def test_handlers_do_not_share_their_error_list(context: AppContext) -> None:
    """Each batch gets its own list of errors."""
    first_handler = BatchErrorHandler(context)
    second_handler = BatchErrorHandler(context)

    first_handler.record_error(Path("a.jpg"), "boom")

    assert second_handler.errors == []


def test_record_error_stores_the_file_name_not_the_whole_path(
    handler: BatchErrorHandler,
) -> None:
    """Only the file name is kept, so private directories are not shown."""
    handler.record_error(Path("/home/someone/pictures/photo.jpg"), "boom")

    assert handler.errors == [
        {"conversion": "", "file": "photo.jpg", "message": "Error: boom"}
    ]


@pytest.mark.parametrize(
    ("command", "stderr", "expected_message"),
    [
        (None, None, "Error: boom"),
        ("convert a b", None, "Error: boom\n\nCommand:\nconvert a b"),
        (None, "tool said no", "Error: boom\n\n\nCommand output:\ntool said no"),
        (
            "convert a b",
            "tool said no",
            "Error: boom\n\nCommand:\nconvert a b\n\n\nCommand output:\ntool said no",
        ),
        ("convert a b", "boom", "Error: boom\n\nCommand:\nconvert a b"),
        ("", "", "Error: boom"),
        (None, "", "Error: boom"),
        (
            "convert 'a b' c",
            "line one\nline two",
            "Error: boom\n\nCommand:\nconvert 'a b' c"
            "\n\n\nCommand output:\nline one\nline two",
        ),
    ],
    ids=[
        "message-only",
        "with-command",
        "with-stderr",
        "with-command-and-stderr",
        "stderr-equal-to-message-is-not-repeated",
        "empty-command-and-stderr",
        "empty-stderr",
        "multi-line-stderr",
    ],
)
def test_record_error_builds_the_message_from_the_available_parts(
    handler: BatchErrorHandler,
    command: Optional[str],
    stderr: Optional[str],
    expected_message: str,
) -> None:
    """The command and the tool output are added only when they add information."""
    handler.record_error(Path("a.jpg"), "boom", command, stderr)

    assert handler.errors[0]["message"] == expected_message


def test_record_error_accepts_the_command_and_stderr_by_keyword(
    handler: BatchErrorHandler,
) -> None:
    """The optional arguments can be given by name."""
    handler.record_error(
        Path("a.jpg"), "boom", command="run it", stderr="it failed", converter=None
    )

    assert handler.errors[0]["message"] == (
        "Error: boom\n\nCommand:\nrun it\n\n\nCommand output:\nit failed"
    )


class TestConversionInfo:
    """The conversion field names the formats when a converter is known."""

    def test_converter_gives_the_source_and_target_formats(
        self, handler: BatchErrorHandler, tmp_path: Path, context: AppContext
    ) -> None:
        """A real converter yields ``SOURCE → TARGET``."""
        photo = tmp_path / "photo.jpg"
        converter = ConverterFactory.create_converter(
            context, photo, "png", batch_mode=True
        )

        handler.record_error(photo, "boom", converter=converter)

        assert handler.errors[0]["conversion"] == "JPG → PNG"

    @pytest.mark.parametrize(
        ("file_name", "expected_conversion"),
        [
            ("movie.mp4", "MP4 → PNG"),
            ("archive.tar.bz2", "TAR.BZ2 → PNG"),
            ("strange.xyz", "XYZ → PNG"),
            ("noextension", "UNKNOWN → PNG"),
        ],
        ids=["video", "compound-extension", "unknown-extension", "no-extension"],
    )
    def test_source_format_comes_from_the_converter_file(
        self,
        handler: BatchErrorHandler,
        file_name: str,
        expected_conversion: str,
    ) -> None:
        """The source format is detected from the converter's own file."""
        converter = make_converter(Path("/data") / file_name, "PNG")

        handler.record_error(Path("/elsewhere/other.jpg"), "boom", converter=converter)

        assert handler.errors[0]["conversion"] == expected_conversion

    def test_without_a_converter_the_conversion_is_empty(
        self, handler: BatchErrorHandler
    ) -> None:
        """No converter means no format information."""
        handler.record_error(Path("a.jpg"), "boom", converter=None)

        assert handler.errors[0]["conversion"] == ""


class TestCounting:
    """``has_errors`` and ``get_error_count`` follow the recorded errors."""

    def test_counts_every_recorded_error(self, handler: BatchErrorHandler) -> None:
        """The count grows with each error, including repeated files."""
        handler.record_error(Path("a.jpg"), "first")
        assert handler.has_errors() is True
        assert handler.get_error_count() == 1

        handler.record_error(Path("b.jpg"), "second")
        handler.record_error(Path("a.jpg"), "third")

        assert handler.get_error_count() == 3
        assert [entry["file"] for entry in handler.errors] == [
            "a.jpg",
            "b.jpg",
            "a.jpg",
        ]


class TestFormattedErrors:
    """``get_formatted_errors`` renders the errors for the summary dialog."""

    def test_entry_without_conversion_info(self, handler: BatchErrorHandler) -> None:
        """The conversion line is left out when there is no converter."""
        handler.record_error(Path("a.jpg"), "boom")

        assert handler.get_formatted_errors() == "File: a.jpg\n\nError: boom"

    def test_entry_with_conversion_and_command(
        self, handler: BatchErrorHandler
    ) -> None:
        """The conversion line sits between the file and the message."""
        handler.record_error(
            Path("a.jpg"),
            "boom",
            command="convert a.jpg a.png",
            converter=make_converter(Path("a.jpg"), "PNG"),
        )

        assert handler.get_formatted_errors() == (
            "File: a.jpg\n\nConversion: JPG → PNG\n\nError: boom"
            "\n\nCommand:\nconvert a.jpg a.png"
        )

    def test_entries_are_separated_by_a_ruler_in_recorded_order(
        self, handler: BatchErrorHandler
    ) -> None:
        """Several errors are joined by a blank-line-padded ruler."""
        handler.record_error(Path("b.jpg"), "second file first")
        handler.record_error(Path("a.jpg"), "first file second")
        handler.record_error(Path("c.jpg"), "third")

        assert handler.get_formatted_errors() == SEPARATOR.join(
            [
                "File: b.jpg\n\nError: second file first",
                "File: a.jpg\n\nError: first file second",
                "File: c.jpg\n\nError: third",
            ]
        )
        assert "─" * 60 in handler.get_formatted_errors()

    @pytest.mark.parametrize(
        "file_name",
        [
            "my holiday photo.jpg",
            "it's here.jpg",
            "report (final) [2].jpg",
            "R&D <draft>.jpg",
            "100% {name} $5.jpg",
            'say "hi".jpg',
            "ação ünï 日本語.jpg",
        ],
    )
    def test_awkward_file_names_are_kept_verbatim(
        self, handler: BatchErrorHandler, file_name: str
    ) -> None:
        """Characters that matter to formatting or shells survive untouched."""
        handler.record_error(Path("/some/dir") / file_name, "boom")

        assert handler.get_formatted_errors() == f"File: {file_name}\n\nError: boom"

    def test_formatting_does_not_change_the_recorded_errors(
        self, handler: BatchErrorHandler
    ) -> None:
        """Rendering is repeatable and leaves the list alone."""
        handler.record_error(Path("a.jpg"), "boom")

        first_rendering = handler.get_formatted_errors()
        second_rendering = handler.get_formatted_errors()

        assert first_rendering == second_rendering
        assert handler.get_error_count() == 1
