"""Tests for the converter file manager."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, List
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers import file_manager as file_manager_module
from simplyconvertfile.converters.helpers.file_manager import FileManager
from simplyconvertfile.converters.helpers.temp_file import TempFileManager


@pytest.fixture
def fake_time(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the ``time`` module seen by the file manager so retries are instant.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        MagicMock: The stand-in whose ``sleep`` calls can be inspected.
    """
    stand_in = MagicMock(name="time")
    monkeypatch.setattr(file_manager_module, "time", stand_in)
    return stand_in


@pytest.fixture
def failing_unlink(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Path, int], List[Path]]:
    """Make ``Path.unlink`` fail a number of times for one path.

    Args:
        monkeypatch: Pytest fixture used to patch ``Path.unlink``.

    Returns:
        Callable[[Path, int], List[Path]]: Function taking the path and how many
            calls should fail (use a large number for "always"); it returns the
            list that records every failed attempt.
    """
    real_unlink = Path.unlink

    def install(target: Path, failures: int) -> List[Path]:
        attempts: List[Path] = []

        def unlink(self: Path, *args: Any, **kwargs: Any) -> None:
            if self == target and len(attempts) < failures:
                attempts.append(self)
                raise PermissionError("file is busy")
            real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink)
        return attempts

    return install


