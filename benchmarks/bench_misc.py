"""Benchmark small operations that run once per file or once per progress tick.

Prices the spawn of a notification process, a disabled log call, a settings
lookup, saving the usage statistics, looking for a free file name and looking
for an executable. The notification is replaced by ``true``, so nothing is
shown on the desktop.

    PYTHONPATH=src venv/bin/python benchmarks/bench_misc.py
"""

import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from common import (
    create_benchmark_context,
    measure,
    summarize,
    use_isolated_home,
)
from simplyconvertfile.converters.helpers.file_manager import FileManager
from simplyconvertfile.utils.usage_tracker import UsageTracker

SPAWN_REPEATS = 200
USAGE_REPEATS = 200
UNIQUE_NAME_REPEATS = 50
COLLISION_COUNTS = (10, 100, 1000)
LOGGER_CALLS = 1_000_000
NANOSECONDS_PER_SECOND = 1_000_000_000
SETTINGS_CALLS = 100_000
WHICH_CALLS = 2_000


def nanoseconds_per_call(function: Callable[[], object], calls: int) -> str:
    """Describe the cost of a very cheap call.

    Args:
        function: What to call, without arguments.
        calls: How many times to call it.

    Returns:
        str: Mean nanoseconds per call.
    """
    started = time.perf_counter()
    for _ in range(calls):
        function()
    elapsed = time.perf_counter() - started
    return f"{elapsed / calls * NANOSECONDS_PER_SECOND:8.0f} ns per call"


def spawn_and_reap() -> float:
    """Start the stand-in for ``notify-send`` and return the cost of starting it.

    Returns:
        float: Seconds spent creating the process.
    """
    started = time.perf_counter()
    process = subprocess.Popen(
        ["true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    elapsed = time.perf_counter() - started
    process.wait()
    return elapsed


def main() -> None:
    """Run the benchmark."""
    home = use_isolated_home()
    context = create_benchmark_context()
    workspace = tempfile.TemporaryDirectory(prefix="scf-bench-misc-")
    root = Path(workspace.name)

    print("## Per file in a batch (runs on the main thread)")
    print(
        summarize(
            "Popen of the notification process (2 per file)",
            [spawn_and_reap() for _ in range(SPAWN_REPEATS)],
        )
    )
    tracker = UsageTracker(context.logger, usage_file=root / "usage_stats.json")
    print(
        summarize(
            "UsageTracker.record_conversion() (writes the file)",
            measure(lambda: tracker.record_conversion("PNG", "JPEG"), USAGE_REPEATS),
        )
    )
    print()

    print("## Per progress tick or per lookup")
    print(
        "disabled Logger.debug():                 ",
        nanoseconds_per_call(lambda: context.logger.debug("tick {}", 1), LOGGER_CALLS),
    )
    print(
        "SettingsManager.get('version'):          ",
        nanoseconds_per_call(lambda: context.settings.get("version"), SETTINGS_CALLS),
    )
    print(
        "shutil.which('ffmpeg'):                  ",
        nanoseconds_per_call(lambda: shutil.which("ffmpeg"), WHICH_CALLS),
    )
    print(
        "DependencyManager.is_installed('ffmpeg'):",
        nanoseconds_per_call(
            lambda: context.dependencies.is_installed("ffmpeg"), WHICH_CALLS
        ),
    )
    print()

    print("## Looking for a free file name when the target already exists")
    source = root / "photo.png"
    source.touch()
    manager = FileManager(context, source, "JPEG", root)
    target = manager.get_target_file()
    target.touch()
    created = 0
    for collisions in COLLISION_COUNTS:
        while created < collisions:
            created += 1
            (root / f"{target.stem} ({created}){target.suffix}").touch()
        print(
            summarize(
                f"ensure_unique_filename with {collisions} files in the way",
                measure(
                    lambda: manager.ensure_unique_filename(target), UNIQUE_NAME_REPEATS
                ),
                unit="us",
            )
        )

    workspace.cleanup()
    home.cleanup()


if __name__ == "__main__":
    main()
