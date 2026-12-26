"""Tests for the converter factory."""

from pathlib import Path
from typing import List

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter
from simplyconvertfile.core.factory import ConverterFactory

SAMPLE_SOURCES = [
    "photo.jpg",
    "image.png",
    "song.mp3",
    "clip.mp4",
    "report.docx",
    "paper.pdf",
    "notes.md",
    "data.json",
    "backup.tar.bz2",
    "book.mobi",
]


class TestSupportedConversions:
    """Conversions the application offers."""

    @pytest.mark.parametrize(
        ("filename", "target_format"),
        [
            ("photo.jpg", "PNG"),
            ("photo.JPG", "png"),
            ("song.mp3", "wav"),
            ("clip.mp4", "AVI"),
            ("report.docx", "PDF"),
            ("backup.tar.bz2", "zip"),
            ("book.mobi", "docx"),
        ],
    )
    def test_returns_a_converter(
        self, tmp_path: Path, filename: str, target_format: str, context: AppContext
    ) -> None:
        """The same class is used for every kind of conversion."""
        converter = ConverterFactory.create_converter(
            context, tmp_path / filename, target_format
        )

        assert type(converter) is Converter
        assert converter.format == target_format.upper()

    def test_arguments_reach_the_converter(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Batch mode, output folder and options are passed through."""
        converter = ConverterFactory.create_converter(
            context,
            tmp_path / "photo.jpg",
            "PNG",
            batch_mode=True,
            output_dir=tmp_path / "out",
            timeout_ms=99,
        )

        assert converter.file == tmp_path / "photo.jpg"
        assert converter.batch_mode is True
        assert converter.output_dir == tmp_path / "out"
        assert converter.target_file == tmp_path / "out" / "photo.png"
        assert converter.timeout_ms == 99

    def test_defaults_to_interactive_mode(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Without options the converter shows dialogs."""
        converter = ConverterFactory.create_converter(
            context, tmp_path / "photo.jpg", "PNG"
        )

        assert converter.batch_mode is False
        assert converter.output_dir is None

    @pytest.mark.parametrize("source", SAMPLE_SOURCES)
    def test_every_offered_target_gets_a_working_converter(
        self, tmp_path: Path, source: str, context: AppContext
    ) -> None:
        """Each format the menu offers for a file can actually be built."""
        source_format = context.validator.get_file_format(Path(source))
        problems: List[str] = []

        for target_format in context.formats.get_available_formats(source_format):
            converter = ConverterFactory.create_converter(
                context, tmp_path / source, target_format, batch_mode=True
            )
            if converter is None:
                problems.append(f"{target_format}: no converter")
            elif not converter.steps:
                problems.append(f"{target_format}: empty command")

        assert problems == []


class TestUnsupportedConversions:
    """Conversions without a converter return ``None``."""

    @pytest.mark.parametrize(
        ("filename", "target_format"),
        [
            ("unknown.foo", "BAR"),
            ("photo.jpg", "XYZ"),
            ("photo.jpg", "MP3"),
            ("photo.jpg", ""),
            ("unknown.foo", "PNG"),
        ],
    )
    def test_returns_none(
        self, tmp_path: Path, filename: str, target_format: str, context: AppContext
    ) -> None:
        """A target the source cannot be converted to is refused."""
        converter = ConverterFactory.create_converter(
            context, tmp_path / filename, target_format
        )

        assert converter is None
