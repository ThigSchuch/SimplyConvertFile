"""Shared pytest setup that isolates the test process from the real machine.

Creating the application context writes config files under ``$HOME`` and
importing the package imports GTK. Everything that neutralises those effects
therefore runs at the top of this module, before the first import of the
package.
"""

import copy
import os
import shutil
import socket
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List
from unittest.mock import MagicMock

import pytest

SESSION_HOME = Path(tempfile.mkdtemp(prefix="simplyconvertfile-tests-home-"))
os.environ["HOME"] = str(SESSION_HOME)
os.environ["LANGUAGE"] = "en"
os.environ["LC_ALL"] = "C.UTF-8"
os.environ.pop("XDG_CONFIG_HOME", None)
os.environ.pop("XDG_DATA_HOME", None)


# isort: split

from testsupport import fake_gi  # noqa: E402
from testsupport.known_bugs import mark_known_bugs  # noqa: E402
from testsupport.network import blocked_network  # noqa: E402

urllib.request.urlopen = blocked_network
socket.create_connection = blocked_network
socket.getaddrinfo = blocked_network

FAKE_GI = fake_gi.install()

# isort: split

from testsupport.services import shared_context  # noqa: E402

from simplyconvertfile.config.formats import FormatConfiguration  # noqa: E402
from simplyconvertfile.config.settings import SettingsManager  # noqa: E402
from simplyconvertfile.context import AppContext  # noqa: E402
from simplyconvertfile.ui import icons  # noqa: E402
from simplyconvertfile.ui.notifications import NotificationService  # noqa: E402
from simplyconvertfile.utils.dependencies import DependencyManager  # noqa: E402
from simplyconvertfile.utils.logging import Logger  # noqa: E402
from simplyconvertfile.utils.validation import FileValidator  # noqa: E402

ORIGINAL_CHECK_REMOTE_SETTINGS = SettingsManager._check_remote_settings
ORIGINAL_SEND_NOTIFICATION = NotificationService.__dict__["send_notification"]

FORBIDDEN_EXECUTABLES = frozenset(
    {
        "notify-send",
        "xdg-open",
        "gio",
        "gnome-open",
        "kde-open",
        "sensible-browser",
        "x-www-browser",
    }
)


def clear_all_caches() -> None:
    """Reset every ``lru_cache`` and module flag that survives between tests."""
    cached_callables = [
        FormatConfiguration.get_canonical_format,
        FormatConfiguration.get_format_group,
        FormatConfiguration.get_available_formats,
        FormatConfiguration.get_default_format,
        SettingsManager.find_special_rule,
        SettingsManager.get_output_restricted_formats,
        SettingsManager.get_default_formats,
        FileValidator.get_file_format,
        FileValidator.get_base_name_and_extension,
        DependencyManager.get_install_command,
        DependencyManager.get_install_instructions,
        Logger._is_debug_enabled,
        icons.is_dark_theme,
        icons.get_notification_icon,
    ]
    for cached_callable in cached_callables:
        cached_callable.cache_clear()
    icons._app_initialized = False


def _first_token(args: Any) -> str:
    """Return the executable a ``Popen`` call would start.

    Args:
        args: First argument given to ``subprocess.Popen``.

    Returns:
        str: Executable name or path, empty when it cannot be determined.
    """
    if isinstance(args, (list, tuple)):
        return os.fsdecode(args[0]) if args else ""
    words = os.fsdecode(args).split()
    return words[0] if words else ""


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: List[pytest.Item]) -> None:
    """Expect the failures that ``tests/known_bugs.txt`` lists.

    Runs before ``-k`` and ``-m`` deselect anything, so the registry is checked
    against every collected test.

    Args:
        items: Every collected test.
    """
    mark_known_bugs(items)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Remove the throw-away HOME created for this session.

    Args:
        session: The finished pytest session.
        exitstatus: Exit status pytest is about to return.
    """
    shutil.rmtree(SESSION_HOME, ignore_errors=True)


@pytest.fixture(scope="session")
def session_home() -> Path:
    """Return the throw-away HOME that was active while the package was imported.

    Returns:
        Path: Directory used as ``$HOME`` for the whole session.
    """
    return SESSION_HOME


@pytest.fixture(scope="session")
def context() -> AppContext:
    """Return the application context shared by the tests of the session.

    Services that a test mutates are restored by the fixtures that mutate them,
    such as ``override_settings`` and ``temp_sandbox``.

    Returns:
        AppContext: Services built once, with ``$HOME`` pointing at the session home.
    """
    return shared_context()


@pytest.fixture(autouse=True)
def _clear_caches() -> Iterator[None]:
    """Start and finish every test with empty caches.

    Yields:
        None: Control returns to the test.
    """
    clear_all_caches()
    yield
    clear_all_caches()


@pytest.fixture(autouse=True)
def _reset_fake_gi() -> Iterator[None]:
    """Forget calls recorded on the fake GTK modules.

    Yields:
        None: Control returns to the test.
    """
    FAKE_GI.reset()
    yield
    FAKE_GI.reset()


@pytest.fixture(autouse=True)
def _forbid_desktop_side_effects(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[List[str]]:
    """Fail any test that spawns a tool with visible desktop side effects.

    Tests that need to observe such a call must patch ``subprocess.Popen``
    themselves, which takes precedence over this guard.

    Args:
        monkeypatch: Pytest fixture used to install the guard.

    Yields:
        List[str]: Forbidden executables that were requested, normally empty.
    """
    attempts: List[str] = []
    real_popen = subprocess.Popen

    class GuardedPopen(real_popen):
        """``Popen`` that records and rejects desktop-affecting executables."""

        def __init__(self, args: Any, *popen_args: Any, **popen_kwargs: Any) -> None:
            """Reject forbidden executables, otherwise behave like ``Popen``."""
            executable = _first_token(args)
            if os.path.basename(executable) in FORBIDDEN_EXECUTABLES:
                attempts.append(executable)
                raise AssertionError(
                    f"Test tried to run {executable!r}; patch subprocess.Popen"
                )
            super().__init__(args, *popen_args, **popen_kwargs)

    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)
    yield attempts
    assert not attempts, f"Desktop-affecting commands were requested: {attempts}"


@pytest.fixture(autouse=True)
def send_notification_mock(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the desktop notification sender with a mock.

    Args:
        monkeypatch: Pytest fixture used to patch the class.

    Returns:
        MagicMock: Mock called as ``send_notification(title, message, urgency)``.
    """
    mock = MagicMock(name="send_notification")
    monkeypatch.setattr(NotificationService, "send_notification", mock)
    return mock


