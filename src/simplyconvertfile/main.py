#!/usr/bin/env python3
"""
SimplyConvertFile - Universal File Format Converter for Linux.

This module serves as the main entry point for the SimplyConvertFile application,
providing a unified interface for both single file and batch file conversions.

The application supports conversion between various file formats including:
- Images (JPEG, PNG, GIF, BMP, TIFF, WebP, etc.)
- Videos (MP4, AVI, MKV, MOV, WebM, etc.)
- Audio files (MP3, WAV, FLAC, OGG, AAC, etc.)
- Documents (PDF, DOCX, HTML, TXT, etc.)
- Archives (ZIP, TAR, 7Z, RAR, etc.)

Features:
- Single file conversion with format selection dialog
- Batch conversion for multiple files of the same type
- Progress tracking and cancellation support
- Comprehensive error handling and user notifications
- Configurable conversion templates and settings
- File picker dialog when launched without arguments
- Cross-platform compatibility (Linux-focused)

Usage:
    simplyconvertfile [--pick] [--to FORMAT] [file_path ...]

    With --pick and no file paths, opens the file picker directly.
    With --to, files are converted without any window.
    When called without arguments, opens a window to drop or pick files.
    When called with file paths, proceeds directly to conversion.

Examples:
    # Launch the start window
    simplyconvertfile

    # Convert single image
    simplyconvertfile image.jpg

    # Convert multiple images to PNG
    simplyconvertfile image1.jpg image2.bmp image3.tiff

    # Convert video file
    simplyconvertfile video.mp4

Note:
    For batch conversions, all files must belong to the same format group
    (e.g., all images, all videos, etc.).
"""

import argparse
import sys
import traceback
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from simplyconvertfile import APP_URL
from simplyconvertfile.actions import Action, BatchAction
from simplyconvertfile.bootstrap import create_context
from simplyconvertfile.context import AppContext


class LazyVersionAction(argparse.Action):
    """Print a version string built on demand, then exit.

    The stock ``version`` action needs the text up front, which would read the
    installed package metadata on every start.
    """

    def __init__(
        self,
        option_strings: Sequence[str],
        version_factory: Callable[[], str],
        dest: str = argparse.SUPPRESS,
        default: str = argparse.SUPPRESS,
        help: str = "show program's version number and exit",
    ) -> None:
        """Store the factory that builds the version string.

        Args:
            option_strings: Option names that trigger the action.
            version_factory: Function returning the text to print.
            dest: Attribute name; unused because nothing is stored.
            default: Default value; suppressed so the namespace stays clean.
            help: Help text shown for the option.
        """
        super().__init__(
            option_strings=option_strings,
            dest=dest,
            default=default,
            nargs=0,
            help=help,
        )
        self.version_factory = version_factory

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: Optional[str] = None,
    ) -> None:
        """Print the version and end the program.

        Args:
            parser: Parser that found the option.
            namespace: Namespace being filled; unused.
            values: Option values; unused.
            option_string: Option that was found.
        """
        print(self.version_factory())
        parser.exit()


def _get_supported_extensions(context: AppContext) -> List[str]:
    """Get all supported file extensions from the format configuration.

    Args:
        context: Application services.

    Returns:
        List[str]: Sorted list of supported extensions (lowercase, without dots).
    """
    try:
        return sorted({name.lower() for name in context.formats.get_source_formats()})
    except Exception:
        # Fallback list of common extensions
        return [
            "7z",
            "aac",
            "ac3",
            "aiff",
            "alac",
            "avi",
            "avif",
            "bmp",
            "caf",
            "cr2",
            "csv",
            "deb",
            "dmg",
            "doc",
            "docx",
            "epub",
            "flac",
            "gif",
            "heic",
            "heif",
            "htm",
            "html",
            "ico",
            "iso",
            "jpeg",
            "jpg",
            "json",
            "m4a",
            "m4v",
            "md",
            "mka",
            "mkv",
            "mobi",
            "mov",
            "mp3",
            "mp4",
            "mpeg",
            "mpg",
            "mts",
            "odp",
            "ods",
            "odt",
            "ogg",
            "opus",
            "pdf",
            "png",
            "ppt",
            "pptx",
            "rar",
            "raw",
            "rpm",
            "rtf",
            "svg",
            "tar",
            "tar.bz2",
            "tar.gz",
            "tar.lzma",
            "tar.lzo",
            "tar.xz",
            "tgz",
            "tif",
            "tiff",
            "ts",
            "txt",
            "wav",
            "webm",
            "webp",
            "wma",
            "wmv",
            "xls",
            "xlsx",
            "xml",
            "yaml",
            "yml",
            "zip",
        ]


