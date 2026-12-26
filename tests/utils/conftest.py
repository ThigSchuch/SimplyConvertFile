"""Fixtures shared by the ``utils`` tests."""

from pathlib import Path

import pytest


@pytest.fixture
def config_dir(isolated_home: Path) -> Path:
    """Return the application config directory below the isolated home.

    The directory is not created; tests create it when they need it.

    Args:
        isolated_home: Per-test home directory.

    Returns:
        Path: ``~/.config/simplyconvertfile`` inside the isolated home.
    """
    return isolated_home / ".config" / "simplyconvertfile"
