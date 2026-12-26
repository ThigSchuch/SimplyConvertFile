"""Helpers shared by the converter tests: fake tools, fake progress window, deadlines.

Test modules import this module as ``converters.support``; the fixtures that wrap
it live in ``tests/converters/conftest.py``.
"""

import os
import shlex
import signal
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from unittest.mock import MagicMock

from simplyconvertfile.context import AppContext

LOG_ENV_VARIABLE = "FAKE_TOOL_LOG"
PID_ENV_VARIABLE = "FAKE_TOOL_PID"

AWKWARD_STEMS: Dict[str, str] = {
    "space": "My Document",
    "apostrophe": "O'Brien report",
    "parentheses": "Report (final)",
    "ampersand": "Tom & Jerry",
    "semicolon": "a;b",
    "pipe": "Artist | Title",
    "tight_pipe": "Rock|Pop",
    "percent": "100% done",
    "dollar": "price $5 list",
    "unicode": "Müller Übung 日本語",
    "brackets": "notes [draft]",
    "double_quote": 'say "hi"',
}

END_TO_END_STEMS: Dict[str, str] = {
    name: stem
    for name, stem in AWKWARD_STEMS.items()
    if name in {"space", "apostrophe", "parentheses", "unicode"}
}


@dataclass
class DeadlineOutcome:
    """Result of a call that was given a time limit.

    Attributes:
        finished: False when the call was still running at the deadline.
        value: Value returned by the call, when it finished.
        error: Exception raised by the call, when it finished.
    """

    finished: bool = False
    value: Any = None
    error: Optional[BaseException] = None


def run_with_deadline(
    function: Callable[[], Any], seconds: float = 5.0
) -> DeadlineOutcome:
    """Run a callable in a daemon thread and wait for it at most ``seconds``.

    Args:
        function: Callable taking no arguments.
        seconds: Longest time to wait for it.

    Returns:
        DeadlineOutcome: Outcome of the call; ``finished`` is False on timeout.
    """
    outcome = DeadlineOutcome()

    def target() -> None:
        try:
            outcome.value = function()
        except BaseException as error:
            outcome.error = error

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(seconds)
    outcome.finished = not worker.is_alive()
    return outcome


class FakeProgressWindow:
    """Stand-in for ``ProgressbarDialogWindow`` that simulates the GLib loop.

    ``run`` calls the registered timeout callback until it returns False, like
    ``GLib.timeout_add`` would, and returns the response the callback emitted.
    Callbacks queued through ``GLib.idle_add`` run before each timeout call.
    """

    def __init__(
        self,
        controller: "ProgressWindowController",
        message: str,
        timeout_callback: Callable[..., Any],
        timeout_ms: int,
    ) -> None:
        """Store the constructor arguments the manager passed.

        Args:
            controller: Object that scripts the behaviour of every window.
            message: Text shown above the progress bar.
            timeout_callback: Callback ``ProgressManager`` registered.
            timeout_ms: Milliseconds between callback invocations.
        """
        self.controller = controller
        self.message = message
        self.timeout_callback = timeout_callback
        self.timeout_ms = timeout_ms
        self.dialog = MagicMock(name="progress_dialog")
        self.dialog.emit.side_effect = self._store_response
        self.progressbar = MagicMock(name="progressbar")
        self.destroyed = False
        self.response: Optional[int] = None
        self.ticks = 0

    def _store_response(self, signal_name: str, response_id: int) -> None:
        """Remember the response the callback emitted.

        Args:
            signal_name: Name of the emitted signal.
            response_id: Response code carried by the signal.
        """
        self.response = response_id

    def handler(self, signal_name: str) -> Callable[..., Any]:
        """Return the callback connected to a dialog signal.

        Args:
            signal_name: Signal such as ``"response"`` or ``"delete-event"``.

        Returns:
            Callable[..., Any]: The connected handler.

        Raises:
            AssertionError: If nothing was connected to the signal.
        """
        for call in self.dialog.connect.call_args_list:
            if call.args[0] == signal_name:
                return call.args[1]
        raise AssertionError(f"No handler connected for {signal_name!r}")

    def run(self) -> Optional[int]:
        """Drive the timeout callback until it stops, then return the response.

        Returns:
            Optional[int]: Response code, ``None`` if the callback emitted none.

        Raises:
            AssertionError: If the callback never ends the loop.
        """
        controller = self.controller
        if controller.fixed_response is not None:
            return controller.fixed_response
        for tick in range(controller.max_ticks):
            self.ticks = tick + 1
            if controller.on_tick is not None:
                controller.on_tick(self, tick)
            if controller.run_idle_callbacks() and self.response is not None:
                return self.response
            if not self.timeout_callback(None, self):
                return self.response
            time.sleep(0.002)
        raise AssertionError("The progress callback never ended the loop")

    def destroy(self) -> None:
        """Record that the window was destroyed."""
        self.destroyed = True


