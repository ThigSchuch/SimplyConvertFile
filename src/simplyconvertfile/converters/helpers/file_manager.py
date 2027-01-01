#!/usr/bin/python3
"""
File management utilities for converters.

This module provides common file management functionality used across
different converter implementations.
"""

import contextlib
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.temp_file import TempFileManager

NANOSECONDS_PER_SECOND = 1_000_000_000
# Some file systems round modification times down by a couple of seconds.
TIMESTAMP_TOLERANCE_SECONDS = 2
WORK_FOLDER_PREFIX = ".simplyconvertfile-"
PAGE_NUMBER_PATTERN = re.compile(r"-[0-9]+(?=\.)")


@dataclass
class FolderContents:
    """What a folder holds, so that a long batch lists it only once.

    Attributes:
        names: The names this run must not delete.
        paged_names: Stem and extension of every name with a page number, such
            as ``("photo", ".png")`` for ``photo-1.png``.
    """

    names: Set[str]
    paged_names: Set[Tuple[str, str]]

    def add(self, name: str) -> None:
        """Add a file or folder.

        Args:
            name: Its name, without the folder.
        """
        self.names.add(name)
        self.paged_names.update(
            (name[: page_number.start()], name[page_number.end() :])
            for page_number in PAGE_NUMBER_PATTERN.finditer(name)
        )


