"""Shared helpers for the benchmarks in this folder.

Every benchmark runs with a throw-away home directory, so the user's
configuration is never read or written, with the remote settings check
switched off and the desktop notifications discarded.

Run a benchmark from the repository root, for example:

    PYTHONPATH=src venv/bin/python benchmarks/bench_executor.py
"""

import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List

from simplyconvertfile.bootstrap import create_context
from simplyconvertfile.config.settings import SettingsManager
from simplyconvertfile.context import AppContext

UNIT_SCALES: Dict[str, float] = {"s": 1.0, "ms": 1_000.0, "us": 1_000_000.0}
SLOW_QUANTILE = 0.95
SOURCE_DIRECTORY = Path(__file__).resolve().parent.parent / "src"
TINY_IMAGE_SIZE = "64x64"
LARGE_IMAGE_SIZE = "3000x2000"
CLIP_SIZE = "640x360"
CLIP_FRAME_RATE = 25
FFMPEG_QUIET_LEVEL = "error"


def use_isolated_home() -> tempfile.TemporaryDirectory:
    """Point ``HOME`` at a new empty directory.

    Returns:
        tempfile.TemporaryDirectory: The directory. Keep a reference to it for
            as long as the benchmark runs, because it is deleted with it.
    """
    home = tempfile.TemporaryDirectory(prefix="scf-bench-home-")
    os.environ["HOME"] = home.name
    return home


def _skip_remote_check(self: SettingsManager) -> None:
    """Replace the network check for new settings with nothing."""


def _discard_notification(*arguments: object, **keywords: object) -> None:
    """Replace the desktop notification with nothing."""


def create_benchmark_context() -> AppContext:
    """Create the application services without network or notifications.

    ``use_isolated_home`` must have been called first.

    Returns:
        AppContext: Services whose notifications are discarded.
    """
    SettingsManager.start_remote_check = _skip_remote_check
    context = create_context()
    context.notification.send_notification = _discard_notification
    return context


def measure(function: Callable[[], object], repeats: int) -> List[float]:
    """Time a function several times.

    Args:
        function: What to run, without arguments.
        repeats: How many times to run it.

    Returns:
        List[float]: The duration of every run, in seconds.
    """
    samples: List[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        function()
        samples.append(time.perf_counter() - started)
    return samples


def summarize(label: str, samples_seconds: List[float], unit: str = "ms") -> str:
    """Describe a series of durations on one line.

    Args:
        label: Name of what was measured.
        samples_seconds: Durations in seconds.
        unit: ``s``, ``ms`` or ``us``.

    Returns:
        str: Count, mean, median, minimum, 95th percentile, maximum and
            standard deviation.
    """
    scale = UNIT_SCALES[unit]
    values = sorted(sample * scale for sample in samples_seconds)
    slow_index = min(len(values) - 1, int(len(values) * SLOW_QUANTILE))
    spread = statistics.stdev(values) if len(values) > 1 else 0.0

    return (
        f"{label:<62} n={len(values):<5} mean={statistics.mean(values):10.3f} "
        f"median={statistics.median(values):10.3f} min={values[0]:10.3f} "
        f"p95={values[slow_index]:10.3f} max={values[-1]:10.3f} "
        f"sd={spread:9.3f} {unit}"
    )


def require_tools(*tool_names: str) -> None:
    """Stop the benchmark when a command line tool is missing.

    Args:
        *tool_names: Executables the benchmark needs.
    """
    missing = [name for name in tool_names if shutil.which(name) is None]
    if missing:
        sys.exit(f"This benchmark needs: {', '.join(missing)}")


def make_images(directory: Path, count: int, size: str) -> List[Path]:
    """Create PNG images with ImageMagick.

    Args:
        directory: Where the images are written.
        count: How many images to create.
        size: Image size such as ``64x64``.

    Returns:
        List[Path]: The created files.
    """
    images: List[Path] = []
    for number in range(count):
        image = directory / f"image_{number:04d}.png"
        subprocess.run(
            ["magick", "-size", size, "plasma:fractal", str(image)],
            check=True,
            capture_output=True,
        )
        images.append(image)
    return images


def make_clip(path: Path, seconds: int) -> Path:
    """Create a short test video with ffmpeg.

    Args:
        path: File to write, as an ``.mp4``.
        seconds: Length of the clip.

    Returns:
        Path: The created file.
    """
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            FFMPEG_QUIET_LEVEL,
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={CLIP_SIZE}:rate={CLIP_FRAME_RATE}:duration={seconds}",
            "-preset",
            "ultrafast",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path