def _open_launcher(context: AppContext) -> Optional[List[str]]:
    """Show the start window where the files to convert are collected.

    Args:
        context: Application services.

    Returns:
        Optional[List[str]]: Files to convert, or None if the window was closed.
    """
    from simplyconvertfile.ui.launcher import LauncherWindow

    launcher = LauncherWindow(
        context,
        _get_supported_extensions(context),
        lambda parent: _open_file_chooser(context, parent),
    )
    return launcher.run()


def _open_file_chooser(
    context: AppContext, parent: Optional[object] = None
) -> Optional[List[str]]:
    """Open a GTK file chooser dialog for selecting files to convert.

    Args:
        context: Application services.
        parent: Window the dialog stays on top of.

    Returns:
        Optional[List[str]]: List of selected file paths, or None if cancelled.
    """
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    # Ensure app is initialized (icon, name)
    from simplyconvertfile.ui.icons import _ensure_app_initialized
    from simplyconvertfile.ui.keyboard import close_on_shortcuts

    _ensure_app_initialized(context.logger, context.text)

    dialog = Gtk.FileChooserDialog(
        title=context.text.UI.APPLICATION_TITLE,
        action=Gtk.FileChooserAction.OPEN,
    )
    dialog.add_buttons(
        context.text.UI.CANCEL_BUTTON_LABEL,
        Gtk.ResponseType.CANCEL,
        context.text.UI.OK_BUTTON_LABEL,
        Gtk.ResponseType.OK,
    )
    if parent is not None:
        dialog.set_transient_for(parent)
        dialog.set_modal(True)

    close_on_shortcuts(dialog)
    dialog.set_select_multiple(True)
    dialog.set_default_response(Gtk.ResponseType.OK)

    # Add filter for supported formats
    supported_filter = Gtk.FileFilter()
    supported_filter.set_name(context.text.UI.SUPPORTED_FORMATS_FILTER_LABEL)
    for ext in _get_supported_extensions(context):
        supported_filter.add_pattern(f"*.{ext}")
        supported_filter.add_pattern(f"*.{ext.upper()}")
    dialog.add_filter(supported_filter)

    # Add "All files" filter
    all_filter = Gtk.FileFilter()
    all_filter.set_name(context.text.UI.ALL_FILES_FILTER_LABEL)
    all_filter.add_pattern("*")
    dialog.add_filter(all_filter)

    response = dialog.run()
    file_paths = None

    if response == Gtk.ResponseType.OK:
        file_paths = dialog.get_filenames()
        context.logger.debug("Files selected via file chooser: {}", file_paths)

    dialog.destroy()

    # Process pending GTK events to ensure dialog is fully closed
    while Gtk.events_pending():
        Gtk.main_iteration()

    return file_paths


def _open_settings(context: AppContext) -> None:
    """Show the settings editor on its own, without the start window.

    Args:
        context: Application services.
    """
    from simplyconvertfile.ui.icons import _ensure_app_initialized
    from simplyconvertfile.ui.settings_editor import SettingsEditorDialog

    _ensure_app_initialized(context.logger, context.text)
    SettingsEditorDialog(context, None).run()