class FileManager:
    """Handles file operations and management for converters.

    Provides utilities for target file naming, temporary file management,
    and file cleanup operations. Manages the lifecycle of output files
    and ensures proper cleanup of temporary resources.

    Attributes:
        source_file: The original file being converted.
        target_format: The target format extension (uppercase).
        output_dir: Optional directory for output files.
        temp_manager: Optional temporary file manager instance.

    Examples:
        >>> source = Path("/tmp/video.mp4")
        >>> manager = FileManager(context, source, "MP3", Path("/tmp/output"))
        >>> target = manager.get_target_file()
        >>> print(target)
        /tmp/output/video.mp3
    """

    # Shared by every instance, since each file of a batch has its own.
    _folders: Dict[Path, FolderContents] = {}

    def __init__(
        self,
        context: AppContext,
        source_file: Path,
        target_format: str,
        output_dir: Optional[Path] = None,
    ):
        """Initialize the file manager.

        Args:
            context: Application services.
            source_file: Path to the source file being converted.
            target_format: Target format extension (will be converted to uppercase).
            output_dir: Optional directory where output files should be placed.
                       If None, files are placed in the source file's directory.
        """
        self.validator = context.validator
        self.logger = context.logger
        self.source_file = source_file
        self.target_format = target_format.upper()
        self.output_dir = output_dir
        self.temp_manager: Optional[TempFileManager] = None

    def get_target_file(self) -> Path:
        """Generate the target file path based on source file and output directory.

        Creates a target filename by replacing the source file's extension
        with the target format. Properly handles compound extensions like .tar.bz2.
        Places the file in the specified output directory or the source file's
        directory if no output directory is set.

        Returns:
            Path: Complete path to the target output file.

        Examples:
            >>> source = Path("/home/user/document.docx")
            >>> manager = FileManager(context, source, "PDF", Path("/tmp/converted"))
            >>> target = manager.get_target_file()
            >>> print(target)
            /tmp/converted/document.pdf

            >>> source = Path("/home/user/archive.tar.bz2")
            >>> manager = FileManager(context, source, "TAR.XZ", Path("/tmp/converted"))
            >>> target = manager.get_target_file()
            >>> print(target)
            /tmp/converted/archive.tar.xz
        """
        base_name, _ = self.validator.get_base_name_and_extension(self.source_file)
        target_name = f"{base_name}.{self.target_format.lower()}"

        if self.output_dir:
            return self.output_dir / target_name
        else:
            return self.source_file.parent / target_name

    def ensure_unique_filename(self, target_file: Path) -> Path:
        """Ensure the target file has a unique name by appending numbers if needed.

        Checks if the target file already exists and generates a unique filename
        by appending a counter in parentheses if conflicts are found.
        Properly handles compound extensions like .tar.xz.

        Args:
            target_file: The initial target file path to check for uniqueness.

        Returns:
            Path: A unique target file path that doesn't conflict with existing files.

        Examples:
            >>> existing_file = Path("/tmp/test.mp3")
            >>> # Assume /tmp/test.mp3 already exists
            >>> manager = FileManager(context, Path("/tmp/source.wav"), "MP3")
            >>> unique = manager.ensure_unique_filename(existing_file)
            >>> print(unique)
            /tmp/test (1).mp3

            >>> existing_file = Path("/tmp/archive.tar.xz")
            >>> # Assume /tmp/archive.tar.xz already exists
            >>> manager = FileManager(context, Path("/tmp/source.tar.bz2"), "TAR.XZ")
            >>> unique = manager.ensure_unique_filename(existing_file)
            >>> print(unique)
            /tmp/archive (1).tar.xz
        """
        if not target_file.exists():
            return target_file

        base_name, extension = self.validator.get_base_name_and_extension(target_file)

        parent_dir = target_file.parent
        counter = 1

        while target_file.exists():
            new_name = f"{base_name} ({counter}){extension}"
            target_file = parent_dir / new_name
            counter += 1

        return target_file

    def choose_work_file(self, target_file: Path) -> Path:
        """Choose where the tool writes, so that its pages replace nothing.

        Whether a tool writes ``name-N`` pages is only known afterwards, so when
        such files already exist it gets a folder of its own next to them.

        Args:
            target_file: The file the conversion is meant to produce.

        Returns:
            Path: The target itself, or a file in a folder that does not exist yet.
        """
        folder = target_file.parent
        self.remember_existing_files(folder)

        name_parts = self.validator.get_base_name_and_extension(target_file)
        if name_parts not in self._folders[folder].paged_names:
            return target_file

        folder_name = f"{WORK_FOLDER_PREFIX}{uuid.uuid4().hex}"
        return folder / folder_name / target_file.name

    def publish_outputs(self, work_folder: Path, target_file: Path) -> Path:
        """Move everything out of a work folder without replacing anything.

        Args:
            work_folder: Folder the tool wrote to.
            target_file: The file the conversion was meant to produce.

        Returns:
            Path: Where the main output ended up.

        Raises:
            OSError: If an output cannot be moved.
        """
        base_name, _ = self.validator.get_base_name_and_extension(target_file)
        published_target = target_file

        for output in list(work_folder.iterdir()):
            wanted = target_file.parent / output.name
            if output.is_dir():
                destination = self._unused_folder(wanted)
            else:
                destination = self.ensure_unique_filename(wanted)

            output.rename(destination)
            self.keep_file(destination)
            if output.name in (target_file.name, base_name):
                published_target = destination

        return published_target

    def delete_work_folder(self, work_folder: Path) -> None:
        """Delete a work folder and whatever an unfinished conversion left in it.

        Args:
            work_folder: Folder the tool wrote to.
        """
        if work_folder.name.startswith(WORK_FOLDER_PREFIX):
            shutil.rmtree(work_folder, ignore_errors=True)

    def collect_numbered_outputs(
        self, target_file: Path, started_ns: int
    ) -> Optional[Path]:
        """Gather the numbered files of a multi-frame conversion into one folder.

        A source with several frames or pages, such as an animated GIF or a PDF,
        makes the image tools write ``name-0.png``, ``name-1.png`` and so on, and
        no ``name.png``. The numbered files written since ``started_ns`` are moved
        into a new folder named after the target without its extension.

        Args:
            target_file: The file the conversion was meant to write.
            started_ns: ``time.time_ns()`` taken before the conversion started.

        Returns:
            Optional[Path]: The new folder, or ``None`` when the target exists or no
                numbered file was written.
        """
        if target_file.exists():
            return None

        numbered_files = self._find_numbered_outputs(target_file, started_ns)
        if not numbered_files:
            return None

        base_name, _ = self.validator.get_base_name_and_extension(target_file)
        folder = self._unused_folder(target_file.parent / base_name)

        try:
            folder.mkdir()
            for numbered_file in numbered_files:
                numbered_file.replace(folder / numbered_file.name)
        except OSError as error:
            self.logger.warning("Could not gather the numbered files: {}", error)
            return None

        self.logger.info("Moved {} files into {}", len(numbered_files), folder)
        return folder

    def remember_existing_files(self, folder: Path) -> None:
        """Note what a folder holds before this run first writes to it.

        Args:
            folder: Folder that is about to receive an output.
        """
        if folder in self._folders:
            return

        contents = self._folders[folder] = FolderContents(set(), set())
        with contextlib.suppress(OSError):
            for name in os.listdir(folder):
                contents.add(name)

    def keep_file(self, output_file: Path) -> None:
        """Protect a finished output from the cleanup of a later conversion.

        Args:
            output_file: File or folder that a conversion completed.
        """
        if output_file.parent in self._folders:
            self._folders[output_file.parent].add(output_file.name)

    def note_leftover_pages(self, target_file: Path) -> None:
        """Keep the pages of a failed conversion apart from those of a later one.

        Args:
            target_file: The file the conversion was meant to write.
        """
        folder = self._folders.get(target_file.parent)
        if folder and self._find_numbered_outputs(target_file):
            folder.paged_names.add(
                self.validator.get_base_name_and_extension(target_file)
            )

    def delete_new_numbered_outputs(self, target_file: Path, started_ns: int) -> None:
        """Delete the ``name-N`` pages an unfinished conversion wrote.

        Args:
            target_file: The file the conversion was meant to write.
            started_ns: ``time.time_ns()`` taken before the conversion started.
        """
        folder = self._folders.get(target_file.parent)
        names_to_keep = folder.names if folder else set()
        for numbered_file in self._find_numbered_outputs(target_file, started_ns):
            if numbered_file.name not in names_to_keep:
                with contextlib.suppress(OSError):
                    numbered_file.unlink()

    def _find_numbered_outputs(
        self, target_file: Path, started_ns: int = 0
    ) -> List[Path]:
        """List the ``name-N`` files written next to a target since a given time.

        Args:
            target_file: The file the conversion was meant to write.
            started_ns: ``time.time_ns()`` taken before the conversion started,
                or zero for files of any age.

        Returns:
            List[Path]: The matching files, in no particular order.
        """
        base_name, extension = self.validator.get_base_name_and_extension(target_file)
        pattern = re.compile(f"{re.escape(base_name)}-[0-9]+{re.escape(extension)}")
        oldest_ns = started_ns - TIMESTAMP_TOLERANCE_SECONDS * NANOSECONDS_PER_SECOND

        numbered_files: List[Path] = []
        try:
            with os.scandir(target_file.parent) as entries:
                for entry in entries:
                    if (
                        pattern.fullmatch(entry.name)
                        and entry.is_file()
                        and entry.stat().st_mtime_ns >= oldest_ns
                    ):
                        numbered_files.append(Path(entry.path))
        except OSError:
            return []

        return numbered_files

    @staticmethod
    def _unused_folder(folder: Path) -> Path:
        """Return ``folder``, or the first ``folder (N)`` that does not exist.

        Args:
            folder: The preferred folder path.

        Returns:
            Path: A path that is free.
        """
        candidate = folder
        counter = 1

        while candidate.exists():
            candidate = folder.with_name(f"{folder.name} ({counter})")
            counter += 1

        return candidate

    def delete_target_file(self, target_file: Path) -> None:
        """Delete the target file with retries for stubborn files.

        Attempts to delete the target file with multiple retries and permission
        fixes for files that may be locked or have permission issues. Nothing
        else is deleted, whatever its name.

        Args:
            target_file: The file to delete.

        Examples:
            >>> target = Path("/tmp/converted.mp3")
            >>> manager.delete_target_file(target)
            # File is deleted with retries if needed
        """
        for attempt in range(5):
            try:
                if target_file.exists():
                    target_file.chmod(0o666)
                    target_file.unlink()
                    break
            except OSError:
                if attempt < 4:
                    time.sleep(0.2)

    def cleanup_temp_files(self) -> None:
        """Clean up any temporary files created during conversion.

        Safely cleans up temporary files managed by the TempFileManager,
        suppressing any exceptions that might occur during cleanup.

        Examples:
            >>> manager = FileManager(context, Path("/tmp/input.mp4"), "MP3")
            >>> temp_mgr = TempFileManager(settings_manager)
            >>> manager.set_temp_manager(temp_mgr)
            >>> # ... conversion operations ...
            >>> manager.cleanup_temp_files()  # Temp files are cleaned up
        """
        if self.temp_manager:
            with contextlib.suppress(Exception):
                self.temp_manager.__exit__(None, None, None)

    def set_temp_manager(self, temp_manager: TempFileManager) -> None:
        """Set the temporary file manager for this file manager instance.

        Associates a TempFileManager instance with this FileManager for
        coordinated temporary file lifecycle management.

        Args:
            temp_manager: The TempFileManager instance to use for temporary
                         file operations.

        Examples:
            >>> manager = FileManager(context, Path("/tmp/input.mp4"), "MP3")
            >>> temp_mgr = TempFileManager(settings_manager)
            >>> manager.set_temp_manager(temp_mgr)
        """
        self.temp_manager = temp_manager