class TestInitialisation:
    """Constructor state."""

    def test_stores_arguments_and_uppercases_the_format(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The target format is normalised."""
        source = tmp_path / "video.mp4"

        manager = FileManager(context, source, "mp3", tmp_path / "out")

        assert manager.source_file == source
        assert manager.target_format == "MP3"
        assert manager.output_dir == tmp_path / "out"
        assert manager.temp_manager is None

    def test_output_dir_defaults_to_none(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Without an output directory files stay next to the source."""
        assert FileManager(context, tmp_path / "a.mp4", "MP3").output_dir is None


class TestGetTargetFile:
    """Output file naming."""

    @pytest.mark.parametrize(
        ("source_name", "target_format", "expected_name"),
        [
            ("video.mp4", "MP3", "video.mp3"),
            ("archive.tar.gz", "ZIP", "archive.zip"),
            ("backup.tar.bz2", "TAR.XZ", "backup.tar.xz"),
            ("ARCHIVE.TAR.GZ", "zip", "ARCHIVE.zip"),
            ("PHOTO.JPG", "PNG", "PHOTO.png"),
            ("photo.jpeg", "png", "photo.png"),
            ("my.file.name.jpg", "PNG", "my.file.name.png"),
            ("data.xyz", "TXT", "data.txt"),
            ("README", "PDF", "README.pdf"),
            (".hidden", "png", ".hidden.png"),
            ("report (final) v2.docx", "PDF", "report (final) v2.pdf"),
            ("résumé 日本語.docx", "PDF", "résumé 日本語.pdf"),
            ("it's mine.jpg", "PNG", "it's mine.png"),
            ("x.zip", "TAR.GZ", "x.tar.gz"),
        ],
        ids=[
            "simple",
            "compound-source",
            "compound-source-and-target",
            "upper-case-compound-source-lower-case-target",
            "upper-case-source-extension",
            "jpeg",
            "several-dots",
            "unknown-source-extension",
            "no-extension",
            "hidden-file",
            "parentheses-and-spaces",
            "unicode",
            "apostrophe",
            "compound-target",
        ],
    )
    def test_target_name_replaces_the_source_extension(
        self,
        tmp_path: Path,
        source_name: str,
        target_format: str,
        expected_name: str,
        context: AppContext,
    ) -> None:
        """The extension, including compound ones, is swapped for the target."""
        manager = FileManager(context, tmp_path / source_name, target_format)

        assert manager.get_target_file() == tmp_path / expected_name

    def test_target_is_placed_in_the_output_directory(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """An output directory takes precedence over the source folder."""
        manager = FileManager(
            context, tmp_path / "in" / "a.docx", "PDF", tmp_path / "out"
        )

        assert manager.get_target_file() == tmp_path / "out" / "a.pdf"

    def test_target_defaults_to_the_source_folder(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Without an output directory the parent of the source is used."""
        manager = FileManager(context, tmp_path / "in" / "a.docx", "PDF")

        assert manager.get_target_file() == tmp_path / "in" / "a.pdf"

    def test_target_format_is_lower_cased_in_the_name(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The extension is always lower case."""
        manager = FileManager(context, tmp_path / "a.docx", "PdF")

        assert manager.get_target_file().name == "a.pdf"

    def test_no_file_or_directory_is_created(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Only the path is computed."""
        manager = FileManager(context, tmp_path / "a.docx", "PDF", tmp_path / "out")

        manager.get_target_file()

        assert not (tmp_path / "out").exists()

    def test_same_format_target_is_the_source_path(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Naming does not avoid clashes by itself."""
        manager = FileManager(context, tmp_path / "a.png", "PNG")

        assert manager.get_target_file() == tmp_path / "a.png"


class TestEnsureUniqueFilename:
    """Clash handling for output files."""

    def test_free_name_is_returned_unchanged(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Nothing to rename when the path is free."""
        manager = FileManager(context, tmp_path / "a.wav", "MP3")
        target = tmp_path / "a.mp3"

        assert manager.ensure_unique_filename(target) == target
        assert not target.exists()

    def test_one_clash_appends_a_counter(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """The first free counter is ``(1)``."""
        make_files(tmp_path, "a.mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        result = manager.ensure_unique_filename(tmp_path / "a.mp3")

        assert result == tmp_path / "a (1).mp3"

    def test_several_clashes_increment_the_counter(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Existing numbered files are skipped."""
        make_files(tmp_path, "a.mp3", "a (1).mp3", "a (2).mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        result = manager.ensure_unique_filename(tmp_path / "a.mp3")

        assert result == tmp_path / "a (3).mp3"

    def test_first_free_counter_is_used_when_there_is_a_gap(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Counters are not assumed to be consecutive."""
        make_files(tmp_path, "a.mp3", "a (2).mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        result = manager.ensure_unique_filename(tmp_path / "a.mp3")

        assert result == tmp_path / "a (1).mp3"

    def test_compound_extension_stays_at_the_end(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """The counter goes before ``.tar.xz``, not in the middle of it."""
        make_files(tmp_path, "archive.tar.xz")
        manager = FileManager(context, tmp_path / "archive.zip", "TAR.XZ")

        result = manager.ensure_unique_filename(tmp_path / "archive.tar.xz")

        assert result == tmp_path / "archive (1).tar.xz"

    def test_name_that_already_contains_a_counter(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """A name such as ``report (1)`` simply gets another counter."""
        make_files(tmp_path, "report (1).pdf")
        manager = FileManager(context, tmp_path / "report (1).docx", "PDF")

        result = manager.ensure_unique_filename(tmp_path / "report (1).pdf")

        assert result == tmp_path / "report (1) (1).pdf"
        assert not result.exists()

    def test_file_without_extension(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """The counter is appended to the whole name."""
        make_files(tmp_path, "README")
        manager = FileManager(context, tmp_path / "README.txt", "PDF")

        result = manager.ensure_unique_filename(tmp_path / "README")

        assert result == tmp_path / "README (1)"

    def test_existing_directory_counts_as_a_clash(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Anything that exists at the path is in the way."""
        (tmp_path / "a.mp3").mkdir()
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        result = manager.ensure_unique_filename(tmp_path / "a.mp3")

        assert result == tmp_path / "a (1).mp3"

    def test_awkward_names_keep_their_characters(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Spaces, apostrophes and unicode are preserved."""
        name = "it's résumé (v2) & more.pdf"
        make_files(tmp_path, name)
        manager = FileManager(context, tmp_path / "x.docx", "PDF")

        result = manager.ensure_unique_filename(tmp_path / name)

        assert result == tmp_path / "it's résumé (v2) & more (1).pdf"

    def test_result_stays_in_the_same_folder(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Only the file name changes."""
        make_files(tmp_path / "out", "a.mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3", tmp_path / "out")

        result = manager.ensure_unique_filename(tmp_path / "out" / "a.mp3")

        assert result.parent == tmp_path / "out"

    def test_nothing_is_created(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """The method only chooses a name."""
        make_files(tmp_path, "a.mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        manager.ensure_unique_filename(tmp_path / "a.mp3")

        assert sorted(path.name for path in tmp_path.iterdir()) == ["a.mp3"]


class TestDeleteTargetFile:
    """Removal of a failed or cancelled output."""

    def test_existing_file_is_removed(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """The partial output disappears."""
        (target,) = make_files(tmp_path, "a.mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        manager.delete_target_file(target)

        assert not target.exists()

    @pytest.mark.parametrize(
        "mode", [0o444, 0o400, 0o000], ids=["r--", "r--------", "---"]
    )
    def test_files_without_write_permission_are_removed(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        mode: int,
        context: AppContext,
    ) -> None:
        """Permissions are relaxed before the file is deleted."""
        (target,) = make_files(tmp_path, "a.mp3")
        target.chmod(mode)
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        manager.delete_target_file(target)

        assert not target.exists()

    def test_missing_file_is_not_an_error(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Deleting something that is not there does nothing."""
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        manager.delete_target_file(tmp_path / "missing.mp3")

        assert list(tmp_path.iterdir()) == []

    def test_only_the_target_is_removed(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Neighbours survive."""
        target, neighbour = make_files(tmp_path, "a.mp3", "b.mp3")
        manager = FileManager(context, tmp_path / "a.wav", "MP3")

        manager.delete_target_file(target)

        assert neighbour.exists()

    def test_removal_is_not_retried_after_success(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        fake_time: MagicMock,
        context: AppContext,
    ) -> None:
        """A successful first attempt never waits."""
        (target,) = make_files(tmp_path, "a.mp3")

        FileManager(context, tmp_path / "a.wav", "MP3").delete_target_file(target)

        fake_time.sleep.assert_not_called()

    def test_stubborn_file_is_retried_with_a_pause_between_attempts(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        fake_time: MagicMock,
        failing_unlink: Callable[[Path, int], List[Path]],
        context: AppContext,
    ) -> None:
        """Five attempts are made with four pauses, and nothing is raised."""
        (target,) = make_files(tmp_path, "a.mp3")
        attempts = failing_unlink(target, 1000)

        FileManager(context, tmp_path / "a.wav", "MP3").delete_target_file(target)

        assert len(attempts) == 5
        assert fake_time.sleep.call_args_list == [call(0.2)] * 4
        assert target.exists()

    def test_removal_succeeds_when_a_later_attempt_works(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        fake_time: MagicMock,
        failing_unlink: Callable[[Path, int], List[Path]],
        context: AppContext,
    ) -> None:
        """Transient failures are survived."""
        (target,) = make_files(tmp_path, "a.mp3")
        attempts = failing_unlink(target, 2)

        FileManager(context, tmp_path / "a.wav", "MP3").delete_target_file(target)

        assert len(attempts) == 2
        assert fake_time.sleep.call_args_list == [call(0.2)] * 2
        assert not target.exists()

    def test_last_attempt_succeeding_needs_four_pauses(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        fake_time: MagicMock,
        failing_unlink: Callable[[Path, int], List[Path]],
        context: AppContext,
    ) -> None:
        """The fifth try is the last one."""
        (target,) = make_files(tmp_path, "a.mp3")
        failing_unlink(target, 4)

        FileManager(context, tmp_path / "a.wav", "MP3").delete_target_file(target)

        assert fake_time.sleep.call_count == 4
        assert not target.exists()

    def test_permission_change_errors_are_retried_too(
        self,
        tmp_path: Path,
        make_files: Callable[..., List[Path]],
        fake_time: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """A failing ``chmod`` counts as a failed attempt."""
        (target,) = make_files(tmp_path, "a.mp3")
        chmod = MagicMock(side_effect=PermissionError("not owner"))
        monkeypatch.setattr(Path, "chmod", chmod)

        FileManager(context, tmp_path / "a.wav", "MP3").delete_target_file(target)

        assert chmod.call_count == 5
        assert fake_time.sleep.call_count == 4
        assert target.exists()

    def test_target_in_the_output_directory_is_removed_without_touching_the_source(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """A normal cancellation with an output folder only removes the output."""
        (source,) = make_files(tmp_path / "in", "a.jpg")
        (target,) = make_files(tmp_path / "in" / "converted", "a.png")
        (unrelated,) = make_files(tmp_path / "in", "a.png")
        manager = FileManager(context, source, "PNG", tmp_path / "in" / "converted")

        manager.delete_target_file(target, tmp_path / "in" / "converted")

        assert not target.exists()
        assert source.exists()
        assert unrelated.exists()

    def test_missing_target_never_deletes_a_same_named_file_next_to_the_source(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """A failed conversion must not remove an unrelated file of the user."""
        (source,) = make_files(tmp_path / "in", "a.jpg")
        (unrelated,) = make_files(tmp_path / "in", "a.png")
        output_dir = tmp_path / "in" / "converted"
        output_dir.mkdir()
        manager = FileManager(context, source, "PNG", output_dir)

        manager.delete_target_file(output_dir / "a.png", output_dir)

        assert unrelated.exists()

    def test_nothing_else_is_touched_without_an_output_directory(
        self, tmp_path: Path, make_files: Callable[..., List[Path]], context: AppContext
    ) -> None:
        """Without an output directory only the target path is considered."""
        (source,) = make_files(tmp_path / "in", "a.jpg")
        (unrelated,) = make_files(tmp_path / "in", "a.png")
        manager = FileManager(context, source, "PNG")

        manager.delete_target_file(tmp_path / "elsewhere" / "a.png")

        assert source.exists()
        assert unrelated.exists()

    def test_unexpected_errors_in_the_fallback_are_suppressed(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Cleanup never raises, whatever the target object looks like."""
        manager = FileManager(context, tmp_path / "a.jpg", "PNG", tmp_path)
        target = SimpleNamespace(exists=lambda: False)

        manager.delete_target_file(target, tmp_path)


class TestTempManagerHandling:
    """Association and cleanup of a temporary file manager."""

    def test_set_temp_manager_stores_the_manager(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The manager is kept for later cleanup."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        temp_manager = TempFileManager(context.settings, directory=tmp_path)

        file_manager.set_temp_manager(temp_manager)

        assert file_manager.temp_manager is temp_manager

    def test_set_temp_manager_replaces_the_previous_one(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Only the latest manager is remembered."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        first_manager = TempFileManager(context.settings, directory=tmp_path)
        second_manager = TempFileManager(context.settings, directory=tmp_path)

        file_manager.set_temp_manager(first_manager)
        file_manager.set_temp_manager(second_manager)

        assert file_manager.temp_manager is second_manager

    def test_cleanup_without_a_manager_does_nothing(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """No temporary resources, no work."""
        FileManager(context, tmp_path / "a.wav", "MP3").cleanup_temp_files()

    @pytest.mark.parametrize("is_dir", [False, True], ids=["file", "directory"])
    def test_cleanup_removes_the_temporary_path(
        self, tmp_path: Path, is_dir: bool, context: AppContext
    ) -> None:
        """The managed file or directory is deleted."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        temp_manager = TempFileManager(
            context.settings, is_dir=is_dir, directory=tmp_path / "work"
        )
        temporary_path = temp_manager.__enter__()
        file_manager.set_temp_manager(temp_manager)

        file_manager.cleanup_temp_files()

        assert not temporary_path.exists()

    def test_cleanup_can_run_twice(self, tmp_path: Path, context: AppContext) -> None:
        """Repeated cleanup is harmless."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        temp_manager = TempFileManager(context.settings, directory=tmp_path / "work")
        temporary_path = temp_manager.__enter__()
        file_manager.set_temp_manager(temp_manager)

        file_manager.cleanup_temp_files()
        file_manager.cleanup_temp_files()

        assert not temporary_path.exists()

    def test_cleanup_calls_exit_without_exception_details(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The manager is closed the same way a ``with`` block would close it."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        temp_manager = MagicMock()
        file_manager.set_temp_manager(temp_manager)

        file_manager.cleanup_temp_files()

        temp_manager.__exit__.assert_called_once_with(None, None, None)

    def test_cleanup_suppresses_errors_from_the_manager(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A failing cleanup never breaks the conversion flow."""
        file_manager = FileManager(context, tmp_path / "a.wav", "MP3")
        temp_manager = MagicMock()
        temp_manager.__exit__.side_effect = RuntimeError("cleanup failed")
        file_manager.set_temp_manager(temp_manager)

        file_manager.cleanup_temp_files()

        temp_manager.__exit__.assert_called_once()
