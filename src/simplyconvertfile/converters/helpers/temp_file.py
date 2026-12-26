#!/usr/bin/python3
"""
Temporary file management utilities for converters.

This module provides context manager for temporary file/directory creation
and cleanup, ensuring proper resource management during conversions.
"""

import contextlib
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

from simplyconvertfile.config.settings import SettingsManager


class TempFileManager:
    """Context manager for temporary file/directory creation and cleanup.

    Ensures proper cleanup of temporary files and directories even when errors occur.
    Provides configurable temporary file management with fallback to system defaults.

    Attributes:
        is_dir: Whether to create a temporary directory instead of a file.
        suffix: File suffix for temporary files.
        prefix: File prefix for temporary files.
        directory: Directory where temporary files should be created.
        path: The created temporary file/directory path (set during __enter__).
        companions: Other managers that are cleaned up together with this one.

    Examples:
        >>> # Create a temporary file
        >>> with TempFileManager(settings_manager) as temp_file:
        ...     # Use temp_file for operations
        ...     pass
        >>> # File is automatically cleaned up

        >>> # Create a temporary directory
        >>> with TempFileManager(settings_manager, is_dir=True) as temp_dir:
        ...     # Use temp_dir for operations
        ...     pass
        >>> # Directory is automatically cleaned up
    """

    def __init__(
        self,
        settings_manager: SettingsManager,
        is_dir: bool = False,
        suffix: str = "",
        prefix: str = "",
        directory: Optional[Path] = None,
    ):
        """Initialize the temporary file manager.

        Args:
            settings_manager: Source of the default directory, suffix and prefix.
            is_dir: If True, create a temporary directory instead of a file.
            suffix: File extension for temporary files (uses default if empty).
            prefix: Prefix for temporary file/directory names (uses the
                ``directory_prefix`` setting for directories and the
                ``file_prefix`` setting for files if empty).
            directory: Directory to create temporary files in (uses default if None).
        """
        temporary_settings = settings_manager.get("temporary", {})
        self.is_dir = is_dir
        self.suffix = suffix or temporary_settings.get("file_suffix", ".tmp")
        prefix_setting = "directory_prefix" if is_dir else "file_prefix"
        self.prefix = prefix or temporary_settings.get(prefix_setting, "convert_file_")
        self.directory = directory or Path(temporary_settings.get("directory", "/tmp"))
        self.path: Optional[Path] = None
        self.companions: List["TempFileManager"] = []

        if not self.directory.exists():
            self.directory.mkdir(parents=True, exist_ok=True)

    def __enter__(self) -> Path:
        """Create and return temporary file or directory path.

        Creates either a temporary file or directory based on the is_dir setting.
        The path is stored internally and returned for use.

        Returns:
            Path: Path to the created temporary file or directory.

        Raises:
            OSError: If temporary file/directory creation fails.
        """
        if self.is_dir:
            self.path = Path(tempfile.mkdtemp(prefix=self.prefix, dir=self.directory))
        else:
            temp_file = tempfile.NamedTemporaryFile(
                delete=False, suffix=self.suffix, prefix=self.prefix, dir=self.directory
            )
            self.path = Path(temp_file.name)
            temp_file.close()
        return self.path

    def __exit__(self, *_) -> None:
        """Clean up temporary file or directory.

        Removes the temporary file or directory created during __enter__, and
        those of its companions. Suppresses OSError exceptions to ensure cleanup
        doesn't raise errors.

        Args:
            *_: Exception information (ignored, cleanup always attempted).
        """
        if self.path and self.path.exists():
            with contextlib.suppress(OSError):
                if self.is_dir:
                    shutil.rmtree(self.path)
                else:
                    self.path.unlink()

        for companion in self.companions:
            companion.__exit__(None, None, None)
