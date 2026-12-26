"""Benchmark the execution of one command: latency added and cancel speed.

Compares ``CommandExecutor.run_cancellable_command`` with a bare
``subprocess.run`` and with a prototype that blocks on ``Popen.wait`` and wakes
every few milliseconds to look for a cancel request. The prototype lives in
this file only, the application code is not changed.

    PYTHONPATH=src venv/bin/python benchmarks/bench_executor.py
"""

import subprocess
import threading
import time
from typing import Callable, List, Optional

from common import (
    create_benchmark_context,
    measure,
    summarize,
    use_isolated_home,
)
from simplyconvertfile.converters.helpers.execution import CommandExecutor

WAKE_UP_SECONDS = 0.01
DRAIN_JOIN_SECONDS = 5
CANCEL_AFTER_SECONDS = 0.1
CANCEL_REPEATS = 10
CASES = [
    ("`true`, the process lives about a millisecond", ["true"], 100),
    ("`sleep 0.2`", ["sleep", "0.2"], 20),
    ("`sleep 1`", ["sleep", "1"], 5),
]


def run_with_blocking_wait(
    command: List[str], cancel_check: Optional[Callable[[], bool]]
) -> Optional[int]:
    """Run a command, blocking on the process and waking up to check a cancel.

    Args:
        command: Program and arguments.
        cancel_check: Returns True when the command must be stopped.

    Returns:
        Optional[int]: The return code of the process.
    """
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    captured: List[str] = []

    def drain(stream) -> None:
        for line in stream:
            captured.append(line)

    drain_threads = [
        threading.Thread(target=drain, args=(stream,), daemon=True)
        for stream in (process.stdout, process.stderr)
    ]
    for drain_thread in drain_threads:
        drain_thread.start()

    while True:
        try:
            process.wait(timeout=WAKE_UP_SECONDS)
            break
        except subprocess.TimeoutExpired:
            if cancel_check and cancel_check():
                process.kill()
                process.wait()
                break

    for drain_thread in drain_threads:
        drain_thread.join(timeout=DRAIN_JOIN_SECONDS)

    return process.returncode


def benchmark_latency(executor: CommandExecutor) -> None:
    """Print how long each way of running a command takes.

    Args:
        executor: The application's command executor.
    """
    print("## Command execution latency (one process, output captured)")
    for label, command, repeats in CASES:
        bare = measure(lambda: subprocess.run(command, capture_output=True), repeats)
        current = measure(
            lambda: executor.run_cancellable_command(
                command, cancel_check=lambda: False
            ),
            repeats,
        )
        prototype = measure(
            lambda: run_with_blocking_wait(command, lambda: False), repeats
        )

        print(summarize(f"{label}: bare subprocess.run", bare))
        print(summarize(f"{label}: current run_cancellable_command", current))
        print(summarize(f"{label}: prototype wait(timeout=10 ms)", prototype))
        print()


def benchmark_cancel(executor: CommandExecutor) -> None:
    """Print how long a command keeps running after a cancel request.

    Args:
        executor: The application's command executor.
    """
    print("## Time from a cancel request to the return of the call")
    command = ["sleep", "5"]

    runners = {
        "current": lambda cancel_check: executor.run_cancellable_command(
            command, cancel_check=cancel_check
        ),
        "prototype": lambda cancel_check: run_with_blocking_wait(command, cancel_check),
    }
    for name, runner in runners.items():
        samples: List[float] = []
        for _ in range(CANCEL_REPEATS):
            deadline = time.perf_counter() + CANCEL_AFTER_SECONDS
            runner(lambda: time.perf_counter() >= deadline)
            samples.append(time.perf_counter() - deadline)
        print(summarize(f"{name}: cancel requested after 100 ms", samples))


def main() -> None:
    """Run the benchmark."""
    home = use_isolated_home()
    context = create_benchmark_context()
    executor = CommandExecutor(context, cancel_check=lambda: False)

    benchmark_latency(executor)
    benchmark_cancel(executor)
    home.cleanup()


if __name__ == "__main__":
    main()
