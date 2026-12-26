"""Tests for the output directory handling of batch conversions."""

import errno
from pathlib import Path
from typing import Any, Callable, Dict, List
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.actions.batch_helpers import (
    OutputManager,
)
from simplyconvertfile.context import AppContext


@pytest.fixture
def base_directory(tmp_path: Path) -> Path:
    """Create the directory that holds the source files of a batch.

    Args:
        tmp_path: Per-test directory.

    Returns:
        Path: The new directory.
    """
    directory = tmp_path / "photos"
    directory.mkdir()
    return directory


@pytest.fixture
def manager(base_directory: Path, context: AppContext) -> OutputManager:
    """Return a manager working in ``base_directory``.

    Args:
        base_directory: Directory holding the source files.

    Returns:
        OutputManager: A fresh instance.
    """
    return OutputManager(context, base_directory)


def listing(directory: Path) -> List[str]:
    """Return the sorted names of the entries of a directory.

    Args:
        directory: Directory to list.

    Returns:
        List[str]: Entry names in alphabetical order.
    """
    return sorted(entry.name for entry in directory.iterdir())


def test_new_manager_has_no_output_directory(
    manager: OutputManager, base_directory: Path
) -> None:
    """Nothing is created or selected when the manager is constructed."""
    assert manager.base_directory == base_directory
    assert manager.output_directory is None
    assert manager.get_output_directory() is None
    assert listing(base_directory) == []