def _is_headless(arguments: Sequence[str]) -> bool:
    """Tell whether the arguments ask for a run without windows or notifications.

    Needed before the real parser exists, because creating the context can
    already raise a desktop notification.

    Args:
        arguments: Command line arguments without the program name.

    Returns:
        bool: True if ``--to`` was given.
    """
    parser = argparse.ArgumentParser(add_help=False)
    # The value is optional here, so that the real parser reports a missing one.
    parser.add_argument("--to", nargs="?", const="")
    known_arguments, _ = parser.parse_known_args(arguments)

    return known_arguments.to is not None


def main() -> None:
    """Main entry point for the SimplyConvertFile application.

    Parses command-line arguments and executes the appropriate conversion workflow
    based on the number of files provided. When no files are given, opens a
    window to drop or pick files interactively.

    Command-line Usage:
        simplyconvertfile [file_path ...]

    Args:
        None (reads from sys.argv)

    Returns:
        None

    Raises:
        SystemExit: With code 1 if invalid usage or conversion fails
    """
    context = create_context(desktop_alerts=not _is_headless(sys.argv[1:]))
    logger = context.logger
    text = context.text

    context.settings.start_remote_check()
    logger.info("SimplyConvertFile application started")
    logger.debug("Command line arguments: {}", sys.argv)

    parser = argparse.ArgumentParser(
        prog="simplyconvertfile",
        description=text.CLI.APPLICATION_DESCRIPTION,
        epilog=text.CLI.GITHUB_LINK_MESSAGE.format(url=APP_URL),
    )

    def build_version_string() -> str:
        from simplyconvertfile import __version__

        settings_version = context.settings.get("version")
        return f"SimplyConvertFile {__version__} (settings version {settings_version})"

    parser.add_argument(
        "--version",
        "-v",
        action=LazyVersionAction,
        version_factory=build_version_string,
    )
    parser.add_argument(
        "files",
        nargs="*",
        help=text.CLI.FILES_ARGUMENT_HELP,
    )
    parser.add_argument(
        "--pick",
        action="store_true",
        help=text.CLI.PICK_ARGUMENT_HELP,
    )
    parser.add_argument(
        "--settings",
        action="store_true",
        help=text.CLI.SETTINGS_ARGUMENT_HELP,
    )
    parser.add_argument(
        "--to",
        dest="target_format",
        metavar="FORMAT",
        help=text.CLI.TO_ARGUMENT_HELP,
    )
    args = parser.parse_args()

    file_paths: List[str] = args.files

    if args.target_format is not None:
        if not file_paths or not args.target_format:
            parser.error(text.CLI.TO_REQUIRES_FILES_MESSAGE)

        from simplyconvertfile.cli import convert_headless

        sys.exit(convert_headless(context, file_paths, args.target_format))

    if args.settings:
        _open_settings(context)
        sys.exit(0)

    # If no files provided, ask for them
    if not file_paths:
        open_selection = _open_file_chooser if args.pick else _open_launcher
        logger.info("No files provided, asking with {}", open_selection.__name__)
        selected = open_selection(context)
        if selected:
            file_paths = selected
        else:
            logger.info("File selection closed by user")
            sys.exit(0)

    logger.debug("Processing {} file(s): {}", len(file_paths), file_paths)

    try:
        if len(file_paths) == 1:
            logger.info("Starting single file conversion")
            action = Action(context, Path(file_paths[0]))

        else:
            logger.info("Starting batch conversion with {} files", len(file_paths))
            action = BatchAction(context, file_paths)

        succeeded = action.run()

    except Exception as e:
        logger.error("Conversion failed with error: {}", str(e))
        logger.error("Traceback:\n{}", traceback.format_exc())
        raise

    if not succeeded:
        logger.error("Conversion action did not complete successfully")
        sys.exit(1)

    logger.info("Conversion action completed successfully")


if __name__ == "__main__":
    main()
