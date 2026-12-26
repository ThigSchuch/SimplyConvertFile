"""Tests for the settings manager and the converter template lookup."""

import copy
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.config import settings as settings_module
from simplyconvertfile.config.settings import (
    DEFAULT_CHECK_INTERVAL_DAYS,
    REMOTE_FETCH_TIMEOUT,
    REMOTE_SETTINGS_URL,
    SettingsManager,
)
from simplyconvertfile.context import AppContext

HARDCODED_FALLBACK_SETTINGS: Dict[str, Any] = {
    "version": "1.0.0",
    "audio_rules": {},
    "video_rules": {},
    "image_rules": {},
    "special_rules": [],
}

SECONDS_PER_DAY = 24 * 60 * 60

CorruptContent = Union[str, bytes]


class FakeResponse:
    """Minimal ``urlopen`` response: a context manager with a ``read`` method."""

    def __init__(self, body: bytes) -> None:
        """Store the bytes the response will return.

        Args:
            body: Raw response body.
        """
        self._body = body

    def __enter__(self) -> "FakeResponse":
        """Return the response itself, like a real HTTP response.

        Returns:
            FakeResponse: This object.
        """
        return self

    def __exit__(self, *exception_info: Any) -> None:
        """Leave the ``with`` block without swallowing exceptions.

        Args:
            *exception_info: Exception type, value and traceback, if any.
        """

    def read(self) -> bytes:
        """Return the stored body.

        Returns:
            bytes: The raw response body.
        """
        return self._body


class RemoteSettings:
    """Programmable stand-in for ``urllib.request.urlopen``.

    Attributes:
        calls: ``(request, timeout)`` pairs for every call that was made.
    """

    def __init__(self) -> None:
        """Start with an empty JSON object as the served document."""
        self.calls: List[Tuple[urllib.request.Request, Optional[float]]] = []
        self._body = b"{}"
        self._error: Optional[BaseException] = None

    def serve(self, document: Any) -> None:
        """Serve a JSON document on every following call.

        Args:
            document: Any JSON-serialisable value.
        """
        self.serve_bytes(json.dumps(document).encode("utf-8"))

    def serve_bytes(self, body: bytes) -> None:
        """Serve raw bytes on every following call.

        Args:
            body: Raw response body.
        """
        self._body = body
        self._error = None

    def fail_with(self, error: BaseException) -> None:
        """Raise an exception on every following call.

        Args:
            error: Exception instance to raise.
        """
        self._error = error

    def __call__(
        self, request: urllib.request.Request, timeout: Optional[float] = None
    ) -> FakeResponse:
        """Record the call and answer it like ``urlopen`` would.

        Args:
            request: Request object the code under test built.
            timeout: Timeout in seconds given to ``urlopen``.

        Returns:
            FakeResponse: Response holding the configured body.

        Raises:
            BaseException: The error configured with ``fail_with``, if any.
        """
        self.calls.append((request, timeout))
        if self._error is not None:
            raise self._error
        return FakeResponse(self._body)


@pytest.fixture
def remote_settings(monkeypatch: pytest.MonkeyPatch) -> RemoteSettings:
    """Replace ``urllib.request.urlopen`` with a programmable fake.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.

    Returns:
        RemoteSettings: Object used to choose what the "server" answers.
    """
    fake = RemoteSettings()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return fake


