"""Conversion from the command line, without windows or notifications."""

import os
import signal
import sys
import threading
from pathlib import Path
from types import FrameType
from typing import List, Optional, Sequence, TextIO

from simplyconvertfile.actions.batch_helpers import OutputManager
from simplyconvertfile.context import AppContext
from simplyconvertfile.core import ConverterFactory

SUCCESS_EXIT_CODE = 0
FAILURE_EXIT_CODE = 1
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


def convert_headless(
    context: AppContext, file_paths: Sequence[str], target_format: str
) -> int:
    """Convert every file to one format and report each result.

    Args:
        context: Application services.
        file_paths: Files to convert.
        target_format: Format to convert to, in any case.

    Returns:
        int: Process exit code; zero only if every file was converted.
    """
    context.notification.settings = {"enabled": False}
    if context.settings.user_file_rejected:
        notifications = context.text.Notifications
        _write_line(
            f"{notifications.USER_SETTINGS_CORRUPTED_TITLE}: "
            f"{notifications.USER_SETTINGS_CORRUPTED_MESSAGE}",
            sys.stderr,
        )

    stop_requested = threading.Event()

    def request_stop(_signal_number: int, _frame: Optional[FrameType]) -> None:
        stop_requested.set()

    stop_signals = list(STOP_SIGNALS)
    # nohup ignores the hangup on purpose, so that a run outlives its terminal.
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        stop_signals.append(signal.SIGHUP)

    previous_handlers = {
        stop_signal: signal.signal(stop_signal, request_stop)
        for stop_signal in stop_signals
    }

    try:
        return _convert_files(context, file_paths, target_format, stop_requested)
    finally:
        for stop_signal, handler in previous_handlers.items():
            signal.signal(stop_signal, handler)


def _convert_files(
    context: AppContext,
    file_paths: Sequence[str],
    target_format: str,
    stop_requested: threading.Event,
) -> int:
    """Convert the files one by one until they are done or a stop is requested."""
    exit_code = SUCCESS_EXIT_CODE
    valid_files: List[Path] = []

    for file_path in map(Path, file_paths):
        is_valid, error_message = context.validator.validate_single_file(file_path)
        if is_valid:
            valid_files.append(file_path)
        else:
            _report_failure(file_path, error_message or "")
            exit_code = FAILURE_EXIT_CODE

    output_manager: Optional[OutputManager] = None
    output_directory: Optional[Path] = None
    if len(valid_files) > 1:
        output_manager = OutputManager(context, valid_files[0].parent)
        output_directory = output_manager.create_output_directory(len(valid_files))

    for file_path in valid_files:
        if stop_requested.is_set():
            break

        if not _convert_file(
            context, file_path, target_format, output_directory, stop_requested
        ):
            exit_code = FAILURE_EXIT_CODE

    if output_manager:
        output_manager.cleanup_empty_directory()

    if stop_requested.is_set():
        _write_line(context.text.CLI.INTERRUPTED_MESSAGE, sys.stderr)
        return FAILURE_EXIT_CODE

    return exit_code


def _convert_file(
    context: AppContext,
    file_path: Path,
    target_format: str,
    output_directory: Optional[Path],
    stop_requested: threading.Event,
) -> bool:
    """Convert one file and print what happened.

    Returns:
        bool: True if the file was converted.
    """
    try:
        converter = ConverterFactory.create_converter(
            context,
            file_path,
            target_format,
            batch_mode=True,
            output_dir=output_directory,
            cancel_check=stop_requested.is_set,
            interactive=False,
        )
        if converter is None:
            _report_failure(
                file_path,
                context.text.CLI.UNSUPPORTED_CONVERSION_MESSAGE.format(
                    source=context.validator.get_file_format(file_path),
                    target=target_format.upper(),
                ),
            )
            return False

        succeeded = converter.convert()

    except Exception as error:
        context.logger.error("Headless conversion failed: {}", str(error))
        _report_failure(file_path, str(error))
        return False

    if succeeded:
        _write_line(f"{file_path} -> {converter.target_file}", sys.stdout)
    elif not stop_requested.is_set():
        _report_failure(
            file_path,
            converter.get_last_error() or context.text.CLI.CONVERSION_FAILED_MESSAGE,
        )

    return succeeded


def _report_failure(file_path: Path, message: str) -> None:
    """Print why a file was not converted."""
    _write_line(f"{file_path}: {message}", sys.stderr)


def _write_line(line: str, stream: TextIO) -> None:
    """Print a line, carrying on if nothing is reading the stream any more."""
    # A file name may hold bytes that the stream cannot encode.
    encoding = stream.encoding or "utf-8"
    printable_line = line.encode(encoding, "backslashreplace").decode(encoding)

    try:
        print(printable_line, file=stream, flush=True)
    except OSError:
        # The remaining files still have to be converted.
        with open(os.devnull, "w", encoding="utf-8") as discarded:
            os.dup2(discarded.fileno(), stream.fileno())