class ProgressWindowController:
    """Creates and scripts the fake progress windows.

    Attributes:
        windows: Every window created so far.
        on_tick: Optional hook called as ``on_tick(window, tick)`` before each
            callback invocation, used to simulate user actions.
        fixed_response: When set, ``run`` returns it immediately, which is what
            a real dialog does once the user clicks a button.
        max_ticks: Safety limit for the simulated loop.
        idle_callbacks: Callbacks queued through the fake ``GLib.idle_add``.
        glib: Stand-in for the ``GLib`` module with only ``idle_add``.
    """

    def __init__(self) -> None:
        """Start with no windows and the default behaviour."""
        self.windows: List[FakeProgressWindow] = []
        self.on_tick: Optional[Callable[[FakeProgressWindow, int], None]] = None
        self.fixed_response: Optional[int] = None
        self.max_ticks = 3000
        self.idle_callbacks: Deque[Tuple[Callable[..., bool], Tuple[Any, ...]]] = (
            deque()
        )
        self.glib = SimpleNamespace(idle_add=self.idle_add)

    def idle_add(self, callback: Callable[..., bool], *arguments: Any) -> int:
        """Queue a callback for the next iteration of the simulated loop.

        Args:
            callback: Function to call from the loop, as ``GLib.idle_add`` does.
            *arguments: Arguments for the callback.

        Returns:
            int: A fake source id.
        """
        self.idle_callbacks.append((callback, arguments))
        return len(self.idle_callbacks)

    def run_idle_callbacks(self) -> bool:
        """Call every queued idle callback, oldest first.

        Returns:
            bool: True if at least one callback ran.
        """
        ran_any = False
        while self.idle_callbacks:
            callback, arguments = self.idle_callbacks.popleft()
            callback(*arguments)
            ran_any = True
        return ran_any

    @property
    def window(self) -> FakeProgressWindow:
        """Return the most recently created window."""
        return self.windows[-1]

    def create(
        self,
        context: AppContext,
        message: str,
        timeout_callback: Callable[..., Any],
        timeout_ms: int,
    ) -> FakeProgressWindow:
        """Build a window; used in place of the ``ProgressbarDialogWindow`` class.

        Args:
            context: Application services the real window would receive.
            message: Text shown above the progress bar.
            timeout_callback: Callback ``ProgressManager`` registered.
            timeout_ms: Milliseconds between callback invocations.

        Returns:
            FakeProgressWindow: The new window.
        """
        window = FakeProgressWindow(self, message, timeout_callback, timeout_ms)
        self.windows.append(window)
        return window


_COPY_BODY = """
source=""
for argument in "$@"; do
  if [ -z "$source" ] && [ -f "$argument" ]; then source="$argument"; fi
  target="$argument"
done
if [ -z "$source" ]; then echo "no input file among the arguments" >&2; exit 2; fi
cp "$source" "$target"
"""

_LAST_ARGUMENT = 'target=""; for argument in "$@"; do target="$argument"; done'

_NUMBERED_BODY = """
{last_argument}
directory=$(dirname "$target"); name=$(basename "$target")
stem="${{name%.*}}"; extension="${{name##*.}}"
index=0
while [ "$index" -lt {count} ]; do
  echo "frame $index" > "$directory/$stem-$index.$extension"
  index=$((index + 1))
done
"""

_LIBREOFFICE_BODY = """
format=""; outdir=""; input=""
while [ $# -gt 0 ]; do
  case "$1" in
    --headless) shift ;;
    --convert-to) format="$2"; shift 2 ;;
    --outdir) outdir="$2"; shift 2 ;;
    *) input="$1"; shift ;;
  esac
done
extension="${format%%:*}"
name="$(basename "$input")"
stem="${name%.*}"
"""

_SEVEN_ZIP_BODY = """
mode="$1"
case "$mode" in
  x)
    for argument in "$@"; do
      case "$argument" in -o*) outdir="${argument#-o}" ;; esac
    done
    cp "$2" "$outdir/extracted.txt"
    ;;
  a)
    previous=""; last=""
    for argument in "$@"; do previous="$last"; last="$argument"; done
    ls -A . > "$previous"
    ;;
esac
"""

_TAR_BODY = 'ls -A . > "$2"'


