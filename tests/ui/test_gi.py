"""Tests that load the real GTK, which the other tests replace with a fake."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import simplyconvertfile

SOURCE_DIRECTORY = Path(simplyconvertfile.__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 30
GTK_CHECK = "import gi; gi.require_version('Gtk', '3.0'); import gi.repository.Gtk"
LOAD_INTERFACE = (
    "import sys; arguments = list(sys.argv); import importlib;"
    "importlib.import_module(sys.argv.pop()); arguments.pop();"
    "import simplyconvertfile.ui as ui;"
    "assert ui.Gtk.get_major_version() == 3;"
    "assert sys.argv == arguments"
)
# None makes every import of the module fail.
CONVERT_WITHOUT_GTK = (
    "import sys; sys.modules['gi'] = None;"
    "from simplyconvertfile.main import main; main()"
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
@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_a_conversion_from_the_command_line_does_not_load_gtk(
    isolated_home: Path, tmp_path: Path
) -> None:
    """It starts faster, and works where GTK is not installed."""
    settings_file = isolated_home / ".config/simplyconvertfile/user_settings.json"
    settings_file.parent.mkdir(parents=True)
    rule = {"from": "PNG", "to": "ABC", "command": "cp {input} {output}"}
    settings_file.write_text(
        json.dumps({"auto_update_settings": False, "special_rules": [rule]})
    )
    source = tmp_path / "A.png"
    source.touch()

    result = _run_python(CONVERT_WITHOUT_GTK, "--to", "ABC", str(source))

    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert (tmp_path / "A.abc").is_file()


@pytest.mark.integration
@pytest.mark.parametrize("module_name", ["ui", "ui.launcher", "ui.settings_editor"])
@pytest.mark.parametrize("file_name", [b"A.png", b"A\xe9.png"])
def test_the_interface_loads_with_any_file_name(
    file_name: bytes, module_name: str
) -> None:
    """A name that is not valid UTF-8 does not stop GTK from loading."""
    if _run_python(GTK_CHECK).returncode:
        pytest.skip("needs GTK 3")

    result = _run_python(
        LOAD_INTERFACE, os.fsdecode(file_name), f"simplyconvertfile.{module_name}"
    )

    assert result.returncode == 0, result.stderr.decode(errors="replace")
