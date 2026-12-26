"""Tests for the desktop notification service in ``ui/notifications.py``."""

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import MagicMock

import pytest

from simplyconvertfile import ui
from simplyconvertfile.config import settings as settings_module
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui.notifications import NotificationService

DEFAULT_ICON = "/icons/default-notification.png"

NOTIFICATION_KEYS = (
    "on_start",
    "on_success",
    "on_failure",
    "on_cancel",
    "on_batch_start",
    "on_batch_finish",
    "on_batch_cancel",
    "on_batch_step_start",
    "on_batch_step_success",
    "on_batch_step_failure",
    "on_missing_dependency",
    "on_settings_corrupted",
)

NOTIFY_CASES = [
    pytest.param(
        "notify_missing_dependency",
        ("ffmpeg",),
        "on_missing_dependency",
        "Missing Conversion Tool",
        "Required tool 'ffmpeg' is not installed.",
        id="missing-dependency",
    ),
    pytest.param(
        "notify_cancelled_conversion",
        ("PNG",),
        "on_cancel",
        "Conversion Cancelled",
        "File conversion to PNG was cancelled",
        id="single-cancelled",
    ),
    pytest.param(
        "notify_cancelled_conversion",
        ("PNG", 3, 5, True),
        "on_batch_cancel",
        "Batch Conversion Cancelled",
        "Conversion cancelled after processing 3 of 5 files to PNG",
        id="batch-cancelled",
    ),
    pytest.param(
        "notify_conversion_started",
        ("photo.jpg", "PNG"),
        "on_start",
        "Conversion Started",
        "Conversion started for photo.jpg to PNG",
        id="conversion-started",
    ),
    pytest.param(
        "notify_conversion_success",
        ("photo.jpg", "PNG"),
        "on_success",
        "Conversion Complete",
        "Successfully converted photo.jpg to PNG",
        id="conversion-success",
    ),
    pytest.param(
        "notify_conversion_failure",
        ("photo.jpg", "PNG"),
        "on_failure",
        "Conversion Failed",
        "Failed to convert photo.jpg to PNG",
        id="conversion-failure",
    ),
    pytest.param(
        "notify_batch_finished",
        ("PNG", 5, 5),
        "on_batch_finish",
        "Batch Conversion Complete",
        "Successfully converted 5 of 5 files to PNG",
        id="batch-finished-all-converted",
    ),
    pytest.param(
        "notify_batch_finished",
        ("PNG", 3, 5),
        "on_batch_finish",
        "Batch Conversion Failed",
        "Failed to convert 2 of 5 files to PNG",
        id="batch-finished-with-failures",
    ),
    pytest.param(
        "notify_batch_started",
        ("PNG", 10),
        "on_batch_start",
        "Batch Conversion Started",
        "Batch conversion of 10 files to PNG has started",
        id="batch-started",
    ),
    pytest.param(
        "notify_batch_step_start",
        ("photo.jpg", "PNG"),
        "on_batch_step_start",
        "Batch Step Conversion Started",
        "Converting photo.jpg to PNG",
        id="batch-step-started",
    ),
    pytest.param(
        "notify_batch_step_success",
        ("photo.jpg", "PNG"),
        "on_batch_step_success",
        "Conversion Complete",
        "Successfully converted photo.jpg to PNG",
        id="batch-step-success",
    ),
    pytest.param(
        "notify_batch_step_failure",
        ("photo.jpg", "PNG"),
        "on_batch_step_failure",
        "Conversion Failed",
        "Failed to convert photo.jpg to PNG",
        id="batch-step-failure",
    ),
    pytest.param(
        "notify_corrupted_user_settings",
        (),
        "on_settings_corrupted",
        "Settings Error",
        "User settings file is corrupted\n"
        "(~/.config/simplyconvertfile/user_settings.json)\n"
        "Using default settings instead.",
        id="corrupted-user-settings",
    ),
]

AWKWARD_FILE_NAMES = [
    pytest.param("R&D plan.pdf", id="ampersand"),
    pytest.param("it's mine.png", id="apostrophe"),
    pytest.param("report (final) [2].docx", id="parentheses-and-brackets"),
    pytest.param("100% done.txt", id="percent"),
    pytest.param("$5 budget.csv", id="dollar"),
    pytest.param('say "hi".json', id="double-quotes"),
    pytest.param("ação – música.mp3", id="unicode"),
    pytest.param("braces{0}{name}.txt", id="braces"),
    pytest.param("semi;colon|pipe.txt", id="semicolon-and-pipe"),
]


