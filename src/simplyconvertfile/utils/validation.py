#!/usr/bin/python3
"""
File validation utilities for simplyconvertfile action.

This module provides centralized file validation logic used across
single and batch conversion operations.
"""

from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Set, Tuple

from simplyconvertfile.config.formats import FormatConfiguration
from simplyconvertfile.utils.logging import Logger
from simplyconvertfile.utils.text import Text


class FileValidator:
    """Utility class for validating files and formats for conversion operations.

    Provides centralized validation logic to reduce duplication between
    single file and batch conversion actions. Handles file existence,
    format recognition, and conversion compatibility checks.

    Examples:
        >>> from pathlib import Path
        >>> validator = FileValidator(formats, logger, text)
        >>> file_path = Path("/tmp/test.jpg")
        >>> is_valid, error = validator.validate_single_file(file_path)
        >>> if not is_valid:
        ...     print(f"Error: {error}")
    """

    def __init__(
        self, formats: FormatConfiguration, logger: Logger, text: Text
    ) -> None:
        """Initialize the validator.

        Args:
            formats: Supported formats and groups.
            logger: Logger used for debug output.
            text: Translated messages.
        """
        self.formats = formats
        self._format_names = {
            name.lower(): name
            for group in formats._format_groups.values()
            for name in group.formats
        }
        self.logger = logger
        self.text = text

    def validate_single_file(self, file_path: Path) -> Tuple[bool, Optional[str]]:
        """Validate that a single file exists and is convertible.

        Performs comprehensive validation including:
        - File existence check
        - File vs directory validation
        - Extension presence validation
        - Format group recognition (handles compound extensions like .tar.bz2)

        Args:
            file_path: Path to the file to validate.

        Returns:
            Tuple[bool, Optional[str]]: A tuple containing:
                - bool: True if file is valid for conversion, False otherwise
                - Optional[str]: Error message if validation failed, None if valid

        Examples:
            >>> file_path = Path("/tmp/test.jpg")
            >>> is_valid, error = validator.validate_single_file(file_path)
            >>> if not is_valid:
            ...     print(f"Validation failed: {error}")
        """
        self.logger.debug("Validating single file: {}", file_path)
        if not file_path.exists():
            self.logger.debug("File does not exist: {}", file_path)
            return False, self.text.Validation.FILE_NOT_FOUND_MESSAGE.format(
                path=file_path
            )

        if not file_path.is_file():
            self.logger.debug("Path is not a file: {}", file_path)
            return False, self.text.Validation.INVALID_FILE_MESSAGE.format(
                path=file_path
            )

        if not file_path.suffix:
            self.logger.debug("File has no extension: {}", file_path)
            return False, self.text.Validation.MISSING_EXTENSION_MESSAGE.format(
                path=file_path
            )

        file_format = self.get_file_format(file_path)
        if not file_format:
            self.logger.debug("File has an empty extension: {}", file_path)
            return False, self.text.Validation.MISSING_EXTENSION_MESSAGE.format(
                path=file_path
            )

        format_group = self.formats.get_format_group(file_format)
        if not format_group:
            if self.formats.get_available_formats(file_format):
                self.logger.debug(
                    "Unknown source format {} is supported by special conversion rules",
                    file_format,
                )
                return True, None

            self.logger.debug("Unsupported format: {}", file_format)
            return False, self.text.Validation.UNSUPPORTED_FORMAT_ERROR_MESSAGE.format(
                extension=file_format
            )

        self.logger.debug(
            "File validation successful: {} (group: {})", file_path, format_group
        )
        return True, None

    def get_file_format(self, file_path: Path) -> str:
        """Get the format of a file based on its extension.

        Extracts the file extension and validates it against known format groups.
        Dynamically handles compound extensions (like .tar.bz2) by checking all
        registered formats in the configuration. Falls back to simple extension
        if no registered format matches.

        Args:
            file_path: Path to the file to analyze.

        Returns:
            str: The uppercase file format extension (without the dot).
                 Returns empty string if file has no extension.

        Examples:
            >>> file_path = Path("/tmp/photo.jpg")
            >>> fmt = validator.get_file_format(file_path)
            >>> print(fmt)
            'JPG'
            >>> file_path = Path("/tmp/archive.tar.bz2")
            >>> fmt = validator.get_file_format(file_path)
            >>> print(fmt)
            'TAR.BZ2'
            >>> file_path = Path("/tmp/noext")
            >>> fmt = validator.get_file_format(file_path)
            >>> print(fmt)
            ''
        """
        self.logger.debug("Getting file format for: {}", file_path)
        if not file_path.suffix:
            self.logger.debug("File has no extension")
            return ""

        # From the first dot on, so that .tar.gz is found before .gz.
        extension = file_path.name.lower()
        while "." in extension:
            extension = extension.partition(".")[2]
            format_name = self._format_names.get(extension)
            if format_name:
                self.logger.debug("Format recognized: {}", format_name)
                return format_name

        fallback_format = file_path.suffix[1:].upper()
        self.logger.debug("Using fallback format: {}", fallback_format)
        return fallback_format

    @lru_cache(maxsize=512)
    def get_base_name_and_extension(self, file_path: Path) -> tuple[str, str]:
        """Extract base name and extension from a file path.

        Handles both simple extensions (.pdf, .jpg) and compound extensions
        (.tar.bz2, .tar.gz, .tar.xz) by using the format configuration.

        Args:
            file_path: The file path to analyze.

        Returns:
            tuple[str, str]: A tuple of (base_name, extension) where:
                - base_name is the filename without any extension
                - extension is the full extension including the dot (e.g., ".tar.xz")

        Examples:
            >>> validator.get_base_name_and_extension(Path("archive.tar.bz2"))
            ('archive', '.tar.bz2')
            >>> validator.get_base_name_and_extension(Path("document.pdf"))
            ('document', '.pdf')
            >>> validator.get_base_name_and_extension(Path("noext"))
            ('noext', '')
        """
        file_format = self.get_file_format(file_path)

        if file_format:
            extension = "." + file_format.lower()
            filename_lower = file_path.name.lower()

            if filename_lower.endswith(extension):
                base_name = file_path.name[: -len(extension)]
                return base_name, extension

        return file_path.stem, file_path.suffix

    def validate_file_list(
        self,
        file_paths: List[Path],
    ) -> Tuple[List[Path], Set[str], List[str]]:
        """Validate a list of files and categorize them by format group.

        Processes multiple files, validating each one and collecting results.
        Groups valid files by their format groups and collects all error messages.
        Handles compound extensions like .tar.bz2 properly.

        Args:
            file_paths: List of file paths to validate.

        Returns:
            Tuple[List[Path], Set[str], List[str]]: A tuple containing:
                - List[Path]: Valid files that can be converted
                - Set[str]: Format groups detected among valid files
                - List[str]: Error messages for invalid files

        Examples:
            >>> files = [Path("/tmp/photo.jpg"), Path("/tmp/video.mp4")]
            >>> valid, groups, errors = validator.validate_file_list(files)
            >>> print(f"Valid files: {len(valid)}, Groups: {groups}")
        """
        self.logger.debug("Validating file list with {} files", len(file_paths))
        valid_files = []
        detected_groups = set()
        error_messages = []

        for file_path in file_paths:
            is_valid, error_msg = self.validate_single_file(file_path)
            if not is_valid:
                error_messages.append(error_msg)
                continue

            file_format = self.get_file_format(file_path)
            format_group = self.formats.get_format_group(file_format)
            if format_group:
                valid_files.append(file_path)
                detected_groups.add(format_group)
            elif self.formats.get_available_formats(file_format):
                valid_files.append(file_path)
                detected_groups.add("SPECIAL")

        self.logger.debug(
            "File list validation complete: {} valid files, {} groups, {} errors",
            len(valid_files),
            len(detected_groups),
            len(error_messages),
        )
        return valid_files, detected_groups, error_messages

    def get_available_formats(self, source_format: str) -> Tuple[str, ...]:
        """Get available target formats for a source format.

        Retrieves all possible target formats that the given source format
        can be converted to, respecting format restrictions and special rules.

        Args:
            source_format: The source file format (case-insensitive).

        Returns:
            Tuple[str, ...]: Sorted tuple of available target format names.

        Examples:
            >>> formats = validator.get_available_formats("JPEG")
            >>> print(formats[:3])  # Show first 3 formats
            ('BMP', 'PNG', 'TIFF')
        """
        formats = (
            self.formats.get_available_formats(source_format) if source_format else ()
        )
        self.logger.debug(
            "Available formats for {}: {} formats", source_format, len(formats)
        )
        return formats

    def get_default_format(self, source_format: str) -> Optional[str]:
        """Get the default target format for a source format.

        Returns the recommended default target format for conversions
        from the specified source format.

        Args:
            source_format: The source file format (case-insensitive).

        Returns:
            Optional[str]: Default target format name, or None if not available.

        Examples:
            >>> default = validator.get_default_format("JPEG")
            >>> print(default)
            'PNG'
        """
        default_format = self.formats.get_default_format(source_format)
        self.logger.debug("Default format for {}: {}", source_format, default_format)
        return default_format
