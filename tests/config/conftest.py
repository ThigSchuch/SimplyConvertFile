"""Fixtures shared by the ``config`` package tests."""

import json
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Union
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.config import settings as settings_module
from simplyconvertfile.config.settings import SettingsManager
from simplyconvertfile.context import AppContext
from simplyconvertfile.utils.logging import Logger

SHIPPED_DIRECTORY = Path(settings_module.__file__).parent


@pytest.fixture
def shipped_directory() -> Path:
    """Return the package directory that holds the shipped JSON files.

    Returns:
        Path: Directory containing ``settings.json`` and ``user_settings.json``.
    """
    return SHIPPED_DIRECTORY


@pytest.fixture
def shipped_settings() -> Dict[str, Any]:
    """Return a fresh parse of the shipped ``settings.json``.

    Returns:
        Dict[str, Any]: Parsed settings; safe for the test to modify.
    """
    return json.loads((SHIPPED_DIRECTORY / "settings.json").read_text("utf-8"))


@pytest.fixture(autouse=True)
def _pristine_settings(
    override_settings: Callable[..., Dict[str, Any]],
    shipped_settings: Dict[str, Any],
) -> None:
    """Run every test of this package on the shipped settings.

    Args:
        override_settings: Foundation fixture that patches the shared settings.
        shipped_settings: Parsed shipped ``settings.json``.
    """
    override_settings(**shipped_settings)


@pytest.fixture
def config_dir(isolated_home: Path) -> Path:
    """Return the per-test user configuration directory, not created yet.

    Args:
        isolated_home: Empty per-test ``$HOME``.

    Returns:
        Path: ``$HOME/.config/simplyconvertfile``.
    """
    return isolated_home / ".config" / "simplyconvertfile"


@pytest.fixture
def system_file(config_dir: Path) -> Path:
    """Return the path of the application-maintained ``settings.json`` copy.

    Args:
        config_dir: Per-test user configuration directory.

    Returns:
        Path: Location of the system settings file.
    """
    return config_dir / "settings.json"


@pytest.fixture
def user_file(config_dir: Path) -> Path:
    """Return the path of the user's ``user_settings.json``.

    Args:
        config_dir: Per-test user configuration directory.

    Returns:
        Path: Location of the user settings file.
    """
    return config_dir / "user_settings.json"


@pytest.fixture
def timestamp_file(config_dir: Path) -> Path:
    """Return the path of the remote check timestamp file.

    Args:
        config_dir: Per-test user configuration directory.

    Returns:
        Path: Location of ``.last_settings_check``.
    """
    return config_dir / ".last_settings_check"


@pytest.fixture
def write_json_config(config_dir: Path) -> Callable[[str, Any], Path]:
    """Return a function that writes JSON into the user configuration directory.

    Args:
        config_dir: Per-test user configuration directory.

    Returns:
        Callable[[str, Any], Path]: Function taking a file name and a
            JSON-serialisable value, returning the path it wrote.
    """

    def write(name: str, document: Any) -> Path:
        """Serialise ``document`` to ``name`` inside the configuration directory."""
        config_dir.mkdir(parents=True, exist_ok=True)
        path = config_dir / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    return write


@pytest.fixture
def write_raw_config(config_dir: Path) -> Callable[[str, Union[str, bytes]], Path]:
    """Return a function that writes raw text or bytes into the configuration dir.

    Args:
        config_dir: Per-test user configuration directory.

    Returns:
        Callable[[str, Union[str, bytes]], Path]: Function taking a file name and
            the raw content, returning the path it wrote.
    """

    def write(name: str, content: Union[str, bytes]) -> Path:
        """Write ``content`` to ``name`` inside the configuration directory."""
        config_dir.mkdir(parents=True, exist_ok=True)
        path = config_dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    return write


@pytest.fixture
def manager_factory(
    isolated_home: Path, context: AppContext
) -> Callable[[], SettingsManager]:
    """Return a function that builds a manager once ``$HOME`` is the isolated directory.

    Args:
        isolated_home: Empty per-test ``$HOME``.
        context: Application services providing the logger and the messages.

    Returns:
        Callable[[], SettingsManager]: Function to call after preparing config files.
    """

    def build() -> SettingsManager:
        """Create a manager that reads and writes below the isolated home."""
        return SettingsManager(context.logger, context.text)

    return build


@pytest.fixture
def manager(manager_factory: Callable[[], SettingsManager]) -> SettingsManager:
    """Return a fresh manager whose files live under the isolated home.

    Args:
        manager_factory: Function building managers bound to the isolated home.

    Returns:
        SettingsManager: A manager created from the shipped files.
    """
    return manager_factory()


@pytest.fixture
def fake_popen(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``subprocess.Popen`` so ``notify-send`` can never run.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: Mock that records the argv of every started process.
    """
    popen_mock = MagicMock(name="Popen")
    monkeypatch.setattr(subprocess, "Popen", popen_mock)
    return popen_mock


@pytest.fixture
def logger_warning(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Record the messages passed to ``Logger.warning``.

    Args:
        monkeypatch: Pytest fixture used to patch the class.

    Returns:
        MagicMock: Mock called as ``warning(message, *arguments)``.
    """
    warning_mock = MagicMock(name="Logger.warning")
    monkeypatch.setattr(Logger, "warning", warning_mock)
    return warning_mock
