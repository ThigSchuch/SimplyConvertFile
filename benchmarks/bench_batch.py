"""Benchmark a batch of small images, from the format choice to the last file.

Compares the real batch action, with its progress dialog, to converting the same
files in a plain loop and to running the tool alone. It also splits the time of
the batch into the work done by the converter and the waiting in between.

Needs a display. Run it on a virtual one, so no window opens on the desktop:

    PYTHONPATH=src xvfb-run -a venv/bin/python benchmarks/bench_batch.py [FILES]
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Tuple

from common import (
    TINY_IMAGE_SIZE,
    UNIT_SCALES,
    create_benchmark_context,
    make_images,
    measure,
    require_tools,
    summarize,
    use_isolated_home,
)
from simplyconvertfile.actions import Action, BatchAction
from simplyconvertfile.actions.batch_helpers.file_processor import BatchFileProcessor
from simplyconvertfile.converters.base import Converter
from simplyconvertfile.core import ConverterFactory

DEFAULT_FILE_COUNT = 40
SINGLE_FILE_COUNT = 10
TARGET_FORMAT = "JPEG"


class Timeline:
    """Moments at which the batch worker and the main thread did something."""

    def __init__(self) -> None:
        """Start without recorded moments."""
        self.worker_starts: List[float] = []
        self.worker_ends: List[float] = []
        self.results_processed: List[float] = []


def choose_target_format(*arguments: object, **keywords: object) -> str:
    """Answer the format dialog without showing it."""
    return TARGET_FORMAT


def run_batch(context, files: List[Path]) -> Tuple[float, Timeline]:
    """Run the batch action and record when each file started and ended.

    Args:
        context: Application services.
        files: Files to convert.

    Returns:
        Tuple[float, Timeline]: Seconds the action took and the moments recorded.
    """
    timeline = Timeline()
    original_convert = BatchFileProcessor._convert_file
    original_process = BatchAction._process_conversion_result

    def timed_convert(self: BatchFileProcessor, converter: Converter):
        timeline.worker_starts.append(time.perf_counter())
        try:
            return original_convert(self, converter)
        finally:
            timeline.worker_ends.append(time.perf_counter())

    def timed_process(self: BatchAction, success: bool, converter) -> None:
        timeline.results_processed.append(time.perf_counter())
        original_process(self, success, converter)

    BatchFileProcessor._convert_file = timed_convert
    BatchAction._process_conversion_result = timed_process
    try:
        action = BatchAction(context, [str(file) for file in files])
        action._select_format = choose_target_format
        started = time.perf_counter()
        action.run()
        elapsed = time.perf_counter() - started
    finally:
        BatchFileProcessor._convert_file = original_convert
        BatchAction._process_conversion_result = original_process

    return elapsed, timeline


def print_timeline(timeline: Timeline) -> None:
    """Print where the time of a batch went.

    Args:
        timeline: Moments recorded during the batch.
    """
    starts = timeline.worker_starts
    ends = timeline.worker_ends
    processed = timeline.results_processed
    count = min(len(starts), len(ends), len(processed))

    converting = [ends[index] - starts[index] for index in range(count)]
    noticing = [processed[index] - ends[index] for index in range(count)]
    restarting = [starts[index + 1] - processed[index] for index in range(count - 1)]

    print(summarize("worker: Converter.convert() of one file", converting))
    print(summarize("main thread: noticing that a file is done", noticing))
    print(summarize("main thread: starting the next file", restarting))


def main() -> None:
    """Run the benchmark."""
    require_tools("magick")
    if not os.environ.get("DISPLAY"):
        sys.exit("This benchmark needs a display: run it with xvfb-run -a")

    file_count = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_FILE_COUNT
    home = use_isolated_home()
    context = create_benchmark_context()
    workspace = tempfile.TemporaryDirectory(prefix="scf-bench-batch-")
    root = Path(workspace.name)
    input_directory = root / "input"
    input_directory.mkdir()
    files = make_images(input_directory, file_count, TINY_IMAGE_SIZE)

    print(f"## {file_count} images of {TINY_IMAGE_SIZE} to {TARGET_FORMAT}")

    bare_directory = root / "bare"
    bare_directory.mkdir()
    started = time.perf_counter()
    for file in files:
        subprocess.run(
            ["magick", str(file), str(bare_directory / f"{file.stem}.jpg")],
            check=True,
        )
    bare_seconds = time.perf_counter() - started

    loop_directory = root / "loop"
    loop_directory.mkdir()
    started = time.perf_counter()
    for file in files:
        converter = ConverterFactory.create_converter(
            context, file, TARGET_FORMAT, batch_mode=True, output_dir=loop_directory
        )
        converter.convert()
    loop_seconds = time.perf_counter() - started

    batch_seconds, timeline = run_batch(context, files)

    milliseconds = UNIT_SCALES["ms"]
    for label, seconds in (
        ("tool alone, in a loop", bare_seconds),
        ("create_converter() + convert(), in a loop", loop_seconds),
        ("BatchAction.run() with the progress dialog", batch_seconds),
    ):
        print(
            f"{label:<48} total={seconds:7.2f} s  "
            f"per file={seconds / file_count * milliseconds:8.1f} ms"
        )
    print_timeline(timeline)
    print()

    print(f"## Single file action, {SINGLE_FILE_COUNT} different files")
    single_files = files[:SINGLE_FILE_COUNT]
    iterator = iter(single_files)

    def run_single() -> None:
        action = Action(context, next(iterator))
        action._select_format = choose_target_format
        action.run()

    print(
        summarize(
            "Action.run() with the progress dialog",
            measure(run_single, len(single_files)),
        )
    )
    bare_samples = measure(
        lambda: subprocess.run(
            ["magick", str(files[0]), str(root / "single_bare.jpg")], check=True
        ),
        SINGLE_FILE_COUNT,
    )
    print(summarize("tool alone", bare_samples))

    workspace.cleanup()
    home.cleanup()


if __name__ == "__main__":
    main()