@pytest.fixture
def real_send_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore the real ``send_notification`` for tests of the service itself.

    ``subprocess.Popen`` is still guarded, so those tests must patch it too.

    Args:
        monkeypatch: Pytest fixture used to patch the class.
    """
    monkeypatch.setattr(
        NotificationService, "send_notification", ORIGINAL_SEND_NOTIFICATION
    )


@pytest.fixture(autouse=True)
def _disable_remote_settings_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep ``SettingsManager`` from starting its network check in a thread.

    Args:
        monkeypatch: Pytest fixture used to patch the class.
    """
    monkeypatch.setattr(SettingsManager, "_check_remote_settings", lambda self: None)


@pytest.fixture
def check_remote_settings() -> Callable[[SettingsManager], None]:
    """Return the real ``SettingsManager._check_remote_settings`` function.

    Returns:
        Callable[[SettingsManager], None]: Unbound function; call it with a manager.
    """
    return ORIGINAL_CHECK_REMOTE_SETTINGS


@pytest.fixture(autouse=True)
def temp_sandbox(
    tmp_path: Path, context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Send converter temp files and directories to a per-test folder.

    Args:
        tmp_path: Per-test directory provided by pytest.
        context: Application services whose settings name the temp directory.
        monkeypatch: Pytest fixture used to patch the merged settings.

    Returns:
        Path: Folder that receives every ``TempFileManager`` artifact.
    """
    sandbox = tmp_path / "convert-tmp"
    merged = copy.deepcopy(context.settings.load_settings())
    merged.setdefault("temporary", {})["directory"] = str(sandbox)
    monkeypatch.setattr(context.settings, "_merged_settings", merged)
    return sandbox


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ``$HOME`` at an empty per-test directory.

    Use it for code that reads ``Path.home()`` when it is constructed, such as
    ``SettingsManager``, ``UsageTracker`` and ``Logger``.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to set the environment variable.

    Returns:
        Path: The new home directory.
    """
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def override_settings(
    context: AppContext, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Dict[str, Any]]:
    """Replace top-level keys of the shared settings for one test.

    Args:
        context: Application services whose settings are patched.
        monkeypatch: Pytest fixture used to patch the settings manager.

    Returns:
        Callable[..., Dict[str, Any]]: Function taking keyword overrides and
            returning the settings dictionary now in effect.
    """

    def apply(**overrides: Any) -> Dict[str, Any]:
        """Install the overrides on a copy of the current merged settings."""
        merged = copy.deepcopy(context.settings.load_settings())
        merged.update(overrides)
        monkeypatch.setattr(context.settings, "_merged_settings", merged)
        clear_all_caches()
        return merged

    return apply


@pytest.fixture
def fake_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, str], Path]:
    """Create fake command-line tools that come first on ``PATH``.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to extend ``PATH``.

    Returns:
        Callable[[str, str], Path]: Function taking a tool name and the body of
            a ``/bin/sh`` script, returning the path of the executable it wrote.
    """
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def create(name: str, script_body: str) -> Path:
        """Write an executable ``/bin/sh`` script named ``name``."""
        executable = bin_dir / name
        executable.write_text(f"#!/bin/sh\n{script_body}\n")
        executable.chmod(0o755)
        return executable

    return create


@pytest.fixture
def make_files() -> Callable[..., List[Path]]:
    """Create files below a directory.

    Returns:
        Callable[..., List[Path]]: Function taking a base directory and file
            names, with an optional ``content`` keyword, returning the paths.
    """

    def create(base: Path, *names: str, content: str = "data") -> List[Path]:
        """Write each file with ``content`` and return the created paths."""
        base.mkdir(parents=True, exist_ok=True)
        paths = []
        for name in names:
            path = base / name
            path.write_text(content)
            paths.append(path)
        return paths

    return create
