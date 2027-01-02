"""Tests for the conversion from the command line."""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, List, Union
from unittest.mock import MagicMock

import pytest

import simplyconvertfile
from simplyconvertfile import bootstrap
from simplyconvertfile.cli import SUCCESS_EXIT_CODE, convert_headless
from simplyconvertfile.context import AppContext
from simplyconvertfile.core import ConverterFactory
from simplyconvertfile.main import main

SOURCE_DIRECTORY = Path(simplyconvertfile.__file__).resolve().parent.parent
TESTS_DIRECTORY = Path(__file__).resolve().parent
SUBPROCESS_TIMEOUT_SECONDS = 30
TOOL_RUN_SECONDS = 30
SIGNAL_DELIVERY_SECONDS = 1
POLL_INTERVAL_SECONDS = 0.05
# Runs the real command line with the fake GTK and without the remote check.
# SIGHUP is reset because the test runner may have been started with it ignored.
CLI_BOOTSTRAP = (
    "import signal; signal.signal(signal.SIGHUP, signal.SIG_DFL);"
    "from testsupport import fake_gi; fake_gi.install();"
    "from simplyconvertfile.config.settings import SettingsManager;"
    "SettingsManager.start_remote_check = lambda self: None;"
    "from simplyconvertfile.main import main; main()"
)


@pytest.fixture(autouse=True)
def _rule(context: AppContext) -> None:
    """Convert PNG to the made up format ABC by copying the file."""
    context.settings.user_config_file.write_text(
        '{"directory_creation_threshold": 2, "special_rules": '
        '[{"from": "PNG", "to": "ABC", "command": "cp {input} {output}"}]}'
    )
    context.settings.load_settings(force_reload=True)
    context.formats.reload()


