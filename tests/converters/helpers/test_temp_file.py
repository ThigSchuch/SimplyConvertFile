"""Tests for the temporary file and directory manager."""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.converters.helpers import temp_file as temp_file_module
from simplyconvertfile.converters.helpers.temp_file import TempFileManager


def load_fresh_module() -> ModuleType:
    """Execute ``temp_file.py`` again to see class defaults built from settings.

    The module is not registered in ``sys.modules`` so the shared class that
    other modules imported stays untouched.

    Returns:
        ModuleType: A private copy of the module.
    """
    spec = importlib.util.spec_from_file_location(
        "temp_file_private_copy", temp_file_module.__file__
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestClassDefaults:
    """Defaults the class derives from the application settings."""

    def test_defaults_come_from_the_shipped_settings(self) -> None:
        """Prefix, suffix and base directory match ``settings.json``."""
        module = load_fresh_module()

        assert module.TempFileManager.TEMP_DIR == Path("/tmp")
        assert module.TempFileManager.TEMP_SUFFIX == ".tmp"
        assert module.TempFileManager.TEMP_PREFIX == "convert_file_"

    def test_defaults_follow_custom_settings(
        self, override_settings: Callable[..., Dict[str, Any]], tmp_path: Path
    ) -> None:
        """A customised ``temporary`` section changes the class defaults."""
        override_settings(
            temporary={
                "directory": str(tmp_path / "custom"),
                "file_suffix": ".work",
                "file_prefix": "job_",
            }
        )

        manager_class = load_fresh_module().TempFileManager

        assert manager_class.TEMP_DIR == tmp_path / "custom"
        assert manager_class.TEMP_SUFFIX == ".work"
        assert manager_class.TEMP_PREFIX == "job_"

    def test_missing_settings_keys_use_built_in_defaults(
        self, override_settings: Callable[..., Dict[str, Any]]
    ) -> None:
        """Without a ``temporary`` section the code falls back to constants."""
        override_settings(temporary={})

        manager_class = load_fresh_module().TempFileManager

        assert manager_class.TEMP_DIR == Path("/tmp")
        assert manager_class.TEMP_SUFFIX == ".tmp"
        assert manager_class.TEMP_PREFIX == "convert_file_"

    def test_directory_prefix_setting_names_temporary_directories(
        self,
        override_settings: Callable[..., Dict[str, Any]],
        tmp_path: Path,
    ) -> None:
        """``temporary.directory_prefix`` is the setting meant for directories."""
        override_settings(
            temporary={
                "directory": str(tmp_path / "work"),
                "directory_prefix": "folder_",
                "file_prefix": "file_",
                "file_suffix": ".tmp",
            }
        )
        manager_class = load_fresh_module().TempFileManager

        with manager_class(is_dir=True) as directory:
            assert directory.name.startswith("folder_")


class TestInitialisation:
    """Constructor arguments and the directory side effect."""

    def test_uses_class_defaults_when_arguments_are_omitted(
        self, temp_sandbox: Path
    ) -> None:
        """Empty strings and ``None`` select the defaults."""
        manager = TempFileManager()

        assert manager.is_dir is False
        assert manager.suffix == TempFileManager.TEMP_SUFFIX == ".tmp"
        assert manager.prefix == TempFileManager.TEMP_PREFIX == "convert_file_"
        assert manager.directory == temp_sandbox
        assert manager.path is None

    def test_explicit_arguments_override_the_defaults(self, tmp_path: Path) -> None:
        """Suffix, prefix and directory can all be chosen by the caller."""
        manager = TempFileManager(
            is_dir=True, suffix=".dat", prefix="job_", directory=tmp_path
        )

        assert manager.is_dir is True
        assert manager.suffix == ".dat"
        assert manager.prefix == "job_"
        assert manager.directory == tmp_path

    def test_class_level_defaults_are_read_at_construction_time(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Changing a class attribute affects managers created afterwards."""
        monkeypatch.setattr(TempFileManager, "TEMP_SUFFIX", ".other")
        monkeypatch.setattr(TempFileManager, "TEMP_PREFIX", "other_")
        monkeypatch.setattr(TempFileManager, "TEMP_DIR", tmp_path / "other")

        manager = TempFileManager()

        assert manager.suffix == ".other"
        assert manager.prefix == "other_"
        assert manager.directory == tmp_path / "other"

    def test_missing_default_directory_is_created(self, temp_sandbox: Path) -> None:
        """Building a manager prepares the folder, even before ``__enter__``."""
        assert not temp_sandbox.exists()

        TempFileManager()

        assert temp_sandbox.is_dir()

    def test_missing_nested_directory_is_created_with_parents(
        self, tmp_path: Path
    ) -> None:
        """Deeply nested target folders are created in one go."""
        directory = tmp_path / "one" / "two" / "three"

        TempFileManager(directory=directory)

        assert directory.is_dir()

    def test_existing_directory_and_its_content_are_left_alone(
        self, tmp_path: Path
    ) -> None:
        """An existing folder is reused without touching what it holds."""
        existing_file = tmp_path / "keep.txt"
        existing_file.write_text("data")

        TempFileManager(directory=tmp_path)

        assert existing_file.read_text() == "data"

    def test_construction_does_not_create_the_temporary_path(
        self, tmp_path: Path
    ) -> None:
        """Only ``__enter__`` creates the file or directory."""
        TempFileManager(directory=tmp_path)

        assert list(tmp_path.iterdir()) == []


class TestEnterFile:
    """Temporary file creation."""

    def test_creates_an_empty_file_in_the_directory(self, tmp_path: Path) -> None:
        """The returned path is a new empty file inside the chosen folder."""
        manager = TempFileManager(directory=tmp_path)

        path = manager.__enter__()

        assert isinstance(path, Path)
        assert path.parent == tmp_path
        assert path.is_file()
        assert path.stat().st_size == 0
        assert manager.path == path

    def test_file_name_uses_default_prefix_and_suffix(self, tmp_path: Path) -> None:
        """Defaults decorate the generated name."""
        path = TempFileManager(directory=tmp_path).__enter__()

        assert path.name.startswith("convert_file_")
        assert path.name.endswith(".tmp")

    def test_file_name_uses_custom_prefix_and_suffix(self, tmp_path: Path) -> None:
        """Overrides decorate the generated name."""
        manager = TempFileManager(suffix=".epub", prefix="book_", directory=tmp_path)

        path = manager.__enter__()

        assert path.name.startswith("book_")
        assert path.name.endswith(".epub")

    def test_empty_suffix_and_prefix_select_the_defaults(self, tmp_path: Path) -> None:
        """Passing empty strings is the same as passing nothing."""
        manager = TempFileManager(suffix="", prefix="", directory=tmp_path)

        path = manager.__enter__()

        assert path.name.startswith("convert_file_")
        assert path.name.endswith(".tmp")

    def test_two_managers_produce_different_files(self, tmp_path: Path) -> None:
        """Names never collide."""
        first_path = TempFileManager(directory=tmp_path).__enter__()
        second_path = TempFileManager(directory=tmp_path).__enter__()

        assert first_path != second_path
        assert first_path.is_file() and second_path.is_file()

    def test_default_directory_is_the_sandbox(self, temp_sandbox: Path) -> None:
        """Without a directory argument the class default is used."""
        path = TempFileManager().__enter__()

        assert path.parent == temp_sandbox

    def test_enter_failure_raises_oserror(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Creation errors reach the caller."""
        failing_tempfile = MagicMock()
        failing_tempfile.NamedTemporaryFile.side_effect = OSError("disk full")
        monkeypatch.setattr(temp_file_module, "tempfile", failing_tempfile)

        with pytest.raises(OSError, match="disk full"):
            TempFileManager(directory=tmp_path).__enter__()


class TestEnterDirectory:
    """Temporary directory creation."""

    def test_creates_an_empty_directory_in_the_chosen_folder(
        self, tmp_path: Path
    ) -> None:
        """The returned path is a new empty directory."""
        manager = TempFileManager(is_dir=True, directory=tmp_path)

        path = manager.__enter__()

        assert path.parent == tmp_path
        assert path.is_dir()
        assert list(path.iterdir()) == []
        assert manager.path == path

    def test_directory_name_uses_the_prefix_only(self, tmp_path: Path) -> None:
        """The suffix applies to files, not to directories."""
        manager = TempFileManager(
            is_dir=True, suffix=".dat", prefix="job_", directory=tmp_path
        )

        path = manager.__enter__()

        assert path.name.startswith("job_")
        assert not path.name.endswith(".dat")

    def test_default_directory_prefix(self, tmp_path: Path) -> None:
        """Without a prefix the class default is used."""
        path = TempFileManager(is_dir=True, directory=tmp_path).__enter__()

        assert path.name.startswith("convert_file_")

    def test_enter_failure_raises_oserror(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Creation errors reach the caller."""
        failing_tempfile = MagicMock()
        failing_tempfile.mkdtemp.side_effect = OSError("no space")
        monkeypatch.setattr(temp_file_module, "tempfile", failing_tempfile)

        with pytest.raises(OSError, match="no space"):
            TempFileManager(is_dir=True, directory=tmp_path).__enter__()


class TestCleanup:
    """Removal of the temporary path in ``__exit__``."""

    def test_exit_removes_the_file(self, tmp_path: Path) -> None:
        """The temporary file is deleted."""
        manager = TempFileManager(directory=tmp_path)
        path = manager.__enter__()

        manager.__exit__(None, None, None)

        assert not path.exists()

    def test_exit_removes_a_non_empty_directory_tree(self, tmp_path: Path) -> None:
        """Nested content is removed together with the directory."""
        manager = TempFileManager(is_dir=True, directory=tmp_path)
        directory = manager.__enter__()
        (directory / "nested" / "deeper").mkdir(parents=True)
        (directory / "nested" / "deeper" / "file.bin").write_text("data")
        (directory / "top.txt").write_text("data")

        manager.__exit__(None, None, None)

        assert not directory.exists()

    def test_exit_leaves_the_parent_directory_and_siblings(
        self, tmp_path: Path
    ) -> None:
        """Only the managed path is deleted."""
        sibling = tmp_path / "sibling.txt"
        sibling.write_text("data")
        manager = TempFileManager(directory=tmp_path)
        manager.__enter__()

        manager.__exit__(None, None, None)

        assert sibling.read_text() == "data"
        assert tmp_path.is_dir()

    @pytest.mark.parametrize("is_dir", [False, True], ids=["file", "directory"])
    def test_exit_is_idempotent(self, tmp_path: Path, is_dir: bool) -> None:
        """Calling ``__exit__`` repeatedly is safe."""
        manager = TempFileManager(is_dir=is_dir, directory=tmp_path)
        path = manager.__enter__()

        manager.__exit__(None, None, None)
        manager.__exit__(None, None, None)

        assert not path.exists()

    @pytest.mark.parametrize("is_dir", [False, True], ids=["file", "directory"])
    def test_exit_without_enter_does_nothing(
        self, tmp_path: Path, is_dir: bool
    ) -> None:
        """A manager that never created anything has nothing to remove."""
        manager = TempFileManager(is_dir=is_dir, directory=tmp_path)

        manager.__exit__(None, None, None)

        assert list(tmp_path.iterdir()) == []

    @pytest.mark.parametrize("is_dir", [False, True], ids=["file", "directory"])
    def test_exit_tolerates_a_path_removed_by_someone_else(
        self, tmp_path: Path, is_dir: bool
    ) -> None:
        """A path deleted in the meantime is not an error."""
        manager = TempFileManager(is_dir=is_dir, directory=tmp_path)
        path = manager.__enter__()
        if is_dir:
            path.rmdir()
        else:
            path.unlink()

        manager.__exit__(None, None, None)

        assert not path.exists()

    def test_exit_suppresses_oserror_when_removing_a_file(self, tmp_path: Path) -> None:
        """A file that cannot be unlinked does not raise."""
        manager = TempFileManager(directory=tmp_path)
        path = manager.__enter__()
        path.unlink()
        path.mkdir()

        manager.__exit__(None, None, None)

        assert path.is_dir()

    def test_exit_suppresses_oserror_when_removing_a_directory(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A directory that cannot be removed does not raise."""
        manager = TempFileManager(is_dir=True, directory=tmp_path)
        directory = manager.__enter__()
        failing_rmtree = MagicMock(side_effect=PermissionError("busy"))
        monkeypatch.setattr(
            temp_file_module, "shutil", SimpleNamespace(rmtree=failing_rmtree)
        )

        manager.__exit__(None, None, None)

        failing_rmtree.assert_called_once_with(directory)
        assert directory.is_dir()

    def test_exit_ignores_the_exception_information_it_receives(
        self, tmp_path: Path
    ) -> None:
        """Cleanup runs and nothing is swallowed or returned."""
        manager = TempFileManager(directory=tmp_path)
        path = manager.__enter__()

        result = manager.__exit__(RuntimeError, RuntimeError("boom"), None)

        assert result is None
        assert not path.exists()


class TestContextManager:
    """Use through the ``with`` statement."""

    def test_with_statement_yields_the_path_and_cleans_up(self, tmp_path: Path) -> None:
        """The file exists inside the block and is gone afterwards."""
        with TempFileManager(directory=tmp_path) as path:
            assert path.is_file()

        assert not path.exists()

    def test_with_statement_works_for_directories(self, tmp_path: Path) -> None:
        """Directories are handled the same way."""
        with TempFileManager(is_dir=True, directory=tmp_path) as path:
            (path / "inside.txt").write_text("data")
            assert path.is_dir()

        assert not path.exists()

    @pytest.mark.parametrize("is_dir", [False, True], ids=["file", "directory"])
    def test_cleanup_runs_when_the_body_raises(
        self, tmp_path: Path, is_dir: bool
    ) -> None:
        """Errors inside the block still trigger cleanup and propagate."""
        created = []

        with pytest.raises(RuntimeError, match="body failed"):
            with TempFileManager(is_dir=is_dir, directory=tmp_path) as path:
                created.append(path)
                raise RuntimeError("body failed")

        assert created and not created[0].exists()