class TestCreateOutputDirectory:
    """``create_output_directory`` creates a folder only for larger batches."""

    @pytest.mark.parametrize("file_count", [0, 1, 4, 5])
    def test_count_up_to_the_threshold_uses_the_source_directories(
        self, manager: OutputManager, base_directory: Path, file_count: int
    ) -> None:
        """A count equal to the threshold (5) still converts next to the sources."""
        assert manager.create_output_directory(file_count) is None

        assert manager.output_directory is None
        assert manager.get_output_directory() is None
        assert listing(base_directory) == []

    @pytest.mark.parametrize("file_count", [6, 7, 1000])
    def test_count_above_the_threshold_creates_the_configured_directory(
        self, manager: OutputManager, base_directory: Path, file_count: int
    ) -> None:
        """Beyond the threshold a ``converted_files`` folder is created."""
        output_dir = manager.create_output_directory(file_count)

        assert output_dir == base_directory / "converted_files"
        assert output_dir.is_dir()
        assert manager.output_directory == output_dir
        assert manager.get_output_directory() == output_dir
        assert listing(base_directory) == ["converted_files"]

    @pytest.mark.parametrize(
        ("threshold", "file_count", "creates"),
        [
            (2, 2, False),
            (2, 3, True),
            (0, 0, False),
            (0, 1, True),
            (100, 100, False),
            (100, 101, True),
        ],
        ids=[
            "at-custom-threshold",
            "above-custom-threshold",
            "zero-threshold-no-files",
            "zero-threshold-one-file",
            "high-threshold-at-limit",
            "high-threshold-above-limit",
        ],
    )
    def test_threshold_comes_from_the_settings(
        self,
        manager: OutputManager,
        base_directory: Path,
        override_settings: Callable[..., Dict[str, Any]],
        threshold: int,
        file_count: int,
        creates: bool,
    ) -> None:
        """The configured threshold decides when a folder is created."""
        override_settings(directory_creation_threshold=threshold)

        output_dir = manager.create_output_directory(file_count)

        assert (output_dir is not None) is creates
        assert listing(base_directory) == (["converted_files"] if creates else [])

    @pytest.mark.parametrize(
        "folder_name",
        ["out", "converted images", "convertidos ünï", "photos (converted)"],
    )
    def test_folder_name_comes_from_the_settings(
        self,
        manager: OutputManager,
        base_directory: Path,
        override_settings: Callable[..., Dict[str, Any]],
        folder_name: str,
    ) -> None:
        """The configured folder name is used, including spaces and unicode."""
        override_settings(output_directory_name=folder_name)

        output_dir = manager.create_output_directory(10)

        assert output_dir == base_directory / folder_name
        assert output_dir.is_dir()

    def test_settings_are_read_when_the_directory_is_created(
        self,
        manager: OutputManager,
        base_directory: Path,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """Changing the settings after construction still takes effect."""
        override_settings(directory_creation_threshold=1, output_directory_name="late")

        assert manager.create_output_directory(2) == base_directory / "late"

    def test_existing_directory_gets_a_numbered_sibling(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """An existing folder is never reused; a ``_1`` suffix is added."""
        (base_directory / "converted_files").mkdir()

        output_dir = manager.create_output_directory(10)

        assert output_dir == base_directory / "converted_files_1"
        assert listing(base_directory) == ["converted_files", "converted_files_1"]

    def test_suffix_keeps_counting_past_existing_siblings(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """The first free number is used: ``_1`` taken means ``_2``."""
        (base_directory / "converted_files").mkdir()
        (base_directory / "converted_files_1").mkdir()

        assert manager.create_output_directory(10) == (
            base_directory / "converted_files_2"
        )

    def test_existing_file_with_the_same_name_is_not_overwritten(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """A plain file named like the folder also forces a numbered folder."""
        blocker = base_directory / "converted_files"
        blocker.write_text("keep me")

        output_dir = manager.create_output_directory(10)

        assert output_dir == base_directory / "converted_files_1"
        assert blocker.read_text() == "keep me"

    def test_each_call_creates_a_new_directory_and_tracks_the_latest(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """Repeated calls produce ``name``, ``name_1``... and keep the newest."""
        created = [manager.create_output_directory(10) for attempt in range(3)]

        assert created == [
            base_directory / "converted_files",
            base_directory / "converted_files_1",
            base_directory / "converted_files_2",
        ]
        assert manager.get_output_directory() == created[-1]

    def test_missing_base_directory_is_created_with_its_parents(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The folder is created even when its parent does not exist yet."""
        manager = OutputManager(context, tmp_path / "not" / "there")

        output_dir = manager.create_output_directory(10)

        assert output_dir == tmp_path / "not" / "there" / "converted_files"
        assert output_dir.is_dir()


class TestCreationFailure:
    """A folder that cannot be created leaves the manager without one."""

    @pytest.mark.parametrize(
        "error",
        [
            OSError(errno.ENOSPC, "No space left on device"),
            PermissionError(errno.EACCES, "Permission denied"),
            OSError(errno.EROFS, "Read-only file system"),
        ],
        ids=["no-space", "permission-denied", "read-only"],
    )
    def test_oserror_returns_none_and_clears_the_directory(
        self,
        manager: OutputManager,
        monkeypatch: pytest.MonkeyPatch,
        error: OSError,
    ) -> None:
        """Filesystem errors are absorbed and no directory is reported."""
        mkdir = MagicMock(side_effect=error)
        monkeypatch.setattr(Path, "mkdir", mkdir)

        assert manager.create_output_directory(10) is None

        mkdir.assert_called_once_with(parents=True, exist_ok=True)
        assert manager.output_directory is None
        assert manager.get_output_directory() is None

    def test_the_failure_is_logged(
        self, manager: OutputManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The error is written to the debug log; the user is not told.

        Callers cannot tell a small batch (no folder wanted) from a failure
        (folder wanted but not created), because both return None.
        """
        logger = MagicMock(name="logger")
        monkeypatch.setattr(manager, "logger", logger)
        error = OSError(errno.ENOSPC, "No space left on device")
        monkeypatch.setattr(Path, "mkdir", MagicMock(side_effect=error))

        manager.create_output_directory(10)

        logger.error.assert_called_once_with(
            "Failed to create output directory: {}",
            "[Errno 28] No space left on device",
        )

    def test_other_exceptions_are_not_swallowed(
        self, manager: OutputManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only filesystem errors are handled; programming errors surface."""
        monkeypatch.setattr(Path, "mkdir", MagicMock(side_effect=RuntimeError("bug")))

        with pytest.raises(RuntimeError, match="bug"):
            manager.create_output_directory(10)


class TestCleanupEmptyDirectory:
    """``cleanup_empty_directory`` removes only an empty output directory."""

    def test_removes_an_empty_directory(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """A directory with nothing in it is deleted."""
        output_dir = manager.create_output_directory(10)

        manager.cleanup_empty_directory()

        assert not output_dir.exists()
        assert listing(base_directory) == []

    @pytest.mark.parametrize(
        "kind",
        ["file", "hidden-file", "sub-directory"],
    )
    def test_keeps_a_directory_that_has_content(
        self, manager: OutputManager, kind: str
    ) -> None:
        """Converted files, even hidden ones or folders, are never deleted."""
        output_dir = manager.create_output_directory(10)
        if kind == "file":
            (output_dir / "photo.png").write_text("data")
        elif kind == "hidden-file":
            (output_dir / ".partial").write_text("data")
        else:
            (output_dir / "nested").mkdir()

        manager.cleanup_empty_directory()

        assert output_dir.is_dir()
        assert len(list(output_dir.iterdir())) == 1

    def test_without_an_output_directory_nothing_is_touched(
        self, manager: OutputManager, base_directory: Path
    ) -> None:
        """For small batches the source folder must never be removed."""
        manager.create_output_directory(3)

        manager.cleanup_empty_directory()

        assert base_directory.is_dir()

    def test_directory_already_gone_is_ignored(self, manager: OutputManager) -> None:
        """A directory removed behind the manager's back causes no error."""
        output_dir = manager.create_output_directory(10)
        output_dir.rmdir()

        manager.cleanup_empty_directory()

        assert not output_dir.exists()

    def test_cleaning_twice_is_safe(self, manager: OutputManager) -> None:
        """The second call finds nothing to do."""
        output_dir = manager.create_output_directory(10)

        manager.cleanup_empty_directory()
        manager.cleanup_empty_directory()

        assert not output_dir.exists()

    def test_rmdir_failure_is_suppressed(
        self, manager: OutputManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A directory that cannot be removed is left in place silently."""
        output_dir = manager.create_output_directory(10)
        rmdir = MagicMock(side_effect=PermissionError(errno.EACCES, "denied"))
        monkeypatch.setattr(Path, "rmdir", rmdir)

        manager.cleanup_empty_directory()

        rmdir.assert_called_once_with()
        assert output_dir.is_dir()

    def test_listing_failure_is_suppressed(
        self, manager: OutputManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unreadable directory is left in place silently."""
        output_dir = manager.create_output_directory(10)
        monkeypatch.setattr(
            Path, "iterdir", MagicMock(side_effect=PermissionError(errno.EACCES, "no"))
        )

        manager.cleanup_empty_directory()

        assert output_dir.is_dir()