def use_settings(service: NotificationService, settings: Dict[str, Any]) -> None:
    """Replace the notification settings the service reads.

    Args:
        service: Service to change.
        settings: Settings dictionary to put in effect.
    """
    service.settings = settings


def all_keys_with(value: bool) -> Dict[str, bool]:
    """Build settings that give every notification key the same value.

    Args:
        value: Value for every key.

    Returns:
        Dict[str, bool]: Mapping from each key to ``value``.
    """
    return {key: value for key in NOTIFICATION_KEYS}


@pytest.fixture
def popen_mock(
    monkeypatch: pytest.MonkeyPatch, service: NotificationService
) -> MagicMock:
    """Replace ``subprocess.Popen`` so no notification process can start.

    Args:
        monkeypatch: Pytest fixture used to patch ``subprocess``.
        service: Requested so the service is built first: its constructor looks
            up the desktop theme with a subprocess that must not be counted.

    Returns:
        MagicMock: The replacement ``Popen``.
    """
    mock = MagicMock(name="Popen")
    monkeypatch.setattr(subprocess, "Popen", mock)
    return mock


@pytest.fixture
def service(context: AppContext) -> NotificationService:
    """Return a new notification service wired to the shared application services.

    Args:
        context: Application services.

    Returns:
        NotificationService: A service that reads the shipped notification settings.
    """
    return NotificationService(context.settings, context.logger, context.text)


@pytest.fixture
def enabled_service(service: NotificationService) -> NotificationService:
    """Enable notifications and give the service a known default icon.

    Args:
        service: The service under test.

    Returns:
        NotificationService: The same service, enabled.
    """
    use_settings(service, {"enabled": True})
    service._icon = DEFAULT_ICON
    return service


def sent_command(popen_mock: MagicMock) -> List[str]:
    """Return the command line of the only process that was started.

    Args:
        popen_mock: The replacement ``Popen``.

    Returns:
        List[str]: The ``notify-send`` command line.
    """
    popen_mock.assert_called_once()
    return popen_mock.call_args.args[0]


