"""Benchmark converting several files at the same time.

The batch action converts one file after the other. This runs the same
converters on a thread pool with 1 to 12 workers, to see how much a batch would
gain from converting more than one file at a time. Only the benchmark uses the
pool, the application code is not changed.

    PYTHONPATH=src venv/bin/python benchmarks/bench_parallel.py
"""

import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, List

from common import (
    LARGE_IMAGE_SIZE,
    TINY_IMAGE_SIZE,
    create_benchmark_context,
    make_clip,
    make_images,
    require_tools,
    use_isolated_home,
)
from simplyconvertfile.context import AppContext
from simplyconvertfile.core import ConverterFactory

WORKER_COUNTS = (1, 2, 4, 8, 12)
REPEATS = 3
TINY_IMAGE_COUNT = 200
LARGE_IMAGE_COUNT = 24
CLIP_COUNT = 8
CLIP_SECONDS = 3


def convert_with_application(
    context: AppContext,
    files: List[Path],
    target_format: str,
    workers: int,
    output_directory: Path,
) -> int:
    """Convert files through the application's converters on a thread pool.

    Args:
        context: Application services.
        files: Files to convert.
        target_format: Format to convert to.
        workers: Number of files converted at the same time.
        output_directory: Where the converted files are written.

    Returns:
        int: How many conversions succeeded.
    """

    def convert_one(file: Path) -> bool:
        converter = ConverterFactory.create_converter(
            context, file, target_format, batch_mode=True, output_dir=output_directory
        )
        return bool(converter and converter.convert())

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return sum(pool.map(convert_one, files))


def convert_with_bare_tool(
    files: List[Path], workers: int, output_directory: Path
) -> int:
    """Convert images with ImageMagick alone on a thread pool.

    Args:
        files: Images to convert.
        workers: Number of files converted at the same time.
        output_directory: Where the converted files are written.

    Returns:
        int: How many conversions succeeded.
    """

    def convert_one(file: Path) -> bool:
        target = output_directory / f"{file.stem}.jpg"
        result = subprocess.run(["magick", str(file), str(target)], capture_output=True)
        return result.returncode == 0

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return sum(pool.map(convert_one, files))


def time_scenario(
    label: str, run: Callable[[int, Path], int], files_count: int, root: Path
) -> None:
    """Print the time a scenario takes for every number of workers.

    Args:
        label: Name of the scenario.
        run: Runs the scenario with a number of workers and an output directory
            and returns how many conversions succeeded.
        files_count: How many files the scenario converts.
        root: Directory that holds the output of every run.
    """
    print(f"### {label}")
    baseline_seconds = 0.0

    for workers in WORKER_COUNTS:
        durations: List[float] = []
        for repeat in range(REPEATS):
            output_directory = root / f"out_{workers}_{repeat}_{time.monotonic_ns()}"
            output_directory.mkdir()
            started = time.perf_counter()
            succeeded = run(workers, output_directory)
            durations.append(time.perf_counter() - started)
            assert succeeded == files_count, f"{succeeded}/{files_count} converted"

        mean_seconds = statistics.mean(durations)
        baseline_seconds = baseline_seconds or mean_seconds
        print(
            f"workers={workers:<3} mean={mean_seconds:8.3f} s "
            f"min={min(durations):8.3f} s "
            f"files/s={files_count / mean_seconds:8.1f} "
            f"speedup={baseline_seconds / mean_seconds:5.2f}x"
        )
    print()


def main() -> None:
    """Run the benchmark."""
    require_tools("magick", "ffmpeg")
    home = use_isolated_home()
    context = create_benchmark_context()
    workspace = tempfile.TemporaryDirectory(prefix="scf-bench-parallel-")
    root = Path(workspace.name)

    tiny_images = make_images(root, TINY_IMAGE_COUNT, TINY_IMAGE_SIZE)
    large_directory = root / "large"
    large_directory.mkdir()
    large_images = make_images(large_directory, LARGE_IMAGE_COUNT, LARGE_IMAGE_SIZE)
    clips = [
        make_clip(root / f"clip_{number}.mkv", CLIP_SECONDS)
        for number in range(CLIP_COUNT)
    ]

    time_scenario(
        f"{TINY_IMAGE_COUNT} images of {TINY_IMAGE_SIZE} to JPEG, application",
        lambda workers, output: convert_with_application(
            context, tiny_images, "JPEG", workers, output
        ),
        TINY_IMAGE_COUNT,
        root,
    )
    time_scenario(
        f"{TINY_IMAGE_COUNT} images of {TINY_IMAGE_SIZE} to JPEG, tool alone",
        lambda workers, output: convert_with_bare_tool(tiny_images, workers, output),
        TINY_IMAGE_COUNT,
        root,
    )
    time_scenario(
        f"{LARGE_IMAGE_COUNT} images of {LARGE_IMAGE_SIZE} to JPEG, application",
        lambda workers, output: convert_with_application(
            context, large_images, "JPEG", workers, output
        ),
        LARGE_IMAGE_COUNT,
        root,
    )
    time_scenario(
        f"{LARGE_IMAGE_COUNT} images of {LARGE_IMAGE_SIZE} to JPEG, tool alone",
        lambda workers, output: convert_with_bare_tool(large_images, workers, output),
        LARGE_IMAGE_COUNT,
        root,
    )
    time_scenario(
        f"{CLIP_COUNT} clips of {CLIP_SECONDS} s to MP4, application",
        lambda workers, output: convert_with_application(
            context, clips, "MP4", workers, output
        ),
        CLIP_COUNT,
        root,
    )

    workspace.cleanup()
    home.cleanup()


if __name__ == "__main__":
    main()
