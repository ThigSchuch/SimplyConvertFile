"""Benchmark the start of the application: imports, services and lookups.

The first part times fresh interpreters, to price each import on its own. The
second part times the steps of ``create_context`` inside one process and a
prototype that translates the messages with one catalogue lookup instead of
one per message. The prototype lives in this file only.

    PYTHONPATH=src venv/bin/python benchmarks/bench_startup.py
"""

import gettext
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

from common import (
    SOURCE_DIRECTORY,
    create_benchmark_context,
    measure,
    summarize,
    use_isolated_home,
)
from simplyconvertfile import APP_ID
from simplyconvertfile.bootstrap import create_context
from simplyconvertfile.ui.icons import is_dark_theme
from simplyconvertfile.utils import text as text_module

FRESH_PROCESS_REPEATS = 30
IN_PROCESS_REPEATS = 30
GTK_IMPORT = (
    "import gi; gi.require_version('Gtk', '3.0'); "
    "from gi.repository import Gtk, GdkPixbuf; "
)
FRESH_PROCESS_CASES: Dict[str, str] = {
    "interpreter only": "pass",
    "GTK floor (gi, Gtk, GdkPixbuf)": GTK_IMPORT,
    "GTK floor + urllib.request": GTK_IMPORT + "import urllib.request",
    "GTK floor + importlib.metadata.version()": GTK_IMPORT
    + (
        "from importlib.metadata import version\n"
        "try:\n    version('simplyconvertfile')\nexcept Exception:\n    pass"
    ),
    "import simplyconvertfile.main": "import simplyconvertfile.main",
    "import main + create_context()": (
        "import simplyconvertfile.main\n"
        "from simplyconvertfile.bootstrap import create_context\n"
        "create_context()"
    ),
}


def time_fresh_processes(code: str, environment: Dict[str, str]) -> List[float]:
    """Time how long fresh interpreters take to run a snippet.

    Args:
        code: Python source to run with ``-c``.
        environment: Environment of the child processes.

    Returns:
        List[float]: The wall time of every run, in seconds.
    """
    return measure(
        lambda: subprocess.run(
            [sys.executable, "-c", code], env=environment, check=True
        ),
        FRESH_PROCESS_REPEATS,
    )


def benchmark_imports() -> None:
    """Print the cost of the imports and of creating the context."""
    environment = dict(os.environ, PYTHONPATH=str(SOURCE_DIRECTORY))

    print("## Fresh interpreter, wall time including interpreter start")
    subprocess.run([sys.executable, "-c", "pass"], env=environment, check=True)
    for label, code in FRESH_PROCESS_CASES.items():
        print(summarize(label, time_fresh_processes(code, environment)))
    print()


def benchmark_services() -> None:
    """Print the cost of the steps of ``create_context``."""
    context = create_benchmark_context()
    po_directory = Path(text_module.__file__).parent.parent / "po"

    print("## Inside one process")
    print(
        summarize(
            "create_context() complete",
            measure(create_context, IN_PROCESS_REPEATS),
        )
    )
    print(
        summarize(
            "Text() with gettext.gettext, one lookup per message",
            measure(text_module.Text, IN_PROCESS_REPEATS),
        )
    )

    translation = gettext.translation(
        APP_ID, localedir=gettext.bindtextdomain(APP_ID), fallback=True
    )
    original = gettext.gettext
    gettext.gettext = translation.gettext
    try:
        prototype = measure(text_module.Text, IN_PROCESS_REPEATS)
    finally:
        gettext.gettext = original
    print(summarize("Text() with one catalogue bound once (prototype)", prototype))

    def detect_theme() -> bool:
        is_dark_theme.cache_clear()
        return is_dark_theme(context.logger)

    print(
        summarize(
            "is_dark_theme(): runs gsettings", measure(detect_theme, IN_PROCESS_REPEATS)
        )
    )
    print(
        summarize(
            "_compile_po_files() with every catalogue up to date",
            measure(
                lambda: text_module._compile_po_files(po_directory),
                IN_PROCESS_REPEATS,
            ),
        )
    )


def main() -> None:
    """Run the benchmark."""
    home = use_isolated_home()
    benchmark_imports()
    benchmark_services()
    home.cleanup()


if __name__ == "__main__":
    main()
