"""Tests that load the real GTK, which the other tests replace with a fake."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import simplyconvertfile

SOURCE_DIRECTORY = Path(simplyconvertfile.__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 30
GTK_CHECK = "import gi; gi.require_version('Gtk', '3.0'); import gi.repository.Gtk"
LOAD_INTERFACE = (
    "import sys; arguments = list(sys.argv); import simplyconvertfile.ui as ui;"
    "assert ui.Gtk.get_major_version() == 3;"
    "assert sys.argv == arguments"
)


def _run_python(code: str, *arguments: str) -> "subprocess.CompletedProcess[bytes]":
    """Run code in a new interpreter, where the fake GTK is not installed."""
    return subprocess.run(
        [sys.executable, "-c", code, *arguments],
        env={**os.environ, "PYTHONPATH": str(SOURCE_DIRECTORY)},
        capture_output=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )


@pytest.mark.integration
@pytest.mark.parametrize("file_name", [b"A.png", b"A\xe9.png"])
def test_the_interface_loads_with_any_file_name(file_name: bytes) -> None:
    """A name that is not valid UTF-8 does not stop GTK from loading."""
    if _run_python(GTK_CHECK).returncode:
        pytest.skip("needs GTK 3")

    result = _run_python(LOAD_INTERFACE, os.fsdecode(file_name))

    assert result.returncode == 0, result.stderr.decode(errors="replace")
