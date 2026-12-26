"""Benchmark the work done on a large list of files before and after converting.

Creates thousands of empty files, then times the validation of the list, the
lookup of the formats the whole list can be converted to and the creation of
converters.

    PYTHONPATH=src venv/bin/python benchmarks/bench_validation.py
"""

import tempfile
import time
from pathlib import Path
from typing import List

from common import (
    UNIT_SCALES,
    create_benchmark_context,
    measure,
    summarize,
    use_isolated_home,
)
from simplyconvertfile.actions.batch_helpers.format_validator import FormatValidator
from simplyconvertfile.core import ConverterFactory

FILE_COUNT = 5000
CONVERTER_COUNT = 500
EXTENSIONS = (".png", ".jpg", ".bmp", ".gif")
PASSES = 3


def create_files(directory: Path) -> List[Path]:
    """Create empty files with image extensions.

    Args:
        directory: Where the files are written.

    Returns:
        List[Path]: The created files.
    """
    files: List[Path] = []
    for number in range(FILE_COUNT):
        file = directory / f"file_{number:05d}{EXTENSIONS[number % len(EXTENSIONS)]}"
        file.touch()
        files.append(file)
    return files


def per_file_microseconds(samples_seconds: List[float], count: int) -> str:
    """Describe the cost of one file for a series of runs over many files.

    Args:
        samples_seconds: Duration of every run over all the files.
        count: How many files each run covered.

    Returns:
        str: Mean cost of one file, in microseconds.
    """
    mean_seconds = sum(samples_seconds) / len(samples_seconds)
    return f"{mean_seconds / count * UNIT_SCALES['us']:.1f} us per file"


def main() -> None:
    """Run the benchmark."""
    home = use_isolated_home()
    context = create_benchmark_context()
    workspace = tempfile.TemporaryDirectory(prefix="scf-bench-files-")
    files = create_files(Path(workspace.name))
    format_validator = FormatValidator(context)

    print(f"## {FILE_COUNT} files, {len(EXTENSIONS)} different formats")

    validation = measure(lambda: context.validator.validate_file_list(files), PASSES)
    print(summarize("validate_file_list(all files)", validation))
    print(f"    {per_file_microseconds(validation, FILE_COUNT)}")

    source_formats = [
        context.validator.get_file_format(file).upper() for file in files[:100]
    ]
    print(
        summarize(
            "get_common_formats(source formats of 100 files)",
            measure(lambda: format_validator.get_common_formats(source_formats), 50),
            unit="us",
        )
    )

    format_lookup = measure(
        lambda: [context.validator.get_file_format(file) for file in files], PASSES
    )
    print(summarize("get_file_format(every file), second pass", format_lookup))
    print(f"    {per_file_microseconds(format_lookup, FILE_COUNT)}")

    output_directory = Path(workspace.name) / "converted"
    output_directory.mkdir()
    started = time.perf_counter()
    for file in files[:CONVERTER_COUNT]:
        ConverterFactory.create_converter(
            context, file, "JPEG", batch_mode=True, output_dir=output_directory
        )
    elapsed = time.perf_counter() - started
    print(
        f"create_converter() x {CONVERTER_COUNT}: "
        f"{elapsed / CONVERTER_COUNT * UNIT_SCALES['ms']:.3f} ms per converter"
    )

    workspace.cleanup()
    home.cleanup()


if __name__ == "__main__":
    main()
