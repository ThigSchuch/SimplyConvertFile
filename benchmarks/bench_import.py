"""Compare the start-up time of two source trees, run one after the other.

Machine noise changes from minute to minute, so two separate runs cannot be
compared. This script alternates fresh interpreters between the trees and
reports each one. Extract the baseline first, for example:

    mkdir baseline && git archive HEAD src | tar -x -C baseline
    PYTHONPATH=src venv/bin/python benchmarks/bench_import.py baseline/src
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List

from common import SOURCE_DIRECTORY, summarize, use_isolated_home

ROUNDS = 60
CASES: Dict[str, str] = {
    "import simplyconvertfile.main": "import simplyconvertfile.main",
    "import main + create_context()": (
        "import simplyconvertfile.main\n"
        "from simplyconvertfile.bootstrap import create_context\n"
        "create_context()"
    ),
}


def time_fresh_process(code: str, source_directory: Path) -> float:
    """Time one fresh interpreter running a snippet.

    Args:
        code: Python source to run with ``-c``.
        source_directory: Folder put first on ``PYTHONPATH``.

    Returns:
        float: Wall time in seconds.
    """
    environment = dict(os.environ, PYTHONPATH=str(source_directory))
    started = time.perf_counter()
    subprocess.run([sys.executable, "-c", code], env=environment, check=True)
    return time.perf_counter() - started


def compare(baseline: Path, candidate: Path) -> None:
    """Print both trees' start-up time for every case, runs interleaved.

    Args:
        baseline: Source tree to compare against.
        candidate: Source tree under test.
    """
    trees = {"baseline": baseline, "candidate": candidate}

    for label, code in CASES.items():
        samples: Dict[str, List[float]] = {name: [] for name in trees}
        for _ in range(ROUNDS):
            for name, tree in trees.items():
                samples[name].append(time_fresh_process(code, tree))

        print(f"## {label}")
        for name, values in samples.items():
            print(summarize(name, values))
        print()


def main() -> None:
    """Read the trees from the command line and compare them."""
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: bench_import.py BASELINE_SRC [CANDIDATE_SRC]")

    baseline = Path(sys.argv[1]).resolve()
    candidate = Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else SOURCE_DIRECTORY

    isolated_home = use_isolated_home()
    compare(baseline, candidate)
    isolated_home.cleanup()


if __name__ == "__main__":
    main()