def _sources(folder: Path, names: List[str]) -> List[str]:
    """Create source files and return their paths."""
    paths = [folder / name for name in names]
    for path in paths:
        path.write_bytes(b"A")

    return [str(path) for path in paths]


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_files_are_converted_next_to_the_source(
    context: AppContext, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each result is printed and notifications are off."""
    files = _sources(tmp_path, ["A.png", "B.png"])

    assert convert_headless(context, files, "abc") == 0

    assert (tmp_path / "A.abc").is_file()
    assert (tmp_path / "B.abc").is_file()
    assert "A.abc" in capsys.readouterr().out
    assert context.notification.settings == {"enabled": False}


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_large_batches_go_into_the_output_folder(
    context: AppContext, tmp_path: Path
) -> None:
    """The folder threshold applies as it does in the window."""
    files = _sources(tmp_path, ["A.png", "B.png", "C.png"])

    assert convert_headless(context, files, "ABC") == 0

    assert (tmp_path / "converted_files" / "C.abc").is_file()


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_one_bad_file_does_not_stop_the_others(
    context: AppContext, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Missing and unsupported files are reported on stderr."""
    files = _sources(tmp_path, ["A.mp3", "B.png"]) + [str(tmp_path / "C.png")]

    assert convert_headless(context, files, "ABC") == 1

    assert (tmp_path / "B.abc").is_file()
    errors = capsys.readouterr().err
    assert "A.mp3: Cannot convert MP3 to ABC" in errors
    assert "C.png" in errors


def test_dangerous_commands_are_refused(
    context: AppContext, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nobody can confirm them, whatever the setting says."""
    context.settings.user_config_file.write_text(
        '{"allow_dangerous_commands": true, "special_rules": '
        '[{"from": "PNG", "to": "ABC", "command": "rm {input}"}]}'
    )
    context.settings.load_settings(force_reload=True)
    context.formats.reload()
    files = _sources(tmp_path, ["A.png"])

    assert convert_headless(context, files, "ABC") == 1

    assert Path(files[0]).is_file()
    assert "A.png:" in capsys.readouterr().err


def test_signal_handlers_are_restored(context: AppContext) -> None:
    """Ctrl+C works as before afterwards."""
    previous_handler = signal.getsignal(signal.SIGINT)

    convert_headless(context, [], "ABC")

    assert signal.getsignal(signal.SIGINT) is previous_handler


def _use_rule(context: AppContext, command: Union[str, List[str]]) -> None:
    """Make the PNG to ABC conversion run the given command."""
    rule = {"from": "PNG", "to": "ABC", "command": command}
    context.settings.user_config_file.write_text(json.dumps({"special_rules": [rule]}))
    context.settings.load_settings(force_reload=True)
    context.formats.reload()


def _start_command_line(
    home: Path, folder: Path, command: str, file_names: List[str]
) -> "subprocess.Popen[str]":
    """Start the real command line in its own home with one PNG to ABC rule."""
    settings_directory = home / ".config" / "simplyconvertfile"
    settings_directory.mkdir(parents=True)
    rule = {"from": "PNG", "to": "ABC", "command": command}
    (settings_directory / "user_settings.json").write_text(
        json.dumps({"special_rules": [rule]})
    )

    environment = {
        "HOME": str(home),
        "PATH": os.environ["PATH"],
        "PYTHONPATH": os.pathsep.join([str(SOURCE_DIRECTORY), str(TESTS_DIRECTORY)]),
        "LANGUAGE": "en",
        "LC_ALL": "C.UTF-8",
    }

    return subprocess.Popen(
        [sys.executable, "-c", CLI_BOOTSTRAP, "--to", "abc", *file_names],
        cwd=folder,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _is_running(process_id: int) -> bool:
    """Tell whether a process still exists."""
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False

    return True


@pytest.mark.skipif(not shutil.which("touch"), reason="needs touch")
def test_relative_paths_produce_the_output_file(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative path still writes next to the source when the command uses cd."""
    _use_rule(context, ["cd '{temp_dir}'", "touch '{output}'"])
    _sources(tmp_path, ["A.png"])
    monkeypatch.chdir(tmp_path)

    assert convert_headless(context, ["A.png"], "ABC") == SUCCESS_EXIT_CODE

    assert (tmp_path / "A.abc").is_file()


@pytest.mark.real_tools
@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7z")
def test_a_shipped_archive_rule_accepts_a_relative_path(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ZIP to 7Z with a relative path leaves a 7z file, not only a success message."""
    with zipfile.ZipFile(tmp_path / "A.zip", "w") as archive:
        archive.writestr("B.txt", "B")
    monkeypatch.chdir(tmp_path)

    assert convert_headless(context, ["A.zip"], "7z") == SUCCESS_EXIT_CODE

    assert (tmp_path / "A.7z").is_file()


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_names_that_start_with_a_dash_are_converted(
    context: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file name is never read as an option of the tool."""
    _sources(tmp_path, ["-A.png"])
    monkeypatch.chdir(tmp_path)

    assert convert_headless(context, ["-A.png"], "ABC") == SUCCESS_EXIT_CODE

    assert (tmp_path / "-A.abc").is_file()


def test_a_stopped_conversion_leaves_no_numbered_pages(
    context: AppContext, tmp_path: Path, fake_bin: Callable[[str, str], Path]
) -> None:
    """Pages written before a stop are removed, older files are kept."""
    fake_bin(
        "pager",
        f'touch -d 2000-01-01 "{tmp_path}/A-8.abc"; '
        'touch "${1%.abc}-0.abc" "${1%.abc}-1.abc"; '
        f'touch "{tmp_path}/started"; exec sleep {TOOL_RUN_SECONDS}',
    )
    _use_rule(context, "pager {output}")
    _sources(tmp_path, ["A.png"])
    earlier_file = tmp_path / "A-7.abc"
    earlier_file.touch()
    converter = ConverterFactory.create_converter(
        context,
        tmp_path / "A.png",
        "ABC",
        batch_mode=True,
        cancel_check=(tmp_path / "started").exists,
        interactive=False,
    )

    assert not converter.convert()

    assert sorted(tmp_path.glob("A*.abc")) == [earlier_file, tmp_path / "A-8.abc"]


def test_a_stopped_conversion_keeps_the_outputs_finished_before_it(
    context: AppContext, tmp_path: Path, fake_bin: Callable[[str, str], Path]
) -> None:
    """A result of the same run is not mistaken for a page of the stopped one."""
    fake_bin(
        "pager",
        'case "$1" in */A-1.png) cp "$1" "$2" ;; '
        '*) touch "${2%.abc}-0.abc" "${2%.abc}-2.abc"; '
        f'touch "{tmp_path}/started"; exec sleep {TOOL_RUN_SECONDS} ;; esac',
    )
    _use_rule(context, "pager {input} {output}")
    _sources(tmp_path, ["A-1.png", "A.png"])
    cancel_check = (tmp_path / "started").exists
    results = [
        ConverterFactory.create_converter(
            context,
            tmp_path / name,
            "ABC",
            batch_mode=True,
            cancel_check=cancel_check,
            interactive=False,
        ).convert()
        for name in ("A-1.png", "A.png")
    ]

    assert results == [True, False]
    assert list(tmp_path.glob("A*.abc")) == [tmp_path / "A-1.abc"]


def test_pages_do_not_overwrite_a_file_that_was_already_there(
    context: AppContext, tmp_path: Path, fake_bin: Callable[[str, str], Path]
) -> None:
    """Multi-page output leaves an existing name-N file alone."""
    fake_bin("pager", 'echo B > "${1%.abc}-0.abc"; echo B > "${1%.abc}-1.abc"')
    _use_rule(context, "pager {output}")
    _sources(tmp_path, ["A.png"])
    earlier_file = tmp_path / "A-1.abc"
    earlier_file.write_text("A")

    ConverterFactory.create_converter(
        context, tmp_path / "A.png", "ABC", batch_mode=True, interactive=False
    ).convert()

    assert earlier_file.exists() and earlier_file.read_text() == "A"
    pages = sorted((tmp_path / "A").iterdir())
    assert [page.name for page in pages] == ["A-0.abc", "A-1.abc"]
    assert not list(tmp_path.glob(".simplyconvertfile-*"))


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_a_single_output_keeps_its_name_next_to_numbered_files(
    context: AppContext, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Protecting the numbered files does not change where the output goes."""
    files = _sources(tmp_path, ["A.png"])
    (tmp_path / "A-1.abc").write_text("B")

    assert convert_headless(context, files, "ABC") == SUCCESS_EXIT_CODE

    assert (tmp_path / "A.abc").read_text() == "A"
    assert (tmp_path / "A-1.abc").read_text() == "B"
    assert str(tmp_path / "A.abc") in capsys.readouterr().out
    assert not list(tmp_path.glob(".simplyconvertfile-*"))


@pytest.mark.skipif(not shutil.which("cp"), reason="needs cp")
def test_a_name_that_is_not_utf8_does_not_stop_the_others(
    context: AppContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The result is printed with the unreadable byte escaped."""
    files = _sources(tmp_path, [os.fsdecode(b"A\xe9.png"), "B.png"])
    output = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", output)

    assert convert_headless(context, files, "ABC") == SUCCESS_EXIT_CODE

    assert (tmp_path / "B.abc").is_file()
    assert b"A\\udce9.abc" in output.buffer.getvalue()


@pytest.mark.integration
def test_closing_the_terminal_stops_the_running_tool(
    isolated_home: Path, tmp_path: Path, fake_bin: Callable[[str, str], Path]
) -> None:
    """A hangup does not leave the conversion tool running in the background."""
    fake_bin("slowtool", 'echo $$ > "$1"; exec sleep ' + str(TOOL_RUN_SECONDS))
    _sources(tmp_path, ["A.png"])
    command_line = _start_command_line(
        isolated_home, tmp_path, "slowtool {output}", ["A.png"]
    )
    started_file = tmp_path / "A.abc"
    deadline = time.monotonic() + SUBPROCESS_TIMEOUT_SECONDS
    while not (started_file.exists() and started_file.read_text().strip()):
        assert command_line.poll() is None, command_line.stderr.read()
        assert time.monotonic() < deadline, "the tool never started"
        time.sleep(POLL_INTERVAL_SECONDS)

    tool_id = int(started_file.read_text())
    try:
        command_line.send_signal(signal.SIGHUP)
        command_line.wait(timeout=SUBPROCESS_TIMEOUT_SECONDS)

        assert not _is_running(tool_id)

    finally:
        if _is_running(tool_id):
            os.kill(tool_id, signal.SIGKILL)
        command_line.communicate(timeout=SUBPROCESS_TIMEOUT_SECONDS)


@pytest.mark.integration
def test_an_ignored_hangup_does_not_stop_the_run(
    context: AppContext, tmp_path: Path, fake_bin: Callable[[str, str], Path]
) -> None:
    """A run started with nohup carries on after the terminal closes."""
    fake_bin(
        "hangup",
        f'kill -HUP $PPID; sleep {SIGNAL_DELIVERY_SECONDS}; cp "$1" "$2"',
    )
    _use_rule(context, "hangup {input} {output}")
    files = _sources(tmp_path, ["A.png"])
    previous_handler = signal.signal(signal.SIGHUP, signal.SIG_IGN)

    try:
        exit_code = convert_headless(context, files, "ABC")
    finally:
        signal.signal(signal.SIGHUP, previous_handler)

    assert exit_code == SUCCESS_EXIT_CODE


@pytest.mark.integration
def test_a_closed_output_pipe_does_not_stop_the_batch(
    isolated_home: Path, tmp_path: Path
) -> None:
    """Piping into a command that exits early converts every file anyway."""
    file_names = ["A.png", "B.png", "C.png"]
    _sources(tmp_path, file_names)
    command_line = _start_command_line(
        isolated_home, tmp_path, "cp {input} {output}", file_names
    )

    command_line.stdout.close()
    errors = command_line.stderr.read()
    command_line.wait(timeout=SUBPROCESS_TIMEOUT_SECONDS)

    assert "Traceback" not in errors
    assert len(list(tmp_path.glob("*.abc"))) == len(file_names)


def test_corrupted_settings_send_no_notification(
    context: AppContext,
    isolated_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Headless runs stay silent on the desktop even with a broken settings file."""
    settings_directory = isolated_home / ".config" / "simplyconvertfile"
    settings_directory.mkdir(parents=True)
    (settings_directory / "user_settings.json").write_text("{")
    # A fresh checkout has no compiled translations, and msgfmt also uses Popen.
    monkeypatch.setattr(bootstrap, "setup_translations", lambda: None)
    popen = MagicMock(name="Popen")
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(
        sys, "argv", ["simplyconvertfile", "--to", "abc", str(tmp_path / "A.png")]
    )

    with pytest.raises(SystemExit):
        main()

    started = [call.args[0][0] for call in popen.call_args_list]
    assert "notify-send" not in started
    warning = context.text.Notifications.USER_SETTINGS_CORRUPTED_TITLE
    assert warning in capsys.readouterr().err