@pytest.mark.usefixtures("real_send_notification", "enabled_service")
class TestSendNotification:
    """Building and starting the ``notify-send`` process."""

    def test_command_line_has_the_documented_shape(
        self, popen_mock: MagicMock, service: NotificationService, context: AppContext
    ) -> None:
        """Icon, urgency and app name options precede the title and message."""
        service.send_notification("The title", "The message")

        popen_mock.assert_called_once_with(
            [
                "notify-send",
                f"--icon={DEFAULT_ICON}",
                "--urgency=normal",
                f"--app-name={context.text.UI.APPLICATION_TITLE}",
                "The title",
                "The message",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def test_application_title_comes_from_the_text_catalogue(
        self,
        popen_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
        context: AppContext,
    ) -> None:
        """The app name is read from the translated title, not hard-coded."""
        monkeypatch.setattr(context.text.UI, "APPLICATION_TITLE", "Titre traduit")

        service.send_notification("T", "M")

        assert "--app-name=Titre traduit" in sent_command(popen_mock)

    @pytest.mark.parametrize("urgency", ["low", "normal", "critical"])
    def test_urgency_is_passed_through(
        self, popen_mock: MagicMock, urgency: str, service: NotificationService
    ) -> None:
        """The requested urgency level appears in the command."""
        service.send_notification("T", "M", urgency)

        assert f"--urgency={urgency}" in sent_command(popen_mock)

    def test_custom_icon_replaces_the_default(
        self, popen_mock: MagicMock, service: NotificationService
    ) -> None:
        """An explicit icon is used instead of the service default."""
        service.send_notification("T", "M", icon="/custom/icon.png")

        command = sent_command(popen_mock)
        assert "--icon=/custom/icon.png" in command
        assert f"--icon={DEFAULT_ICON}" not in command

    @pytest.mark.parametrize("empty_icon", ["", None], ids=["empty", "none"])
    def test_empty_icon_falls_back_to_the_default(
        self, popen_mock: MagicMock, empty_icon: Any, service: NotificationService
    ) -> None:
        """An empty icon argument means 'use the default icon'."""
        service.send_notification("T", "M", icon=empty_icon)

        assert f"--icon={DEFAULT_ICON}" in sent_command(popen_mock)

    def test_title_and_message_are_separate_unmodified_arguments(
        self, popen_mock: MagicMock, service: NotificationService
    ) -> None:
        """Special characters are not escaped or split: no shell is involved."""
        title = 'Tom & Jerry\'s "report"'
        message = "line one\nline two with $HOME, 100%, <b>tags</b> and {braces}"

        service.send_notification(title, message)

        command = sent_command(popen_mock)
        assert command[-2:] == [title, message]
        assert popen_mock.call_args.kwargs.get("shell") is None

    @pytest.mark.parametrize(
        "disabled", [False, 0, None], ids=["false", "zero", "none"]
    )
    def test_master_switch_off_sends_nothing(
        self,
        popen_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        disabled: Any,
        service: NotificationService,
    ) -> None:
        """A falsy ``enabled`` setting stops every notification."""
        use_settings(service, {"enabled": disabled})

        service.send_notification("T", "M")

        popen_mock.assert_not_called()

    def test_missing_master_switch_defaults_to_enabled(
        self,
        popen_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
    ) -> None:
        """Settings without an ``enabled`` key still notify."""
        use_settings(service, {})

        service.send_notification("T", "M")

        popen_mock.assert_called_once()

    @pytest.mark.parametrize(
        "failure",
        [
            pytest.param(FileNotFoundError("notify-send"), id="not-installed"),
            pytest.param(subprocess.SubprocessError("failed"), id="subprocess-error"),
            pytest.param(subprocess.CalledProcessError(1, "notify-send"), id="called"),
            pytest.param(
                subprocess.TimeoutExpired("notify-send", 1), id="timeout-expired"
            ),
        ],
    )
    def test_failures_to_start_the_tool_are_suppressed(
        self, popen_mock: MagicMock, failure: Exception, service: NotificationService
    ) -> None:
        """A missing or failing ``notify-send`` never raises."""
        popen_mock.side_effect = failure

        assert service.send_notification("T", "M") is None

        popen_mock.assert_called_once()

    @pytest.mark.parametrize(
        "failure",
        [
            pytest.param(PermissionError("not executable"), id="permission-denied"),
            pytest.param(OSError(7, "Argument list too long"), id="argument-list"),
        ],
    )
    def test_other_os_errors_do_not_break_the_caller(
        self, popen_mock: MagicMock, failure: OSError, service: NotificationService
    ) -> None:
        """Notifications are best effort: no spawn failure may abort a conversion."""
        popen_mock.side_effect = failure

        service.send_notification("T", "M")

    def test_process_is_not_waited_for(
        self, popen_mock: MagicMock, service: NotificationService
    ) -> None:
        """The notification is fire and forget."""
        service.send_notification("T", "M")

        popen_mock.return_value.wait.assert_not_called()
        popen_mock.return_value.communicate.assert_not_called()


@pytest.mark.usefixtures("real_send_notification")
class TestSettingsAndSenderTogether:
    """The master switch and the per-event switches combine."""

    @pytest.mark.parametrize(
        ("settings", "expect_sent"),
        [
            pytest.param({"enabled": True, "on_success": True}, True, id="both-on"),
            pytest.param({"enabled": True}, True, id="event-key-missing"),
            pytest.param({"enabled": True, "on_success": False}, False, id="event-off"),
            pytest.param(
                {"enabled": False, "on_success": True}, False, id="master-off"
            ),
            pytest.param({"enabled": False, "on_success": False}, False, id="both-off"),
        ],
    )
    def test_notification_needs_master_and_event_switch(
        self,
        popen_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        settings: Dict[str, bool],
        expect_sent: bool,
        service: NotificationService,
    ) -> None:
        """Only when neither switch is off does ``notify-send`` start."""
        use_settings(service, settings)
        service._icon = DEFAULT_ICON

        service.notify_conversion_success("photo.jpg", "PNG")

        assert popen_mock.called is expect_sent
        if expect_sent:
            assert sent_command(popen_mock)[-2:] == [
                "Conversion Complete",
                "Successfully converted photo.jpg to PNG",
            ]


class TestNotifyMethods:
    """Each ``notify_*`` method: its own switch, title and message."""

    @pytest.mark.parametrize(
        ("method_name", "arguments", "setting_key", "title", "message"), NOTIFY_CASES
    )
    def test_sends_the_expected_title_and_message(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        method_name: str,
        arguments: Tuple[Any, ...],
        setting_key: str,
        title: str,
        message: str,
        service: NotificationService,
    ) -> None:
        """The title and message are filled in and sent with normal urgency."""
        use_settings(service, all_keys_with(True))

        getattr(service, method_name)(*arguments)

        send_notification_mock.assert_called_once_with(title, message, "normal")

    @pytest.mark.parametrize(
        ("method_name", "arguments", "setting_key", "title", "message"), NOTIFY_CASES
    )
    def test_is_skipped_when_its_own_setting_is_off(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        method_name: str,
        arguments: Tuple[Any, ...],
        setting_key: str,
        title: str,
        message: str,
        service: NotificationService,
    ) -> None:
        """Turning off one key silences exactly that notification."""
        use_settings(service, {**all_keys_with(True), setting_key: False})

        getattr(service, method_name)(*arguments)

        send_notification_mock.assert_not_called()

    @pytest.mark.parametrize(
        ("method_name", "arguments", "setting_key", "title", "message"), NOTIFY_CASES
    )
    def test_ignores_the_settings_of_other_events(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        method_name: str,
        arguments: Tuple[Any, ...],
        setting_key: str,
        title: str,
        message: str,
        service: NotificationService,
    ) -> None:
        """With every other key off, the method still follows its own key."""
        use_settings(service, {**all_keys_with(False), setting_key: True})

        getattr(service, method_name)(*arguments)

        send_notification_mock.assert_called_once_with(title, message, "normal")

    @pytest.mark.parametrize(
        ("method_name", "arguments", "setting_key", "title", "message"), NOTIFY_CASES
    )
    def test_defaults_to_enabled_when_the_key_is_missing(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        method_name: str,
        arguments: Tuple[Any, ...],
        setting_key: str,
        title: str,
        message: str,
        service: NotificationService,
    ) -> None:
        """A user settings file without the key does not silence the event."""
        use_settings(service, {})

        getattr(service, method_name)(*arguments)

        send_notification_mock.assert_called_once_with(title, message, "normal")

    def test_cases_cover_every_setting_key(self) -> None:
        """The table above exercises each documented setting at least once."""
        covered_keys = {case.values[2] for case in NOTIFY_CASES}

        assert covered_keys == set(NOTIFICATION_KEYS)

    def test_cases_cover_every_public_notify_method(self) -> None:
        """A new ``notify_*`` method must get a row in the table above."""
        public_methods = {
            name for name in vars(NotificationService) if name.startswith("notify_")
        }
        covered_methods = {case.values[0] for case in NOTIFY_CASES}

        assert covered_methods == public_methods

    @pytest.mark.parametrize("file_name", AWKWARD_FILE_NAMES)
    @pytest.mark.parametrize(
        "method_name",
        [
            "notify_conversion_started",
            "notify_conversion_success",
            "notify_conversion_failure",
            "notify_batch_step_start",
            "notify_batch_step_success",
            "notify_batch_step_failure",
        ],
    )
    def test_file_names_appear_verbatim_in_the_message(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        method_name: str,
        file_name: str,
        service: NotificationService,
    ) -> None:
        """Odd characters in a file name never break the message template."""
        use_settings(service, all_keys_with(True))

        getattr(service, method_name)(file_name, "PNG")

        sent_message = send_notification_mock.call_args.args[1]
        assert file_name in sent_message
        assert sent_message.endswith(" to PNG")


class TestCancelledConversion:
    """Single versus batch cancellation."""

    def test_single_cancellation_ignores_the_batch_counters(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
    ) -> None:
        """Counts given without ``is_batch`` do not turn it into a batch message."""
        use_settings(service, all_keys_with(True))

        service.notify_cancelled_conversion("MP3", 3, 5)

        send_notification_mock.assert_called_once_with(
            "Conversion Cancelled", "File conversion to MP3 was cancelled", "normal"
        )

    @pytest.mark.parametrize(
        ("settings", "is_batch", "expect_sent"),
        [
            pytest.param({"on_cancel": False}, False, False, id="single-switch-off"),
            pytest.param({"on_cancel": False}, True, True, id="batch-ignores-single"),
            pytest.param(
                {"on_batch_cancel": False}, True, False, id="batch-switch-off"
            ),
            pytest.param(
                {"on_batch_cancel": False}, False, True, id="single-ignores-batch"
            ),
        ],
    )
    def test_each_kind_uses_its_own_switch(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        settings: Dict[str, bool],
        is_batch: bool,
        expect_sent: bool,
        service: NotificationService,
    ) -> None:
        """``on_cancel`` governs single files and ``on_batch_cancel`` batches."""
        use_settings(service, settings)

        service.notify_cancelled_conversion("MP3", 1, 4, is_batch)

        assert send_notification_mock.called is expect_sent

    def test_batch_message_reports_progress_and_format(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
    ) -> None:
        """The batch text names completed, total and target format."""
        use_settings(service, all_keys_with(True))

        service.notify_cancelled_conversion(
            extension="WEBP", completed=0, total=7, is_batch=True
        )

        send_notification_mock.assert_called_once_with(
            "Batch Conversion Cancelled",
            "Conversion cancelled after processing 0 of 7 files to WEBP",
            "normal",
        )


class TestBatchFinished:
    """Success and failure summaries of a batch."""

    @pytest.mark.parametrize(
        ("completed", "total", "title", "message"),
        [
            pytest.param(
                4,
                4,
                "Batch Conversion Complete",
                "Successfully converted 4 of 4 files to PNG",
                id="all-converted",
            ),
            pytest.param(
                1,
                1,
                "Batch Conversion Complete",
                "Successfully converted 1 of 1 files to PNG",
                id="single-file-batch",
            ),
            pytest.param(
                0,
                0,
                "Batch Conversion Complete",
                "Successfully converted 0 of 0 files to PNG",
                id="empty-batch",
            ),
            pytest.param(
                3,
                4,
                "Batch Conversion Failed",
                "Failed to convert 1 of 4 files to PNG",
                id="one-failure",
            ),
            pytest.param(
                0,
                4,
                "Batch Conversion Failed",
                "Failed to convert 4 of 4 files to PNG",
                id="nothing-converted",
            ),
        ],
    )
    def test_summary_depends_on_how_many_files_failed(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        completed: int,
        total: int,
        title: str,
        message: str,
        service: NotificationService,
    ) -> None:
        """No failures give the success text, any failure gives the failure text."""
        use_settings(service, all_keys_with(True))

        service.notify_batch_finished("PNG", completed, total)

        send_notification_mock.assert_called_once_with(title, message, "normal")

    @pytest.mark.parametrize(("completed", "total"), [(5, 5), (2, 5)])
    def test_both_outcomes_use_the_batch_finish_switch(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        completed: int,
        total: int,
        service: NotificationService,
    ) -> None:
        """One switch silences the summary whether it reports success or failure."""
        use_settings(service, {**all_keys_with(True), "on_batch_finish": False})

        service.notify_batch_finished("PNG", completed, total)

        send_notification_mock.assert_not_called()


class TestDefaults:
    """Optional arguments and class-level state."""

    def test_conversion_started_without_arguments_leaves_blanks(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
    ) -> None:
        """Both optional placeholders are replaced by empty text."""
        use_settings(service, all_keys_with(True))

        service.notify_conversion_started()

        send_notification_mock.assert_called_once_with(
            "Conversion Started", "Conversion started for  to ", "normal"
        )

    def test_batch_started_defaults_to_zero_files(
        self,
        send_notification_mock: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        service: NotificationService,
    ) -> None:
        """Without a total the message reports zero files."""
        use_settings(service, all_keys_with(True))

        service.notify_batch_started("PNG")

        send_notification_mock.assert_called_once_with(
            "Batch Conversion Started",
            "Batch conversion of 0 files to PNG has started",
            "normal",
        )

    def test_context_holds_a_notification_service(self, context: AppContext) -> None:
        """The application context carries an instance of the service class."""
        assert type(context.notification) is NotificationService

    def test_ui_package_exports_the_service_class(self) -> None:
        """Importing from ``simplyconvertfile.ui`` gives the service class."""
        assert ui.NotificationService is NotificationService

    def test_settings_is_a_dictionary(self, service: NotificationService) -> None:
        """The settings captured at construction time are a plain mapping."""
        assert isinstance(service.settings, dict)

    def test_default_icon_is_a_bundled_notification_icon(
        self, service: NotificationService
    ) -> None:
        """The service picks one of the shipped icons, not the fallback."""
        default_icon = Path(service._icon)

        assert default_icon.name in {"icon_dark.png", "icon_light.png"}
        assert default_icon.is_file()


class TestShippedSettings:
    """The settings file shipped with the application."""

    @pytest.fixture
    def shipped_notifications(self) -> Dict[str, Any]:
        """Load the ``notifications`` section of the packaged ``settings.json``.

        Returns:
            Dict[str, Any]: The section as stored on disk.
        """
        settings_file = Path(settings_module.__file__).parent / "settings.json"
        return json.loads(settings_file.read_text(encoding="utf-8"))["notifications"]

    def test_every_key_read_by_the_service_is_defined(
        self, shipped_notifications: Dict[str, Any]
    ) -> None:
        """The defaults list the master switch and every per-event key."""
        assert set(shipped_notifications) == {"enabled", *NOTIFICATION_KEYS}

    def test_values_are_booleans(self, shipped_notifications: Dict[str, Any]) -> None:
        """Switches are JSON booleans, never strings."""
        assert all(isinstance(value, bool) for value in shipped_notifications.values())

    def test_notifications_are_enabled_by_default(
        self, shipped_notifications: Dict[str, Any]
    ) -> None:
        """A fresh install shows notifications."""
        assert shipped_notifications["enabled"] is True