def expected_notification_call(context: AppContext) -> Tuple[List[str], Dict[str, int]]:
    """Return the ``Popen`` arguments used to report a corrupt user file.

    Returns:
        Tuple[List[str], Dict[str, int]]: Positional argv list and keyword arguments.
    """
    argv = [
        "notify-send",
        "--urgency=critical",
        f"--app-name={context.text.UI.APPLICATION_TITLE}",
        context.text.Notifications.USER_SETTINGS_CORRUPTED_TITLE,
        context.text.Notifications.USER_SETTINGS_CORRUPTED_MESSAGE,
    ]
    return argv, {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


class TestInit:
    """Construction of a ``SettingsManager``."""

    def test_paths_follow_the_home_directory(
        self,
        isolated_home: Path,
        manager: SettingsManager,
        shipped_directory: Path,
    ) -> None:
        """Config files live below ``$HOME/.config/simplyconvertfile``."""
        config_dir = isolated_home / ".config" / "simplyconvertfile"

        assert manager._user_config_dir == config_dir
        assert manager._system_config_file == config_dir / "settings.json"
        assert manager._user_config_file == config_dir / "user_settings.json"
        assert manager._default_config_file == shipped_directory / "settings.json"
        assert (
            manager._default_user_config_file
            == shipped_directory / "user_settings.json"
        )

    def test_settings_are_loaded_when_the_manager_is_created(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """No separate ``load_settings`` call is needed before using ``get``."""
        assert manager._merged_settings is not None
        assert manager.get("version") == shipped_settings["version"]

    def test_creating_a_manager_starts_no_network_check(
        self,
        manager_factory: Callable[[], SettingsManager],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Building the manager has no network side effect; the caller starts it."""
        thread_class = MagicMock(name="Thread")
        monkeypatch.setattr(
            settings_module, "threading", SimpleNamespace(Thread=thread_class)
        )

        manager_factory()

        thread_class.assert_not_called()

    def test_remote_check_runs_in_a_daemon_thread(
        self,
        manager: SettingsManager,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The network check never blocks start-up: it is a started daemon thread."""
        thread_class = MagicMock(name="Thread")
        monkeypatch.setattr(
            settings_module, "threading", SimpleNamespace(Thread=thread_class)
        )

        thread = manager.start_remote_check()

        thread_class.assert_called_once_with(
            target=manager._check_remote_settings, daemon=True
        )
        thread_class.return_value.start.assert_called_once_with()
        assert thread is thread_class.return_value


class TestEnsureUserConfigExists:
    """Creation, versioning and repair of the files in the user directory."""

    def test_fresh_install_copies_both_shipped_files(
        self,
        manager: SettingsManager,
        system_file: Path,
        user_file: Path,
        shipped_directory: Path,
    ) -> None:
        """A first start copies ``settings.json`` and ``user_settings.json``."""
        assert (
            system_file.read_bytes()
            == (shipped_directory / "settings.json").read_bytes()
        )
        assert (
            user_file.read_bytes()
            == (shipped_directory / "user_settings.json").read_bytes()
        )

    def test_missing_config_directory_is_created_with_its_parents(
        self,
        isolated_home: Path,
        config_dir: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """``~/.config`` does not have to exist beforehand."""
        assert not (isolated_home / ".config").exists()

        manager_factory()

        assert config_dir.is_dir()

    def test_existing_directory_and_unrelated_files_are_kept(
        self,
        write_raw_config: Callable[[str, CorruptContent], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Pre-existing directories are reused, not recreated."""
        stray_file = write_raw_config("notes.txt", "keep me")

        manager_factory()

        assert stray_file.read_text() == "keep me"

    def test_system_file_with_the_same_version_is_kept(
        self,
        shipped_settings: Dict[str, Any],
        write_json_config: Callable[[str, Any], Path],
        system_file: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """An up-to-date installed file is not overwritten."""
        installed = {"version": shipped_settings["version"], "marker": "installed"}
        write_json_config("settings.json", installed)

        manager_factory()

        assert json.loads(system_file.read_text()) == installed

    @pytest.mark.parametrize(
        "installed",
        [
            {"version": "1.0"},
            {"version": "0.0.1"},
            {"version": ""},
            {"marker": "no version key"},
        ],
        ids=["older", "much-older", "empty-version", "missing-version"],
    )
    def test_system_file_with_an_older_or_missing_version_is_replaced(
        self,
        installed: Dict[str, Any],
        write_json_config: Callable[[str, Any], Path],
        system_file: Path,
        shipped_directory: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Outdated installed settings are replaced by the shipped file."""
        write_json_config("settings.json", installed)

        manager_factory()

        assert (
            system_file.read_bytes()
            == (shipped_directory / "settings.json").read_bytes()
        )

    @pytest.mark.parametrize("installed_version", ["10.0", "99.0"])
    def test_system_file_with_a_newer_version_is_kept(
        self,
        installed_version: str,
        write_json_config: Callable[[str, Any], Path],
        system_file: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Settings newer than the shipped ones are not downgraded."""
        installed = {"version": installed_version, "marker": "installed"}
        write_json_config("settings.json", installed)

        manager_factory()

        assert json.loads(system_file.read_text()) == installed

    def test_system_file_one_release_ahead_of_the_shipped_one_is_kept(
        self,
        shipped_settings: Dict[str, Any],
        write_json_config: Callable[[str, Any], Path],
        system_file: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """The smallest step above the shipped version is still not downgraded."""
        version_parts = shipped_settings["version"].split(".")
        version_parts[-1] = str(int(version_parts[-1]) + 1)
        installed = {"version": ".".join(version_parts), "marker": "installed"}
        write_json_config("settings.json", installed)

        manager_factory()

        assert json.loads(system_file.read_text()) == installed

    @pytest.mark.parametrize(
        "content",
        [
            "{not json",
            "",
            "[]",
            "null",
            '"just a string"',
            b'{"version": "\xff"}',
        ],
        ids=[
            "invalid-json",
            "empty-file",
            "json-list",
            "json-null",
            "json-string",
            "invalid-utf8",
        ],
    )
    def test_unusable_system_file_is_replaced_by_the_shipped_one(
        self,
        content: CorruptContent,
        write_raw_config: Callable[[str, CorruptContent], Path],
        system_file: Path,
        shipped_directory: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Any failure while reading the installed file triggers a fresh copy."""
        write_raw_config("settings.json", content)

        manager_factory()

        assert (
            system_file.read_bytes()
            == (shipped_directory / "settings.json").read_bytes()
        )

    def test_existing_user_file_is_never_overwritten(
        self,
        write_raw_config: Callable[[str, CorruptContent], Path],
        user_file: Path,
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Customisations survive a restart."""
        custom_content = '{"directory_creation_threshold": 42}'
        write_raw_config("user_settings.json", custom_content)

        manager_factory()

        assert user_file.read_text() == custom_content

    def test_corrupt_user_file_is_left_for_the_user_to_repair(
        self,
        write_raw_config: Callable[[str, CorruptContent], Path],
        user_file: Path,
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
    ) -> None:
        """Only the system file is auto-repaired; the user file is never touched."""
        write_raw_config("user_settings.json", "{broken")

        manager_factory()

        assert user_file.read_text() == "{broken"

    def test_deleted_user_file_is_recreated_from_the_packaged_one(
        self,
        manager: SettingsManager,
        user_file: Path,
        shipped_directory: Path,
    ) -> None:
        """A missing user file is the only reason a new one is created."""
        user_file.unlink()

        manager._ensure_user_config_exists()

        assert (
            user_file.read_bytes()
            == (shipped_directory / "user_settings.json").read_bytes()
        )

    def test_deleted_system_file_is_recreated_from_the_shipped_one(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_directory: Path,
    ) -> None:
        """A missing system file is copied from the shipped settings."""
        system_file.unlink()

        manager._ensure_user_config_exists()

        assert (
            system_file.read_bytes()
            == (shipped_directory / "settings.json").read_bytes()
        )

    def test_nothing_is_copied_when_the_shipped_settings_are_missing(
        self,
        manager: SettingsManager,
        system_file: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Without a shipped file there is nothing to install."""
        system_file.unlink()
        monkeypatch.setattr(manager, "_default_config_file", tmp_path / "absent.json")

        manager._ensure_user_config_exists()

        assert not system_file.exists()


class TestLoadJsonFile:
    """``SettingsManager._load_json_file``."""

    @pytest.mark.parametrize(
        "document",
        [
            {"key": "value"},
            {},
            ["list", 1],
            5,
            "text",
            None,
            {"unicode": "café ✓ 日本"},
        ],
        ids=["object", "empty-object", "list", "number", "string", "null", "unicode"],
    )
    def test_returns_the_parsed_document(
        self, document: Any, manager: SettingsManager, tmp_path: Path
    ) -> None:
        """Any valid JSON document is returned as parsed, UTF-8 included."""
        path = tmp_path / "data.json"
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

        assert manager._load_json_file(path) == document

    def test_missing_file_raises_with_the_documented_message(
        self, manager: SettingsManager, tmp_path: Path
    ) -> None:
        """``FileNotFoundError`` names the file and chains the original error."""
        missing = tmp_path / "absent.json"

        with pytest.raises(FileNotFoundError) as caught:
            manager._load_json_file(missing)

        assert str(caught.value) == f"Configuration file not found: {missing}"
        assert isinstance(caught.value.__cause__, FileNotFoundError)

    @pytest.mark.parametrize(
        "content",
        ["{", "", "{'quoted': 1}", "[1, 2", "not json", '{"trailing": 1,}'],
        ids=["open-brace", "empty", "single-quotes", "open-list", "text", "comma"],
    )
    def test_invalid_json_raises_with_the_documented_message(
        self, content: str, manager: SettingsManager, tmp_path: Path
    ) -> None:
        """``JSONDecodeError`` names the file and keeps document and position."""
        path = tmp_path / "broken.json"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(json.JSONDecodeError) as original:
            json.loads(content)

        with pytest.raises(json.JSONDecodeError) as caught:
            manager._load_json_file(path)

        assert caught.value.msg == f"Invalid JSON in configuration file: {path}"
        assert caught.value.doc == content
        assert caught.value.pos == original.value.pos
        assert isinstance(caught.value.__cause__, json.JSONDecodeError)


MERGE_CASES = [
    pytest.param(
        {"version": "1"},
        {"theme": "dark"},
        {"version": "1", "theme": "dark"},
        id="new-key",
    ),
    pytest.param(
        {"threshold": 5}, {"threshold": 10}, {"threshold": 10}, id="scalar-override"
    ),
    pytest.param(
        {"notifications": {"enabled": True, "on_success": True}},
        {"notifications": {"on_success": False, "on_start": True}},
        {"notifications": {"enabled": True, "on_success": False, "on_start": True}},
        id="nested-dicts",
    ),
    pytest.param(
        {"temporary": {"paths": {"root": "/tmp"}}},
        {"temporary": {"paths": {"suffix": ".tmp"}}},
        {"temporary": {"paths": {"root": "/tmp", "suffix": ".tmp"}}},
        id="deeply-nested-dicts",
    ),
    pytest.param(
        {"formats": ["PNG", "JPEG", "GIF"]},
        {"formats": ["GIF", "WEBP", "AVIF"]},
        {"formats": ["GIF", "WEBP", "AVIF", "PNG", "JPEG"]},
        id="list-puts-the-override-items-first",
    ),
    pytest.param(
        {"formats": ["PNG", "JPEG"]},
        {"formats": ["JPEG", "PNG"]},
        {"formats": ["JPEG", "PNG"]},
        id="list-reorder-is-respected",
    ),
    pytest.param(
        {"formats": ["PNG"]},
        {"formats": []},
        {"formats": ["PNG"]},
        id="empty-override-list",
    ),
    pytest.param(
        {"formats": []},
        {"formats": ["WEBP", "AVIF"]},
        {"formats": ["WEBP", "AVIF"]},
        id="empty-base-list",
    ),
    pytest.param(
        {"formats": ["PNG"]},
        {"formats": ["WEBP", "WEBP"]},
        {"formats": ["WEBP", "WEBP", "PNG"]},
        id="duplicates-inside-override-are-kept",
    ),
    pytest.param(
        {"rules": [{"from": "SVG", "to": "PNG"}]},
        {"rules": [{"from": "SVG", "to": "PNG"}, {"from": "SVG", "to": "JPEG"}]},
        {"rules": [{"from": "SVG", "to": "PNG"}, {"from": "SVG", "to": "JPEG"}]},
        id="list-of-dicts",
    ),
    pytest.param(
        {"section": {"key": 1}},
        {"section": ["item"]},
        {"section": ["item"]},
        id="list-over-dict",
    ),
    pytest.param(
        {"section": ["item"]},
        {"section": {"key": 1}},
        {"section": {"key": 1}},
        id="dict-over-list",
    ),
    pytest.param(
        {"section": {"key": 1}}, {"section": 5}, {"section": 5}, id="scalar-over-dict"
    ),
    pytest.param(
        {"section": 5},
        {"section": {"key": 1}},
        {"section": {"key": 1}},
        id="dict-over-scalar",
    ),
    pytest.param(
        {"section": ["item"]},
        {"section": "text"},
        {"section": "text"},
        id="string-over-list",
    ),
    pytest.param(
        {"enabled": True}, {"enabled": None}, {"enabled": None}, id="none-wins"
    ),
    pytest.param(
        {"threshold": 1}, {"threshold": True}, {"threshold": True}, id="bool-over-int"
    ),
    pytest.param(
        {"section": {"key": 1}},
        {"other": {"key": 2}},
        {"section": {"key": 1}, "other": {"key": 2}},
        id="new-nested-key",
    ),
    pytest.param({"threshold": 5}, {}, {"threshold": 5}, id="empty-override"),
    pytest.param({}, {"formats": ["PNG"]}, {"formats": ["PNG"]}, id="empty-base"),
    pytest.param({}, {}, {}, id="both-empty"),
]


class TestDeepMergeDicts:
    """``SettingsManager._deep_merge_dicts``."""

    @pytest.mark.parametrize(("base", "override", "expected"), MERGE_CASES)
    def test_merge_follows_the_documented_rules(
        self,
        base: Dict[str, Any],
        override: Dict[str, Any],
        expected: Dict[str, Any],
        manager: SettingsManager,
    ) -> None:
        """Dicts merge recursively, lists start with the override, the rest overrides."""
        assert manager._deep_merge_dicts(base, override) == expected

    def test_inputs_are_not_mutated(self, manager: SettingsManager) -> None:
        """The merge builds a new structure instead of editing its arguments."""
        base = {"notifications": {"enabled": True}, "formats": ["PNG"], "version": "1"}
        override = {
            "notifications": {"on_start": True},
            "formats": ["WEBP"],
            "theme": {"dark": True},
        }
        base_before, override_before = copy.deepcopy(base), copy.deepcopy(override)

        result = manager._deep_merge_dicts(base, override)

        assert base == base_before
        assert override == override_before
        assert result is not base
        assert result is not override


class TestLoadSettings:
    """``SettingsManager.load_settings``."""

    def test_user_values_override_and_extend_the_system_settings(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """Overrides win, siblings survive, new keys appear, lists get prepended."""
        write_json_config(
            "user_settings.json",
            {
                "directory_creation_threshold": 42,
                "notifications": {"enabled": False},
                "brand_new_key": [1],
                "output_restricted_formats": ["XYZ"],
            },
        )

        merged = manager_factory().load_settings()

        assert merged["directory_creation_threshold"] == 42
        assert merged["notifications"]["enabled"] is False
        assert merged["notifications"]["on_success"] is True
        assert merged["brand_new_key"] == [1]
        assert merged["output_restricted_formats"] == [
            "XYZ",
            *shipped_settings["output_restricted_formats"],
        ]
        fake_popen.assert_not_called()

    def test_empty_user_object_leaves_the_system_settings_untouched(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """``{}`` means "no customisations", not "corrupt"."""
        write_json_config("user_settings.json", {})

        merged = manager_factory().load_settings()

        assert merged == shipped_settings
        fake_popen.assert_not_called()

    def test_settings_are_cached_after_the_first_load(
        self, manager: SettingsManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A second call returns the same object without touching the disk."""
        first = manager.load_settings()
        loader = MagicMock(side_effect=AssertionError("the disk must not be read"))
        monkeypatch.setattr(manager, "_load_json_file", loader)

        assert manager.load_settings() is first
        loader.assert_not_called()

    def test_cached_settings_ignore_later_file_changes(
        self,
        manager: SettingsManager,
        write_json_config: Callable[[str, Any], Path],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """Edits on disk only matter after a forced reload."""
        write_json_config("user_settings.json", {"directory_creation_threshold": 42})

        assert (
            manager.get("directory_creation_threshold")
            == shipped_settings["directory_creation_threshold"]
        )

    def test_force_reload_reads_the_files_again(
        self,
        manager: SettingsManager,
        write_json_config: Callable[[str, Any], Path],
    ) -> None:
        """``force_reload=True`` rebuilds and re-caches the merged settings."""
        before = manager.load_settings()
        write_json_config("user_settings.json", {"directory_creation_threshold": 42})

        after = manager.load_settings(force_reload=True)

        assert after["directory_creation_threshold"] == 42
        assert after is not before
        assert before["directory_creation_threshold"] == 5
        assert manager.load_settings() is after

    def test_missing_system_file_falls_back_to_the_shipped_settings(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """The first fallback is the settings file shipped with the package."""
        system_file.unlink()

        assert manager.load_settings(force_reload=True) == shipped_settings

    def test_corrupt_system_file_falls_back_to_the_shipped_settings(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """Invalid JSON in the installed file is handled like a missing file."""
        system_file.write_text("{broken", encoding="utf-8")

        assert manager.load_settings(force_reload=True) == shipped_settings

    def test_system_file_with_invalid_utf8_falls_back_to_the_shipped_settings(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """Undecodable bytes are as corrupt as invalid JSON."""
        system_file.write_bytes(b'{"version": "\xff\xfe"}')

        assert manager.load_settings(force_reload=True) == shipped_settings

    @pytest.mark.parametrize(
        "default_content",
        [None, "{broken"],
        ids=["shipped-file-missing", "shipped-file-corrupt"],
    )
    def test_unusable_system_and_shipped_files_use_the_hardcoded_settings(
        self,
        default_content: Optional[str],
        manager: SettingsManager,
        system_file: Path,
        user_file: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        logger_warning: MagicMock,
    ) -> None:
        """The last fallback is a minimal dictionary, announced with a warning."""
        system_file.unlink()
        user_file.write_text("{}")
        default_file = tmp_path / "default.json"
        if default_content is not None:
            default_file.write_text(default_content)
        monkeypatch.setattr(manager, "_default_config_file", default_file)

        merged = manager.load_settings(force_reload=True)

        assert merged == HARDCODED_FALLBACK_SETTINGS
        logger_warning.assert_any_call("Using hardcoded fallback settings")

    def test_missing_user_file_uses_the_defaults_without_a_notification(
        self,
        manager: SettingsManager,
        user_file: Path,
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """Having no customisations is normal and silent."""
        user_file.unlink()

        assert manager.load_settings(force_reload=True) == shipped_settings
        fake_popen.assert_not_called()

    @pytest.mark.parametrize(
        "content",
        [
            "{broken",
            "",
            "{'single': 'quotes'}",
            '{"open": 1',
            '{"trailing": 1,}',
            "not json at all",
        ],
        ids=["broken", "empty-file", "single-quotes", "open", "comma", "text"],
    )
    def test_corrupt_user_file_notifies_and_uses_the_defaults(
        self,
        content: str,
        write_raw_config: Callable[[str, CorruptContent], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
        logger_warning: MagicMock,
        context: AppContext,
    ) -> None:
        """A desktop notification is raised and the system settings stay in effect."""
        write_raw_config("user_settings.json", content)

        merged = manager_factory().load_settings()

        assert merged == shipped_settings
        argv, keyword_arguments = expected_notification_call(context)
        fake_popen.assert_called_once_with(argv, **keyword_arguments)
        logger_warning.assert_any_call("User settings file corrupted, using defaults")

    def test_notification_text_names_the_user_file(self, context: AppContext) -> None:
        """The message tells the user which file to fix."""
        assert (
            context.text.Notifications.USER_SETTINGS_CORRUPTED_TITLE == "Settings Error"
        )
        assert (
            "user_settings.json"
            in context.text.Notifications.USER_SETTINGS_CORRUPTED_MESSAGE
        )

    @pytest.mark.parametrize(
        "error",
        [
            FileNotFoundError("notify-send"),
            PermissionError("denied"),
            OSError("exec format error"),
        ],
        ids=["tool-missing", "permission-denied", "os-error"],
    )
    def test_failing_notification_does_not_break_loading(
        self,
        error: OSError,
        write_raw_config: Callable[[str, CorruptContent], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """Without ``notify-send`` the application still starts on the defaults."""
        fake_popen.side_effect = error
        write_raw_config("user_settings.json", "{broken")

        merged = manager_factory().load_settings()

        assert merged == shipped_settings
        fake_popen.assert_called_once()

    @pytest.mark.parametrize(
        "raw_json",
        [
            "[1, 2]",
            "[]",
            "5",
            "0",
            '"text"',
            '""',
            "null",
            "true",
            "false",
        ],
        ids=[
            "list",
            "empty-list",
            "number",
            "zero",
            "string",
            "empty-string",
            "null",
            "true",
            "false",
        ],
    )
    def test_user_settings_that_are_not_an_object_fall_back_to_the_defaults(
        self,
        raw_json: str,
        write_raw_config: Callable[[str, CorruptContent], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """Valid JSON of the wrong shape must not crash the start-up."""
        write_raw_config("user_settings.json", raw_json)

        merged = manager_factory().load_settings()

        assert merged == shipped_settings

    def test_user_file_with_invalid_utf8_falls_back_to_the_defaults(
        self,
        write_raw_config: Callable[[str, CorruptContent], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """Undecodable bytes are handled like corrupt JSON instead of raising."""
        write_raw_config("user_settings.json", b'{"name": "\xff\xfe"}')

        merged = manager_factory().load_settings()

        assert merged == shipped_settings


class TestNeedsVersionUpdate:
    """``SettingsManager._needs_version_update``."""

    @pytest.mark.parametrize(
        ("installed", "available", "expected"),
        [
            pytest.param("2.0", "2.0", False, id="same-version"),
            pytest.param("1.0", "2.0", True, id="older-installed"),
            pytest.param("1.9", "1.10", True, id="numeric-order-older"),
            pytest.param("2.0", "2.0.1", True, id="patch-release-available"),
            pytest.param("2.0.1", "1.9.0", False, id="newer-installed-is-kept"),
            pytest.param("1.10", "1.9", False, id="numeric-order-newer"),
            pytest.param("10.0", "9.0", False, id="two-digit-major-is-newer"),
        ],
    )
    def test_only_a_newer_available_version_triggers_an_update(
        self, installed: str, available: str, expected: bool, manager: SettingsManager
    ) -> None:
        """The docstring promises "True if settings should be replaced with newer"."""
        result = manager._needs_version_update(
            {"version": installed}, {"version": available}
        )

        assert result is expected

    def test_missing_installed_version_counts_as_outdated(
        self, manager: SettingsManager
    ) -> None:
        """Settings without a version are replaced."""
        assert manager._needs_version_update({}, {"version": "2.0"}) is True

    def test_other_keys_do_not_influence_the_decision(
        self, manager: SettingsManager
    ) -> None:
        """Only the ``version`` entry is compared."""
        installed = {"version": "2.0", "marker": "local edit"}
        available = {"version": "2.0", "marker": "shipped"}

        assert manager._needs_version_update(installed, available) is False


class TestGet:
    """``SettingsManager.get``."""

    def test_returns_the_stored_value(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """Existing keys come from the merged settings."""
        assert manager.get("version") == shipped_settings["version"]

    def test_unknown_key_returns_none_by_default(
        self, manager: SettingsManager
    ) -> None:
        """The default ``default`` is ``None``."""
        assert manager.get("no_such_setting") is None

    def test_unknown_key_returns_the_given_default(
        self, manager: SettingsManager
    ) -> None:
        """An explicit default is returned for missing keys."""
        assert manager.get("no_such_setting", 30000) == 30000

    @pytest.mark.parametrize(
        "stored",
        [False, 0, "", [], {}, None],
        ids=["false", "zero", "empty-str", "list", "dict", "none"],
    )
    def test_falsy_stored_values_are_not_replaced_by_the_default(
        self, stored: Any, manager: SettingsManager
    ) -> None:
        """Only absent keys fall back to the default."""
        manager._merged_settings["sample_setting"] = stored

        assert manager.get("sample_setting", "fallback") == stored

    def test_loads_the_settings_when_nothing_is_cached(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """``get`` works on a manager whose cache was dropped."""
        manager._merged_settings = None

        assert manager.get("version") == shipped_settings["version"]


class TestSpecialRules:
    """``get_special_rules`` and ``find_special_rule``."""

    def test_get_special_rules_returns_the_shipped_list(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """Section markers are part of the list."""
        assert manager.get_special_rules() == shipped_settings["special_rules"]

    def test_get_special_rules_defaults_to_an_empty_list(
        self, manager: SettingsManager
    ) -> None:
        """A settings file without the key has no special rules."""
        del manager._merged_settings["special_rules"]

        assert manager.get_special_rules() == []

    def test_user_rules_are_listed_before_the_shipped_ones(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """The list merge puts customisations first."""
        user_rule = {"from": "PNG", "to": "XYZ", "command": "convert '{input}'"}
        write_json_config("user_settings.json", {"special_rules": [user_rule]})

        rules = manager_factory().get_special_rules()

        assert rules[0] == user_rule
        assert rules[1:] == shipped_settings["special_rules"]

    def test_find_returns_the_matching_shipped_rule(
        self, manager: SettingsManager
    ) -> None:
        """A built-in rule is found by its source and target."""
        rule = manager.find_special_rule("PDF", "JPEG")

        assert rule is not None
        assert (rule["from"], rule["to"]) == ("PDF", "JPEG")
        assert "command" in rule

    @pytest.mark.parametrize(
        ("from_format", "to_format"),
        [("pdf", "jpeg"), ("Pdf", "JpEg"), ("PDF", "jpeg"), ("pdf", "JPEG")],
    )
    def test_find_ignores_the_case_of_its_arguments(
        self, from_format: str, to_format: str, manager: SettingsManager
    ) -> None:
        """Both formats are upper-cased before comparing."""
        assert manager.find_special_rule(from_format, to_format) is not None

    def test_find_ignores_the_case_of_the_rule_fields(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """User rules written in lower case still match."""
        user_rule = {"from": "svg", "to": "webp", "command": "convert '{input}'"}
        write_json_config("user_settings.json", {"special_rules": [user_rule]})

        assert manager_factory().find_special_rule("SVG", "WEBP") == user_rule

    def test_first_matching_rule_wins(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """Among duplicates, the one listed first is returned."""
        first = {"from": "SVG", "to": "WEBP", "command": "first"}
        second = {"from": "SVG", "to": "WEBP", "command": "second"}
        write_json_config("user_settings.json", {"special_rules": [first, second]})

        assert manager_factory().find_special_rule("SVG", "WEBP") == first

    def test_user_rule_overrides_the_shipped_rule_for_the_same_pair(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """User rules are prepended, so they win over built-in ones."""
        user_rule = {"from": "PDF", "to": "JPEG", "command": "custom '{input}'"}
        write_json_config("user_settings.json", {"special_rules": [user_rule]})

        assert manager_factory().find_special_rule("PDF", "JPEG") == user_rule

    @pytest.mark.parametrize(
        ("from_format", "to_format"),
        [("PDF", "MP4"), ("MP4", "PDF"), ("XYZ", "ABC"), ("PDF", "PDF"), ("PDF", "")],
    )
    def test_find_returns_none_without_a_match(
        self, from_format: str, to_format: str, manager: SettingsManager
    ) -> None:
        """Both sides must match for a rule to be found."""
        assert manager.find_special_rule(from_format, to_format) is None

    def test_find_does_not_return_section_markers(
        self, manager: SettingsManager
    ) -> None:
        """``{"_COMMENT_": ...}`` entries are not conversions."""
        assert manager.find_special_rule("", "") is None

    def test_find_without_any_special_rules_returns_none(
        self, manager: SettingsManager
    ) -> None:
        """A settings file without the key behaves like an empty list."""
        del manager._merged_settings["special_rules"]

        assert manager.find_special_rule("PDF", "JPEG") is None

    def test_find_with_null_special_rules_returns_none(
        self, manager: SettingsManager
    ) -> None:
        """``"special_rules": null`` must not crash the lookup."""
        manager._merged_settings["special_rules"] = None

        assert manager.find_special_rule("PDF", "JPEG") is None

    def test_find_results_are_cached(self, manager: SettingsManager) -> None:
        """A repeated lookup returns the very same object."""
        first = manager.find_special_rule("PDF", "JPEG")
        info_before = SettingsManager.find_special_rule.cache_info()

        second = manager.find_special_rule("PDF", "JPEG")

        info_after = SettingsManager.find_special_rule.cache_info()
        assert second is first
        assert info_after.hits == info_before.hits + 1


class TestOutputRestrictedFormats:
    """``SettingsManager.get_output_restricted_formats``."""

    def test_returns_the_shipped_list_as_a_set(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """The list in the settings becomes a set of upper-case names."""
        restricted = manager.get_output_restricted_formats()

        assert isinstance(restricted, set)
        assert restricted == set(shipped_settings["output_restricted_formats"])

    @pytest.mark.parametrize(
        ("configured", "expected"),
        [
            (["raw", "Deb", "CR2"], {"RAW", "DEB", "CR2"}),
            ([], set()),
            (["jpeg", "JPEG"], {"JPEG"}),
        ],
        ids=["mixed-case", "empty", "duplicates"],
    )
    def test_names_are_upper_cased(
        self,
        configured: List[str],
        expected: set,
        manager: SettingsManager,
    ) -> None:
        """Case does not matter in the settings file."""
        manager._merged_settings["output_restricted_formats"] = configured

        assert manager.get_output_restricted_formats() == expected

    def test_missing_key_gives_an_empty_set(self, manager: SettingsManager) -> None:
        """No restrictions are configured unless the key exists."""
        del manager._merged_settings["output_restricted_formats"]

        assert manager.get_output_restricted_formats() == set()

    def test_user_restrictions_extend_the_shipped_ones(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """The list merge adds user entries without dropping built-in ones."""
        write_json_config("user_settings.json", {"output_restricted_formats": ["avif"]})

        restricted = manager_factory().get_output_restricted_formats()

        assert restricted == set(shipped_settings["output_restricted_formats"]) | {
            "AVIF"
        }

    def test_result_is_cached(self, manager: SettingsManager) -> None:
        """A repeated call returns the same set object."""
        assert (
            manager.get_output_restricted_formats()
            is manager.get_output_restricted_formats()
        )


class TestDefaultFormats:
    """``SettingsManager.get_default_formats``."""

    def test_returns_the_configured_formats(
        self, manager: SettingsManager, shipped_settings: Dict[str, Any]
    ) -> None:
        """Every group listed in the settings returns its configured formats."""
        for group_name, formats in shipped_settings["default_formats"].items():
            assert manager.get_default_formats(group_name) == formats, group_name

    def test_configured_formats_are_upper_cased(self, manager: SettingsManager) -> None:
        """Lower-case entries are normalised."""
        manager._merged_settings["default_formats"] = {"IMAGE": ["png", "Jpg"]}

        assert manager.get_default_formats("IMAGE") == ["PNG", "JPG"]

    @pytest.mark.parametrize(
        ("group_name", "expected"),
        [
            ("IMAGE", ["PNG", "JPEG"]),
            ("VIDEO", ["MP4", "MKV"]),
            ("AUDIO", ["MP3", "AAC"]),
            ("DOCUMENT", ["PDF", "DOCX"]),
            ("ARCHIVE", ["ZIP", "ISO"]),
        ],
    )
    def test_hardcoded_defaults_apply_when_the_section_is_missing(
        self, group_name: str, expected: List[str], manager: SettingsManager
    ) -> None:
        """Five groups have built-in defaults."""
        del manager._merged_settings["default_formats"]

        assert manager.get_default_formats(group_name) == expected

    def test_hardcoded_defaults_apply_to_a_group_missing_from_the_section(
        self, manager: SettingsManager
    ) -> None:
        """The fallback is per group, not all-or-nothing."""
        manager._merged_settings["default_formats"] = {"VIDEO": ["mkv"]}

        assert manager.get_default_formats("VIDEO") == ["MKV"]
        assert manager.get_default_formats("IMAGE") == ["PNG", "JPEG"]

    @pytest.mark.parametrize("group_name", ["UNKNOWN", "", "DOCUMENTS"])
    def test_unknown_group_has_no_defaults(
        self, group_name: str, manager: SettingsManager
    ) -> None:
        """Groups without configuration and without a built-in default are empty."""
        assert manager.get_default_formats(group_name) == []

    def test_result_is_a_list_even_when_the_fallback_is_a_tuple(
        self, manager: SettingsManager
    ) -> None:
        """The built-in defaults are tuples internally but returned as lists."""
        del manager._merged_settings["default_formats"]

        assert type(manager.get_default_formats("IMAGE")) is list

    @pytest.mark.parametrize("group_name", ["image", "Image", "iMaGe"])
    def test_group_name_is_case_insensitive(
        self, group_name: str, manager: SettingsManager
    ) -> None:
        """The docstring promises a case-insensitive group name."""
        assert manager.get_default_formats(group_name) == ["PNG", "JPEG"]

    @pytest.mark.parametrize(
        "group_name",
        ["OFFICE", "SPREADSHEET", "PRESENTATION", "MARKUP", "DATA"],
    )
    def test_every_real_group_has_a_builtin_default(
        self, group_name: str, manager: SettingsManager, context: AppContext
    ) -> None:
        """Without a ``default_formats`` section no real group may end up empty.

        A default may belong to another group: presentations default to PDF.
        """
        del manager._merged_settings["default_formats"]

        formats = manager.get_default_formats(group_name)

        assert formats
        assert all(
            context.formats.get_format_group(format_name) for format_name in formats
        )

    def test_user_formats_that_are_new_are_prepended(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """A format the user adds becomes the first choice."""
        write_json_config(
            "user_settings.json", {"default_formats": {"IMAGE": ["WEBP"]}}
        )

        assert manager_factory().get_default_formats("IMAGE") == [
            "WEBP",
            "PNG",
            "JPEG",
        ]

    def test_user_order_decides_the_first_choice(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
    ) -> None:
        """A user who lists ``["JPEG", "PNG"]`` expects JPEG first."""
        write_json_config(
            "user_settings.json", {"default_formats": {"IMAGE": ["JPEG", "PNG"]}}
        )

        assert manager_factory().get_default_formats("IMAGE")[:2] == ["JPEG", "PNG"]

    def test_result_is_cached(self, manager: SettingsManager) -> None:
        """A repeated call is served from the cache."""
        manager.get_default_formats("IMAGE")
        info_before = SettingsManager.get_default_formats.cache_info()

        manager.get_default_formats("IMAGE")

        info_after = SettingsManager.get_default_formats.cache_info()
        assert info_after.hits == info_before.hits + 1


class TestCachesAfterReload:
    """Cached getters must follow ``load_settings(force_reload=True)``."""

    def test_output_restricted_formats_follow_a_reload(
        self,
        manager: SettingsManager,
        write_json_config: Callable[[str, Any], Path],
    ) -> None:
        """A restriction added to the user file shows up after a reload."""
        assert "XYZ" not in manager.get_output_restricted_formats()
        write_json_config("user_settings.json", {"output_restricted_formats": ["XYZ"]})

        manager.load_settings(force_reload=True)

        assert "XYZ" in manager.get_output_restricted_formats()

    def test_special_rule_lookup_follows_a_reload(
        self,
        manager: SettingsManager,
        write_json_config: Callable[[str, Any], Path],
    ) -> None:
        """A rule added to the user file is found after a reload."""
        rule = {"from": "PNG", "to": "XYZ", "command": "convert '{input}' '{output}'"}
        assert manager.find_special_rule("PNG", "XYZ") is None
        write_json_config("user_settings.json", {"special_rules": [rule]})

        manager.load_settings(force_reload=True)

        assert manager.find_special_rule("PNG", "XYZ") == rule

    def test_default_formats_follow_a_reload(
        self,
        manager: SettingsManager,
        write_json_config: Callable[[str, Any], Path],
    ) -> None:
        """A default format added to the user file shows up after a reload."""
        assert manager.get_default_formats("IMAGE") == ["PNG", "JPEG"]
        write_json_config(
            "user_settings.json", {"default_formats": {"IMAGE": ["WEBP"]}}
        )

        manager.load_settings(force_reload=True)

        assert "WEBP" in manager.get_default_formats("IMAGE")

    def test_remote_update_reaches_the_cached_getters(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """New system settings fetched in the background must take effect."""
        assert "AVIF" not in manager.get_default_formats("IMAGE")
        remote = copy.deepcopy(shipped_settings)
        remote["version"] = "99.0"
        remote["default_formats"]["IMAGE"] = ["AVIF", "WEBP"]
        remote_settings.serve(remote)

        check_remote_settings(manager)

        assert "AVIF" in manager.get_default_formats("IMAGE")


class TestCheckRemoteSettings:
    """``SettingsManager._check_remote_settings`` (the real function)."""

    def test_constants_describe_a_short_weekly_https_check(self) -> None:
        """The URL is HTTPS, the default interval a week and the timeout short."""
        assert REMOTE_SETTINGS_URL.startswith("https://")
        assert REMOTE_SETTINGS_URL.endswith("/settings.json")
        assert DEFAULT_CHECK_INTERVAL_DAYS == 7
        assert 0 < REMOTE_FETCH_TIMEOUT <= 10

    @pytest.mark.parametrize("flag", [False, 0, None], ids=["false", "zero", "none"])
    def test_opt_out_skips_the_check_entirely(
        self,
        flag: Any,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
    ) -> None:
        """With ``auto_update_settings`` off nothing is fetched or recorded."""
        write_json_config("user_settings.json", {"auto_update_settings": flag})
        manager = manager_factory()

        check_remote_settings(manager)

        assert remote_settings.calls == []
        assert not timestamp_file.exists()

    def test_missing_opt_out_flag_means_the_check_is_enabled(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """``auto_update_settings`` defaults to ``True``."""
        remote_settings.serve({"version": shipped_settings["version"]})
        del manager._merged_settings["auto_update_settings"]

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1

    def test_request_targets_the_documented_url(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        shipped_settings: Dict[str, Any],
    ) -> None:
        """The request carries the project user agent and a short timeout."""
        remote_settings.serve({"version": shipped_settings["version"]})

        check_remote_settings(manager)

        request, timeout = remote_settings.calls[0]
        assert request.full_url == REMOTE_SETTINGS_URL
        assert request.get_header("User-agent") == "SimplyConvertFile"
        assert timeout == REMOTE_FETCH_TIMEOUT

    def test_first_check_without_a_timestamp_goes_to_the_network(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """A missing timestamp file means "never checked"."""
        remote_settings.serve({"version": shipped_settings["version"]})
        assert not timestamp_file.exists()

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1

    def test_recent_check_is_skipped(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
    ) -> None:
        """Checked yesterday with a weekly interval: nothing happens."""
        recorded = str(time.time() - SECONDS_PER_DAY)
        timestamp_file.write_text(recorded)

        check_remote_settings(manager)

        assert remote_settings.calls == []
        assert timestamp_file.read_text() == recorded

    def test_stale_check_goes_to_the_network_and_refreshes_the_timestamp(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """Eight days with a weekly interval: the check runs."""
        remote_settings.serve({"version": shipped_settings["version"]})
        old_check = time.time() - 8 * SECONDS_PER_DAY
        timestamp_file.write_text(str(old_check))

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1
        assert float(timestamp_file.read_text()) > old_check

    @pytest.mark.parametrize(
        ("interval_days", "age_days", "expect_check"),
        [
            pytest.param(1, 2.0, True, id="daily-interval-two-days-old"),
            pytest.param(1, 0.5, False, id="daily-interval-half-a-day-old"),
            pytest.param(30, 10.0, False, id="monthly-interval-ten-days-old"),
            pytest.param(30, 31.0, True, id="monthly-interval-month-old"),
            pytest.param(0, 0.0, True, id="zero-interval-always-checks"),
        ],
    )
    def test_configured_interval_is_honoured(
        self,
        interval_days: int,
        age_days: float,
        expect_check: bool,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """``settings_check_interval_days`` replaces the one-week default."""
        write_json_config(
            "user_settings.json", {"settings_check_interval_days": interval_days}
        )
        manager = manager_factory()
        remote_settings.serve({"version": shipped_settings["version"]})
        timestamp_file.write_text(str(time.time() - age_days * SECONDS_PER_DAY))

        check_remote_settings(manager)

        assert len(remote_settings.calls) == (1 if expect_check else 0)

    @pytest.mark.parametrize(
        ("age_days", "expect_check"),
        [(6.0, False), (8.0, True)],
        ids=["six-days-old", "eight-days-old"],
    )
    def test_missing_interval_setting_defaults_to_one_week(
        self,
        age_days: float,
        expect_check: bool,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """Without ``settings_check_interval_days`` seven days apply."""
        del manager._merged_settings["settings_check_interval_days"]
        remote_settings.serve({"version": shipped_settings["version"]})
        timestamp_file.write_text(str(time.time() - age_days * SECONDS_PER_DAY))

        check_remote_settings(manager)

        assert len(remote_settings.calls) == (1 if expect_check else 0)

    @pytest.mark.parametrize(
        ("seconds_since_last_check", "expect_check"),
        [
            pytest.param(7 * SECONDS_PER_DAY - 1, False, id="one-second-early"),
            pytest.param(7 * SECONDS_PER_DAY, True, id="exactly-on-time"),
            pytest.param(7 * SECONDS_PER_DAY + 1, True, id="one-second-late"),
        ],
    )
    def test_interval_boundary_is_inclusive(
        self,
        seconds_since_last_check: int,
        expect_check: bool,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The check runs as soon as a full interval has elapsed."""
        now = 2_000_000_000.0
        monkeypatch.setattr(settings_module, "time", SimpleNamespace(time=lambda: now))
        remote_settings.serve({"version": shipped_settings["version"]})
        timestamp_file.write_text(str(now - seconds_since_last_check))

        check_remote_settings(manager)

        assert len(remote_settings.calls) == (1 if expect_check else 0)
        if expect_check:
            assert timestamp_file.read_text() == str(now)

    def test_timestamp_is_written_after_a_successful_check(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """The file records when the last successful check happened."""
        remote_settings.serve({"version": shipped_settings["version"]})

        before = time.time()
        check_remote_settings(manager)
        after = time.time()

        assert before <= float(timestamp_file.read_text()) <= after

    def test_same_version_leaves_the_system_file_untouched(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """An up-to-date system file is not rewritten."""
        content_before = system_file.read_bytes()
        mtime_before = system_file.stat().st_mtime_ns
        remote_settings.serve({"version": shipped_settings["version"], "marker": "x"})

        check_remote_settings(manager)

        assert system_file.read_bytes() == content_before
        assert system_file.stat().st_mtime_ns == mtime_before
        assert manager.get("marker") is None

    def test_newer_remote_version_replaces_the_system_file_and_reloads(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        user_file: Path,
        timestamp_file: Path,
    ) -> None:
        """The new system file is written, used at once, and the user file kept."""
        write_json_config("user_settings.json", {"directory_creation_threshold": 42})
        manager = manager_factory()
        remote = {
            "version": "99.0",
            "marker": "from-remote",
            "directory_creation_threshold": 1,
        }
        remote_settings.serve(remote)

        check_remote_settings(manager)

        assert json.loads(system_file.read_text()) == remote
        assert manager.get("marker") == "from-remote"
        assert manager.get("directory_creation_threshold") == 42
        assert json.loads(user_file.read_text()) == {"directory_creation_threshold": 42}
        assert timestamp_file.is_file()

    def test_remote_settings_with_an_invalid_entry_are_not_installed(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """A newer version holding a wrongly typed value is ignored and retried later."""
        installed = system_file.read_text()
        remote_settings.serve(
            {"version": "99.0", "directory_creation_threshold": "many"}
        )

        check_remote_settings(manager)

        assert system_file.read_text() == installed
        assert not timestamp_file.exists()

    def test_updated_system_file_is_indented_utf8(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
    ) -> None:
        """The file is human readable and keeps non-ASCII text as is."""
        remote_settings.serve({"version": "99.0", "title": "café ✓"})

        check_remote_settings(manager)

        content = system_file.read_text(encoding="utf-8")
        assert "café ✓" in content
        assert '\n    "version": "99.0"' in content

    def test_older_remote_version_does_not_replace_the_system_file(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
    ) -> None:
        """A remote document older than the installed one is ignored."""
        installed = {"version": "99.0", "marker": "installed"}
        system_file.write_text(json.dumps(installed))
        remote_settings.serve({"version": "1.0", "marker": "stale-remote"})

        check_remote_settings(manager)

        assert json.loads(system_file.read_text()) == installed

    @pytest.mark.parametrize(
        "error",
        [
            urllib.error.URLError("offline"),
            urllib.error.HTTPError(
                REMOTE_SETTINGS_URL, 503, "Service Unavailable", {}, None
            ),
            TimeoutError("timed out"),
            ConnectionResetError("reset by peer"),
            OSError("network unreachable"),
        ],
        ids=["url-error", "http-503", "timeout", "connection-reset", "os-error"],
    )
    def test_network_errors_are_swallowed(
        self,
        error: BaseException,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """Offline start-ups stay silent and leave all files alone."""
        content_before = system_file.read_bytes()
        remote_settings.fail_with(error)

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1
        assert system_file.read_bytes() == content_before
        assert not timestamp_file.exists()

    @pytest.mark.parametrize(
        "body",
        [b"", b"<html>not json</html>", b"{", b"\xff\xfe\xfd"],
        ids=["empty", "html", "truncated", "invalid-utf8"],
    )
    def test_unparsable_responses_are_swallowed(
        self,
        body: bytes,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """A broken server response changes nothing."""
        content_before = system_file.read_bytes()
        remote_settings.serve_bytes(body)

        check_remote_settings(manager)

        assert system_file.read_bytes() == content_before
        assert not timestamp_file.exists()

    @pytest.mark.parametrize(
        "document",
        [[], [1, 2], 5, "text", None, True],
        ids=["empty-list", "list", "number", "string", "null", "boolean"],
    )
    def test_valid_json_that_is_not_an_object_is_swallowed(
        self,
        document: Any,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """Only JSON objects can be settings; anything else is ignored."""
        content_before = system_file.read_bytes()
        remote_settings.serve(document)

        check_remote_settings(manager)

        assert system_file.read_bytes() == content_before
        assert not timestamp_file.exists()

    def test_corrupt_local_system_file_is_swallowed(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """A damaged installed file is repaired at the next start, not here."""
        system_file.write_text("{broken")
        remote_settings.serve({"version": "99.0"})

        check_remote_settings(manager)

        assert system_file.read_text() == "{broken"
        assert not timestamp_file.exists()

    @pytest.mark.parametrize(
        "garbage",
        ["garbage", "", "   ", "12:30:00", b"\xff\xfe\xfd"],
        ids=["text", "empty", "blank", "clock-time", "invalid-utf8"],
    )
    def test_unreadable_timestamp_counts_as_never_checked(
        self,
        garbage: CorruptContent,
        manager: SettingsManager,
        write_raw_config: Callable[[str, CorruptContent], Path],
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        system_file: Path,
        timestamp_file: Path,
    ) -> None:
        """A damaged timestamp must not disable the update check forever."""
        write_raw_config(".last_settings_check", garbage)
        remote = {"version": "99.0", "marker": "from-remote"}
        remote_settings.serve(remote)

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1
        assert json.loads(system_file.read_text()) == remote
        assert float(timestamp_file.read_text()) > 0

    def test_timestamp_from_the_future_does_not_block_the_check(
        self,
        manager: SettingsManager,
        remote_settings: RemoteSettings,
        check_remote_settings: Callable[[SettingsManager], None],
        timestamp_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """A clock that was once wrong must not postpone checks for years."""
        remote_settings.serve({"version": shipped_settings["version"]})
        timestamp_file.write_text(str(time.time() + 365 * SECONDS_PER_DAY))

        check_remote_settings(manager)

        assert len(remote_settings.calls) == 1


class TestGetConverterTemplate:
    """``SettingsManager.get_converter_template``."""

    def test_by_target_template_is_returned_without_a_rule(
        self, shipped_settings: Dict[str, Any], context: AppContext
    ) -> None:
        """Format-specific templates win and carry no rule dictionary."""
        expected = shipped_settings["image_rules"]["by_target"]["PNG"]

        assert context.settings.get_converter_template("image", "PNG") == (
            expected,
            None,
        )

    @pytest.mark.parametrize("target", ["png", "Png", "pNG"])
    def test_target_lookup_is_case_insensitive(
        self,
        target: str,
        override_settings: Callable[..., Dict[str, Any]],
        context: AppContext,
    ) -> None:
        """The target is upper-cased before the ``by_target`` lookup."""
        override_settings(
            image_rules={"by_target": {"PNG": "png-command"}, "default": "fallback"}
        )

        assert context.settings.get_converter_template("image", target) == (
            "png-command",
            None,
        )

    def test_other_targets_use_the_default_template_and_return_the_rule(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """The general template comes with its whole rule dictionary."""
        rules = {"by_target": {"PNG": "png-command"}, "default": "default-command"}
        override_settings(image_rules=rules)

        template, rule = context.settings.get_converter_template("image", "BMP")

        assert template == "default-command"
        assert rule == rules

    def test_list_templates_are_passed_through_unchanged(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """Multi-step templates stay lists; joining happens later."""
        steps = ["first '{input}' '{temp_dir}'", "second '{temp_dir}' '{output}'"]
        override_settings(office_rules={"by_target": {"PDF": steps}, "default": steps})

        by_target_template, _ = context.settings.get_converter_template("office", "pdf")
        default_template, _ = context.settings.get_converter_template("office", "ODT")

        assert by_target_template == steps
        assert default_template == steps

    def test_shipped_multi_step_templates_are_lists(self, context: AppContext) -> None:
        """Office and archive conversions are shipped as step lists."""
        office_template, _ = context.settings.get_converter_template("office", "PDF")
        archive_template, _ = context.settings.get_converter_template("archive", "ZIP")

        assert isinstance(office_template, list)
        assert isinstance(archive_template, list)

    def test_missing_default_returns_no_template(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """A section without a general template cannot convert other targets."""
        override_settings(image_rules={"by_target": {"PNG": "png-command"}})

        template, _ = context.settings.get_converter_template("image", "BMP")

        assert template is None

    def test_section_without_by_target_uses_the_default(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """``by_target`` is optional."""
        override_settings(audio_rules={"default": "default-command"})

        template, rule = context.settings.get_converter_template("audio", "MP3")

        assert template == "default-command"
        assert rule == {"default": "default-command"}

    @pytest.mark.parametrize("converter_type", ["bogus", "", "IMAGE", "document"])
    def test_unknown_converter_type_returns_no_template(
        self, converter_type: str, context: AppContext
    ) -> None:
        """Only lower-case, configured section names resolve."""
        template, _ = context.settings.get_converter_template(converter_type, "PNG")

        assert template is None

    def test_special_type_finds_the_rule_by_the_input_file_extension(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """The source format comes from the input file name."""
        rule = {"from": "SVG", "to": "PNG", "command": "convert '{input}' '{output}'"}
        override_settings(special_rules=[rule])

        result = context.settings.get_converter_template("special", "png", "SVG")

        assert result == (rule["command"], rule)

    def test_special_type_passes_list_commands_through(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """Step lists are returned as they are stored."""
        steps = ["first '{input}' '{temp_dir}'", "second '{temp_dir}' '{output}'"]
        rule = {"from": "ODS", "to": "JSON", "command": steps}
        override_settings(special_rules=[rule])

        template, found_rule = context.settings.get_converter_template(
            "special", "JSON", "ODS"
        )

        assert template == steps
        assert found_rule == rule

    def test_special_type_matches_compound_source_formats(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """A ``TAR.GZ`` source format finds the ``TAR.GZ`` rule."""
        rule = {"from": "TAR.GZ", "to": "ZIP", "command": "repack '{input}'"}
        override_settings(special_rules=[rule])

        template, _ = context.settings.get_converter_template(
            "special", "ZIP", "TAR.GZ"
        )

        assert template == "repack '{input}'"

    def test_special_type_without_a_source_format_finds_nothing(
        self,
        override_settings: Callable[..., Dict[str, Any]],
        logger_warning: MagicMock,
        context: AppContext,
    ) -> None:
        """Without a source format no special rule can match."""
        override_settings(
            special_rules=[{"from": "SVG", "to": "PNG", "command": "convert"}]
        )

        assert context.settings.get_converter_template("special", "PNG") == (
            None,
            None,
        )
        logger_warning.assert_any_call("No special rule found for {} -> {}", "", "PNG")

    def test_special_type_without_a_matching_rule_finds_nothing(
        self,
        override_settings: Callable[..., Dict[str, Any]],
        logger_warning: MagicMock,
        context: AppContext,
    ) -> None:
        """An unknown conversion yields neither template nor rule."""
        override_settings(special_rules=[])

        result = context.settings.get_converter_template("special", "PNG", "SVG")

        assert result == (None, None)
        logger_warning.assert_any_call(
            "No special rule found for {} -> {}", "SVG", "PNG"
        )

    @pytest.mark.parametrize(
        "rule",
        [
            {"from": "SVG", "to": "PNG"},
            {"from": "SVG", "to": "PNG", "command": ""},
            {"from": "SVG", "to": "PNG", "command": []},
            {"from": "SVG", "to": "PNG", "command": None},
        ],
        ids=["missing", "empty-string", "empty-list", "none"],
    )
    def test_special_rule_without_a_command_returns_nothing(
        self,
        rule: Dict[str, Any],
        override_settings: Callable[..., Dict[str, Any]],
        logger_warning: MagicMock,
        context: AppContext,
    ) -> None:
        """A rule that has no command cannot be executed."""
        override_settings(special_rules=[rule])

        result = context.settings.get_converter_template("special", "PNG", "SVG")

        assert result == (None, None)
        logger_warning.assert_any_call("Special rule found but has no command")

    def test_special_type_ignores_the_regular_rule_sections(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """``special_rules`` is the only source for the special type."""
        override_settings(
            special_rules=[],
            image_rules={"by_target": {"PNG": "ignored"}, "default": "ignored"},
        )

        result = context.settings.get_converter_template("special", "PNG", "SVG")

        assert result == (None, None)
