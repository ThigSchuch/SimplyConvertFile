"""Guards that keep the test session away from the real machine."""

import os
import subprocess
import urllib.request
from pathlib import Path
from typing import List
from unittest.mock import MagicMock

import pytest
from testsupport import fake_gi
from testsupport.network import NetworkAccessError

from simplyconvertfile.context import AppContext


def test_home_points_at_the_throwaway_directory(session_home: Path) -> None:
    """The session HOME is a temp directory, never the developer's HOME."""
    assert Path.home() == session_home
    assert Path(os.environ["HOME"]) == session_home


def test_package_config_was_created_inside_the_throwaway_home(
    session_home: Path, context: AppContext
) -> None:
    """Building the application context wrote its config under the fake HOME."""
    config_dir = session_home / ".config" / "simplyconvertfile"

    assert (config_dir / "settings.json").is_file()
    assert (config_dir / "user_settings.json").is_file()


def test_language_is_forced_to_english() -> None:
    """Message assertions can rely on the untranslated English strings."""
    assert os.environ["LANGUAGE"] == "en"


def test_urlopen_is_blocked() -> None:
    """No test can reach the network through urllib."""
    with pytest.raises(NetworkAccessError):
        urllib.request.urlopen("https://example.invalid")


def test_gi_is_the_fake_stack() -> None:
    """The UI layer runs on the fake GTK, so no real window can open."""
    from simplyconvertfile.ui import Gtk

    requested_versions = {
        version for library_name, version in fake_gi.REQUIRED_VERSIONS
    }

    assert Gtk is fake_gi.installed.Gtk
    assert ("Gtk", "3.0") in fake_gi.REQUIRED_VERSIONS
    assert not any(version.startswith("4") for version in requested_versions)


def test_notifications_are_mocked(
    send_notification_mock: MagicMock, context: AppContext
) -> None:
    """Sending a notification only records a call."""
    context.notification.notify_conversion_success("a.jpg", "PNG")

    send_notification_mock.assert_called_once()


def test_desktop_commands_are_rejected(
    _forbid_desktop_side_effects: List[str],
) -> None:
    """Spawning notify-send or xdg-open fails loudly instead of popping up."""
    with pytest.raises(AssertionError):
        subprocess.Popen(["notify-send", "title", "message"])
    with pytest.raises(AssertionError):
        subprocess.Popen("xdg-open https://example.invalid", shell=True)

    assert _forbid_desktop_side_effects == ["notify-send", "xdg-open"]
    _forbid_desktop_side_effects.clear()


def test_harmless_commands_still_run() -> None:
    """The guard only blocks desktop tools."""
    completed = subprocess.run(
        ["echo", "hello"], capture_output=True, text=True, check=True
    )

    assert completed.stdout.strip() == "hello"


def test_new_settings_managers_use_the_isolated_home(
    isolated_home: Path, context: AppContext
) -> None:
    """Creating a manager writes into the per-test home and starts no network check."""
    from simplyconvertfile.config.settings import SettingsManager

    manager = SettingsManager(context.logger, context.text)

    assert manager.get("version") is not None
    assert (isolated_home / ".config" / "simplyconvertfile" / "settings.json").is_file()
