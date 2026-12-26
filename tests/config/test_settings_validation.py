"""Tests for how ``SettingsManager`` reacts to invalid settings entries."""

import json
from pathlib import Path
from typing import Any, Callable, Dict
from unittest.mock import MagicMock

from simplyconvertfile.config.settings import SettingsManager

VALID_RULE = {"from": "A", "to": "B", "command": "tool '{input}' '{output}'"}


class TestInvalidUserSettings:
    """Entries of ``user_settings.json`` that fail validation."""

    def test_invalid_entry_is_ignored_and_the_default_applies(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """A value of the wrong type never reaches the merged settings."""
        write_json_config(
            "user_settings.json", {"directory_creation_threshold": "many"}
        )

        merged = manager_factory().load_settings()

        assert (
            merged["directory_creation_threshold"]
            == shipped_settings["directory_creation_threshold"]
        )

    def test_valid_entries_next_to_an_invalid_one_still_apply(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
    ) -> None:
        """Only the offending value is dropped."""
        write_json_config(
            "user_settings.json",
            {
                "directory_creation_threshold": "many",
                "output_directory_name": "out",
                "notifications": {"enabled": "yes", "on_success": False},
            },
        )

        merged = manager_factory().load_settings()

        assert merged["output_directory_name"] == "out"
        assert merged["notifications"]["on_success"] is False
        assert merged["notifications"]["enabled"] is True

    def test_dangerous_commands_stay_blocked_for_a_text_flag(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
    ) -> None:
        """``"false"`` is a non-empty string and would read as true if it were kept."""
        write_json_config("user_settings.json", {"allow_dangerous_commands": "false"})

        manager = manager_factory()

        assert manager.get("allow_dangerous_commands") is False

    def test_output_folder_cannot_leave_the_source_folder(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """A path as the output folder name is rejected."""
        write_json_config(
            "user_settings.json", {"output_directory_name": "../elsewhere"}
        )

        manager = manager_factory()

        assert (
            manager.get("output_directory_name")
            == shipped_settings["output_directory_name"]
        )

    def test_broken_special_rule_is_dropped_and_good_ones_are_kept(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """User rules are prepended to the shipped ones, minus the broken one."""
        write_json_config(
            "user_settings.json",
            {"special_rules": [{"from": "A"}, VALID_RULE]},
        )

        rules = manager_factory().get_special_rules()

        assert rules == [VALID_RULE, *shipped_settings["special_rules"]]

    def test_user_is_told_once_about_invalid_entries(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
    ) -> None:
        """The same notification as for a corrupt file, however many entries fail."""
        write_json_config(
            "user_settings.json",
            {"directory_creation_threshold": "many", "use_canonical_formats": "yes"},
        )

        manager_factory().load_settings()

        assert fake_popen.call_count == 1
        assert fake_popen.call_args.args[0][0] == "notify-send"

    def test_every_invalid_entry_is_logged_with_its_location(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
        logger_warning: MagicMock,
    ) -> None:
        """The warning names the file and the path of the entry."""
        write_json_config("user_settings.json", {"notifications": {"enabled": "yes"}})

        manager_factory().load_settings()

        logged = [str(call.args[-1]) for call in logger_warning.call_args_list]
        assert any("notifications.enabled" in message for message in logged)

    def test_valid_settings_raise_no_notification_or_warning(
        self,
        write_json_config: Callable[[str, Any], Path],
        manager_factory: Callable[[], SettingsManager],
        fake_popen: MagicMock,
        logger_warning: MagicMock,
    ) -> None:
        """Customisations that pass validation are silent."""
        write_json_config(
            "user_settings.json",
            {"directory_creation_threshold": 3, "special_rules": [VALID_RULE]},
        )

        manager_factory().load_settings()

        fake_popen.assert_not_called()
        logger_warning.assert_not_called()


class TestInvalidSystemSettings:
    """Entries of the installed ``settings.json`` that fail validation."""

    def test_invalid_entry_is_left_out_and_the_rest_is_used(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_settings: Dict[str, Any],
        fake_popen: MagicMock,
    ) -> None:
        """A bad remote or hand edit cannot inject a wrongly typed value."""
        damaged = {**shipped_settings, "output_directory_name": 5}
        system_file.write_text(json.dumps(damaged), encoding="utf-8")

        merged = manager.load_settings(force_reload=True)

        assert "output_directory_name" not in merged
        assert (
            merged["use_canonical_formats"] == shipped_settings["use_canonical_formats"]
        )
        fake_popen.assert_not_called()

    def test_system_file_that_is_not_an_object_falls_back_to_the_shipped_file(
        self,
        manager: SettingsManager,
        system_file: Path,
        shipped_settings: Dict[str, Any],
    ) -> None:
        """A JSON list in place of the settings is as unusable as broken JSON."""
        system_file.write_text("[1, 2]", encoding="utf-8")

        assert manager.load_settings(force_reload=True) == shipped_settings