class FakeToolbox:
    """Installs ``/bin/sh`` stand-ins for the external conversion tools.

    Every tool appends its name and arguments, tab separated, to a log file so
    tests can see how it was invoked.
    """

    def __init__(
        self,
        install: Callable[[str, str], Path],
        log_path: Path,
        pid_path: Path,
    ) -> None:
        """Remember where tools are installed and where they log.

        Args:
            install: ``fake_bin`` fixture function writing an executable.
            log_path: File that receives one line per tool invocation.
            pid_path: File where slow tools write their process id.
        """
        self._install = install
        self.log_path = log_path
        self.pid_path = pid_path

    @staticmethod
    def _record(tool_name: str) -> str:
        """Return the shell lines that log an invocation.

        Args:
            tool_name: Name written at the start of the log line.

        Returns:
            str: Shell snippet to place at the top of a script.
        """
        return (
            f'{{ printf "%s" {shlex.quote(tool_name)}; '
            'for argument in "$@"; do printf "\\t%s" "$argument"; done; '
            f'printf "\\n"; }} >> "${LOG_ENV_VARIABLE}"'
        )

    def _write(self, name: str, body: str) -> Path:
        """Install a tool that records its call and then runs ``body``.

        Args:
            name: Executable name.
            body: Shell code run after the call is recorded.

        Returns:
            Path: The installed executable.
        """
        return self._install(name, f"{self._record(name)}\n{body}")

    @property
    def calls(self) -> List[List[str]]:
        """Return the recorded invocations as ``[tool, *arguments]`` lists."""
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        return [line.split("\t") for line in lines]

    def calls_to(self, name: str) -> List[List[str]]:
        """Return the arguments of every call to one tool.

        Args:
            name: Tool name.

        Returns:
            List[List[str]]: One argument list per call, tool name excluded.
        """
        return [call[1:] for call in self.calls if call[0] == name]

    def copy_tool(self, name: str) -> Path:
        """Install a tool that copies its first existing file to its last argument.

        Args:
            name: Executable name, for example ``convert`` or ``ffmpeg``.

        Returns:
            Path: The installed executable.
        """
        return self._write(name, _COPY_BODY)

    def numbered_tool(self, name: str, count: int) -> Path:
        """Install a tool that writes ``stem-0.ext``, ``stem-1.ext`` and so on.

        This is what ImageMagick does for a source with several frames or pages: the
        file named by the last argument is never written.

        Args:
            name: Executable name.
            count: How many numbered files to write.

        Returns:
            Path: The installed executable.
        """
        body = _NUMBERED_BODY.format(last_argument=_LAST_ARGUMENT, count=count)
        return self._write(name, body)

    def failing_tool(
        self,
        name: str,
        message: str,
        exit_code: int = 1,
        leave_partial_output: bool = False,
    ) -> Path:
        """Install a tool that prints an error and exits with a failure code.

        Args:
            name: Executable name.
            message: Text written to standard error.
            exit_code: Exit status.
            leave_partial_output: Write a partial file to the last argument first.

        Returns:
            Path: The installed executable.
        """
        partial = 'echo partial > "$target"' if leave_partial_output else ":"
        body = (
            f"{_LAST_ARGUMENT}\n{partial}\n"
            f"printf '%s\\n' {shlex.quote(message)} >&2\nexit {exit_code}"
        )
        return self._write(name, body)

    def slow_tool(self, name: str, leave_partial_output: bool = True) -> Path:
        """Install a tool that records its pid and then sleeps for a long time.

        The script replaces itself with ``sleep`` so killing it ends the sleep.

        Args:
            name: Executable name.
            leave_partial_output: Write a partial file to the last argument first.

        Returns:
            Path: The installed executable.
        """
        partial = 'echo partial > "$target"' if leave_partial_output else ":"
        body = (
            f"{_LAST_ARGUMENT}\n{partial}\n"
            f'echo $$ > "${PID_ENV_VARIABLE}"\nexec sleep 30'
        )
        return self._write(name, body)

    def libreoffice(self, create_output: bool = True) -> Path:
        """Install a ``libreoffice`` that writes ``OUTDIR/<stem>.<format>``.

        Args:
            create_output: When False the tool exits 0 without writing anything,
                like LibreOffice does for some failures.

        Returns:
            Path: The installed executable.
        """
        action = 'cp "$input" "$outdir/$stem.$extension"' if create_output else ":"
        return self._write("libreoffice", f"{_LIBREOFFICE_BODY}{action}")

    def slow_libreoffice(self) -> Path:
        """Install a ``libreoffice`` that sleeps instead of converting.

        Returns:
            Path: The installed executable.
        """
        body = f'echo $$ > "${PID_ENV_VARIABLE}"\nexec sleep 30'
        return self._write("libreoffice", body)

    def mover(self) -> Path:
        """Install an ``mv`` that records the call and copies instead of moving.

        Returns:
            Path: The installed executable.
        """
        return self._write("mv", 'cp "$1" "$2"')

    def archive_tools(self) -> None:
        """Install ``7z`` and ``tar`` stand-ins that report what they saw."""
        self._write("7z", _SEVEN_ZIP_BODY)
        self._write("tar", _TAR_BODY)

    def marker_tool(self, name: str, marker: Path) -> Path:
        """Install a tool that creates a marker file when it runs.

        Args:
            name: Executable name.
            marker: File created on every invocation.

        Returns:
            Path: The installed executable.
        """
        return self._write(name, f"touch {shlex.quote(str(marker))}")

    def read_pid(self, timeout: float = 3.0) -> Optional[int]:
        """Wait for a slow tool to write its process id.

        Args:
            timeout: Longest time to wait.

        Returns:
            Optional[int]: The pid, or ``None`` if the tool never wrote it.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.pid_path.exists():
                content = self.pid_path.read_text().strip()
                if content:
                    return int(content)
            time.sleep(0.01)
        return None

    def kill_slow_tool(self) -> None:
        """Terminate a slow tool left running, ignoring a missing process."""
        if not self.pid_path.exists():
            return
        content = self.pid_path.read_text().strip()
        if not content:
            return
        try:
            os.kill(int(content), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass
