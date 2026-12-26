"""Fixtures shared by the converter tests."""

from pathlib import Path
from typing import Callable, Iterator

import pytest
from converters.support import (
    LOG_ENV_VARIABLE,
    PID_ENV_VARIABLE,
    FakeToolbox,
    ProgressWindowController,
)

from simplyconvertfile.converters.helpers import execution as execution_module


@pytest.fixture
def fake_toolbox(
    fake_bin: Callable[[str, str], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[FakeToolbox]:
    """Provide a factory of fake conversion tools placed first on ``PATH``.

    Args:
        fake_bin: Foundation fixture that writes executables into a ``PATH`` folder.
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to export the log locations.

    Yields:
        FakeToolbox: Installer for the stand-in tools; leftover slow tools are
            killed at teardown.
    """
    log_path = tmp_path / "fake-tool-calls.log"
    pid_path = tmp_path / "fake-tool.pid"
    monkeypatch.setenv(LOG_ENV_VARIABLE, str(log_path))
    monkeypatch.setenv(PID_ENV_VARIABLE, str(pid_path))
    toolbox = FakeToolbox(fake_bin, log_path, pid_path)
    yield toolbox
    toolbox.kill_slow_tool()


@pytest.fixture
def progress_window(monkeypatch: pytest.MonkeyPatch) -> ProgressWindowController:
    """Replace ``ProgressbarDialogWindow`` and ``GLib`` where the executor uses them.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        ProgressWindowController: Records and scripts the windows that get built.
    """
    controller = ProgressWindowController()
    monkeypatch.setattr(execution_module, "ProgressbarDialogWindow", controller.create)
    monkeypatch.setattr(execution_module, "GLib", controller.glib)
    return controller
