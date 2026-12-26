"""Benchmark the capture of a tool's output during a long conversion.

The executor keeps everything a command writes to stdout and stderr in memory
until it ends. This converts a synthetic video with ffmpeg and prints how much
output was kept, how fast it grows and how much memory it held.

    PYTHONPATH=src venv/bin/python benchmarks/bench_capture.py
"""

import shlex
import subprocess
import tempfile
import time
import tracemalloc
from pathlib import Path

from common import (
    UNIT_SCALES,
    create_benchmark_context,
    make_clip,
    require_tools,
    use_isolated_home,
)
from simplyconvertfile.converters.helpers.execution import CommandExecutor
from simplyconvertfile.core import ConverterFactory

CLIP_SECONDS = 120
SECONDS_PER_HOUR = 3600
BYTES_PER_MEGABYTE = 1024 * 1024
TARGET_FORMAT = "MP4"


def main() -> None:
    """Run the benchmark."""
    require_tools("ffmpeg")
    home = use_isolated_home()
    context = create_benchmark_context()
    workspace = tempfile.TemporaryDirectory(prefix="scf-bench-capture-")
    root = Path(workspace.name)

    clip = make_clip(root / "clip.mkv", CLIP_SECONDS)
    converter = ConverterFactory.create_converter(
        context, clip, TARGET_FORMAT, batch_mode=True, output_dir=root
    )
    argv = shlex.split(converter.steps[0].command_line)
    executor = CommandExecutor(context, cancel_check=lambda: False)

    print(f"## {CLIP_SECONDS} s clip, {' '.join(argv[:1])} to {TARGET_FORMAT}")

    started = time.perf_counter()
    bare = subprocess.run(argv[:-1] + [str(root / "bare.mp4")], capture_output=True)
    bare_seconds = time.perf_counter() - started
    print(f"subprocess.run:   {bare_seconds:7.2f} s, stderr={len(bare.stderr)} bytes")

    tracemalloc.start()
    started = time.perf_counter()
    result = executor.run_cancellable_command(
        argv[:-1] + [str(root / "executor.mp4")], cancel_check=lambda: False
    )
    executor_seconds = time.perf_counter() - started
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    stderr_bytes = len(result.stderr.encode())
    lines = result.stderr.count("\n")
    print(
        f"executor:         {executor_seconds:7.2f} s, stderr={stderr_bytes} bytes, "
        f"{lines} lines, traced peak={peak_bytes / BYTES_PER_MEGABYTE:.2f} MB"
    )

    bytes_per_second = stderr_bytes / executor_seconds
    per_hour = bytes_per_second * SECONDS_PER_HOUR / BYTES_PER_MEGABYTE
    print(
        f"output grows {bytes_per_second:.0f} bytes per second of encoding, "
        f"about {per_hour:.2f} MB for a conversion that runs an hour"
    )
    print(f"({UNIT_SCALES['ms'] * (executor_seconds - bare_seconds):+.0f} ms vs bare)")

    workspace.cleanup()
    home.cleanup()


if __name__ == "__main__":
    main()
