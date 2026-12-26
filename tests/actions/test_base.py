"""Tests for the behaviour shared by the single and batch conversion actions."""

import dataclasses
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile.actions import BaseAction
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import Gtk
from simplyconvertfile.utils.usage_tracker import UsageTracker
from simplyconvertfile.utils.validation import FileValidator

AWKWARD_FILE_NAMES = [
    "plain.xyz",
    "my holiday photo.xyz",
    "it's here.xyz",
    "report (final) [2].xyz",
    "R&D <draft>.xyz",
    "100% {name} $5.xyz",
    'say "hi".xyz',
    "semi;colon|pipe.xyz",
    "ação ünï 日本語.xyz",
]
JPG_TARGETS = ("BMP", "PNG", "WEBP")


@pytest.fixture
def base_action(context: AppContext) -> BaseAction:
    """Return a bare action; the base class needs no constructor arguments.

    Returns:
        BaseAction: A fresh instance.
    """
    return BaseAction(context)


def test_base_action_exposes_the_shared_notification_service(
    context: AppContext,
) -> None:
    """Subclasses reach the desktop notifications through ``self.notification``."""
    assert BaseAction(context).notification is context.notification


class TestShowError:
    """``_show_error`` picks the dialog from whether details are given."""

    def test_details_open_the_error_dialog(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """Details open the error dialog and its expandable details section."""
        base_action._show_error("Conversion failed", "exit code 1")

        error_dialog_class.assert_called_once_with(
            context, message="Conversion failed", error_details="exit code 1"
        )
        info_dialog_class.assert_not_called()

    @pytest.mark.parametrize("details", [None, ""], ids=["none", "empty-string"])
    def test_missing_details_open_the_info_dialog(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        details: Optional[str],
        context: AppContext,
    ) -> None:
        """No details, or empty ones, open the plain information dialog."""
        base_action._show_error("File not found", details)

        info_dialog_class.assert_called_once_with(context, message="File not found")
        error_dialog_class.assert_not_called()

    def test_details_default_to_none(
        self, base_action: BaseAction, info_dialog_class: MagicMock, context: AppContext
    ) -> None:
        """The details argument is optional."""
        base_action._show_error(message="Only a message")

        info_dialog_class.assert_called_once_with(context, message="Only a message")

    @pytest.mark.parametrize("details", ["exit code 1", None], ids=["error", "info"])
    def test_dialog_is_run_then_destroyed(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        details: Optional[str],
    ) -> None:
        """Whichever dialog is shown is run once and destroyed right after."""
        dialog_class = error_dialog_class if details else info_dialog_class

        base_action._show_error("message", details)

        assert dialog_class.return_value.mock_calls == [call.run(), call.destroy()]

    @pytest.mark.parametrize("file_name", AWKWARD_FILE_NAMES)
    def test_message_is_passed_through_unchanged(
        self,
        base_action: BaseAction,
        info_dialog_class: MagicMock,
        file_name: str,
        context: AppContext,
    ) -> None:
        """Text with braces, percent signs or quotes reaches the dialog as is."""
        message = f"Cannot open {file_name}"

        base_action._show_error(message)

        info_dialog_class.assert_called_once_with(context, message=message)


class TestShowUnexpectedError:
    """``_show_unexpected_error`` shows a standard dialog with the traceback."""

    def test_dialog_has_the_standard_message_and_the_traceback(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """The details hold the error text and the traceback of the exception."""
        try:
            raise ValueError("disk exploded")
        except ValueError as error:
            base_action._show_unexpected_error(error)

        error_dialog_class.assert_called_once()
        keyword_arguments = error_dialog_class.call_args.kwargs
        assert (
            keyword_arguments["message"] == context.text.Errors.UNEXPECTED_ERROR_MESSAGE
        )
        details = keyword_arguments["error_details"]
        assert details.startswith("Error: disk exploded\n\nTraceback:\n")
        assert "Traceback (most recent call last)" in details
        assert "ValueError: disk exploded" in details
        error_dialog_class.return_value.run.assert_called_once_with()
        error_dialog_class.return_value.destroy.assert_called_once_with()

    @pytest.mark.parametrize(
        "message",
        ["", "<b>bold</b> & more", "100% {not a field}", "ação ünï 日本語"],
        ids=["empty", "markup", "format-characters", "unicode"],
    )
    def test_any_error_text_is_reported_verbatim(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        message: str,
    ) -> None:
        """The error text is placed in the details without any interpretation."""
        base_action._show_unexpected_error(RuntimeError(message))

        details = error_dialog_class.call_args.kwargs["error_details"]
        assert details.startswith(f"Error: {message}\n\nTraceback:\n")

    def test_error_and_traceback_are_logged(
        self,
        base_action: BaseAction,
        error_dialog_class: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Both the message and the traceback go to the debug log."""
        logger = MagicMock(name="logger")
        monkeypatch.setattr(base_action, "logger", logger)

        try:
            raise ValueError("disk exploded")
        except ValueError as error:
            base_action._show_unexpected_error(error)

        message_call, traceback_call = logger.error.call_args_list
        assert message_call == call("Unexpected error occurred: {}", "disk exploded")
        assert traceback_call.args[0] == "Traceback:\n{}"
        assert "ValueError: disk exploded" in traceback_call.args[1]


@pytest.mark.parametrize(
    ("file_name", "expected_format"),
    [
        ("photo.jpg", "JPG"),
        ("PHOTO.JPG", "JPG"),
        ("song.Mp3", "MP3"),
        ("archive.tar.bz2", "TAR.BZ2"),
        ("a.b.c.png", "PNG"),
        ("vídeo ünï.mp4", "MP4"),
        ("weird.xyz", "XYZ"),
        ("noextension", ""),
        (".hidden", ""),
    ],
    ids=[
        "lowercase",
        "uppercase",
        "mixed-case",
        "compound-extension",
        "several-dots",
        "unicode-name",
        "unknown-extension",
        "no-extension",
        "dotfile",
    ],
)
def test_get_file_format_maps_the_extension_to_a_format(
    base_action: BaseAction, file_name: str, expected_format: str
) -> None:
    """The format comes from the extension, handling compound ones."""
    assert (
        base_action._get_file_format(Path("/some/dir") / file_name) == expected_format
    )


class TestValidateSingleFile:
    """``_validate_single_file`` reports problems with a dialog."""

    def test_valid_file_passes_without_a_dialog(
        self,
        base_action: BaseAction,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
    ) -> None:
        """A supported file that exists is accepted silently."""
        photo = make_files(tmp_path, "photo.jpg")[0]

        assert base_action._validate_single_file(photo) is True

        error_dialog_class.assert_not_called()
        info_dialog_class.assert_not_called()

    def test_missing_file_shows_the_not_found_message(
        self,
        base_action: BaseAction,
        tmp_path: Path,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """A file that does not exist is reported with its path."""
        missing = tmp_path / "missing.jpg"

        assert base_action._validate_single_file(missing) is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(path=missing),
        )
        info_dialog_class.return_value.run.assert_called_once_with()
        info_dialog_class.return_value.destroy.assert_called_once_with()

    def test_directory_shows_the_invalid_file_message(
        self,
        base_action: BaseAction,
        tmp_path: Path,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """A directory is rejected even when its name looks like a file."""
        folder = tmp_path / "folder.jpg"
        folder.mkdir()

        assert base_action._validate_single_file(folder) is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Validation.INVALID_FILE_MESSAGE.format(path=folder),
        )

    def test_file_without_extension_shows_the_missing_extension_message(
        self,
        base_action: BaseAction,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """Without an extension the format cannot be known."""
        readme = make_files(tmp_path, "README")[0]

        assert base_action._validate_single_file(readme) is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Validation.MISSING_EXTENSION_MESSAGE.format(
                path=readme
            ),
        )

    def test_unsupported_format_shows_the_unsupported_message(
        self,
        base_action: BaseAction,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """An extension that no format group knows is reported."""
        unknown = make_files(tmp_path, "data.xyz")[0]

        assert base_action._validate_single_file(unknown) is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Validation.UNSUPPORTED_FORMAT_ERROR_MESSAGE.format(
                extension="XYZ"
            ),
        )

    @pytest.mark.parametrize("error_message", [None, ""], ids=["none", "empty"])
    def test_invalid_without_message_returns_false_silently(
        self,
        base_action: BaseAction,
        monkeypatch: pytest.MonkeyPatch,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        error_message: Optional[str],
    ) -> None:
        """No dialog is shown when the validator gives nothing to display."""
        validator = MagicMock(return_value=(False, error_message))
        monkeypatch.setattr(FileValidator, "validate_single_file", validator)

        assert base_action._validate_single_file(Path("anything.jpg")) is False

        error_dialog_class.assert_not_called()
        info_dialog_class.assert_not_called()

    def test_valid_result_of_the_validator_is_returned(
        self,
        base_action: BaseAction,
        monkeypatch: pytest.MonkeyPatch,
        info_dialog_class: MagicMock,
    ) -> None:
        """The path is handed to the shared validator and its verdict is kept."""
        validator = MagicMock(return_value=(True, None))
        monkeypatch.setattr(FileValidator, "validate_single_file", validator)
        file_path = Path("anything.jpg")

        assert base_action._validate_single_file(file_path) is True

        validator.assert_called_once_with(file_path)
        info_dialog_class.assert_not_called()


class TestNoConversionOptionsError:
    """``_show_no_conversion_options_error`` names the format and the file."""

    @pytest.mark.parametrize("file_name", AWKWARD_FILE_NAMES)
    def test_message_has_the_extension_and_the_file_name(
        self,
        base_action: BaseAction,
        info_dialog_class: MagicMock,
        file_name: str,
        context: AppContext,
    ) -> None:
        """The formatted message shows the format and only the file name."""
        file_path = Path("/some/private/dir") / file_name

        base_action._show_no_conversion_options_error(file_path, "XYZ")

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Conversion.NO_CONVERSION_OPTIONS_MESSAGE.format(
                extension="XYZ", filename=file_name
            ),
        )
        message = info_dialog_class.call_args.kwargs["message"]
        assert "XYZ" in message
        assert file_name in message
        assert "/some/private/dir" not in message

    def test_dialog_is_run_and_destroyed(
        self, base_action: BaseAction, info_dialog_class: MagicMock
    ) -> None:
        """The information dialog is shown to the user and then closed."""
        base_action._show_no_conversion_options_error(Path("a.xyz"), "XYZ")

        assert info_dialog_class.return_value.mock_calls == [
            call.run(),
            call.destroy(),
        ]


class TestGetAvailableFormats:
    """``_get_available_formats`` lists the targets of a source format."""

    def test_returns_the_sorted_targets_of_the_format(
        self, base_action: BaseAction, context: AppContext
    ) -> None:
        """MP4 can become other videos and audio, but not itself."""
        formats = base_action._get_available_formats("MP4")

        assert isinstance(formats, tuple)
        assert formats == context.validator.get_available_formats("MP4")
        assert list(formats) == sorted(formats)
        assert {"AVI", "MKV", "MP3", "GIF"} <= set(formats)
        assert "MP4" not in formats

    @pytest.mark.parametrize("source_format", ["XYZ", ""], ids=["unknown", "empty"])
    def test_unknown_or_empty_format_has_no_targets(
        self, base_action: BaseAction, source_format: str
    ) -> None:
        """Nothing can be produced from an unrecognised source format."""
        assert base_action._get_available_formats(source_format) == ()


class TestSelectFormat:
    """``_select_format`` chooses a default and asks the user for a format."""

    @pytest.mark.parametrize(
        ("source_format", "available_formats"),
        [("", ("PNG",)), (None, ("PNG",)), ("JPG", ()), ("", ())],
        ids=["empty-source", "source-is-none", "no-formats", "nothing"],
    )
    def test_nothing_to_choose_returns_none_without_a_dialog(
        self,
        base_action: BaseAction,
        select_dialog_class: MagicMock,
        usage_tracker_mock: MagicMock,
        source_format: Optional[str],
        available_formats: Tuple[str, ...],
    ) -> None:
        """Without a source format or targets no dialog is built."""
        result = base_action._select_format(source_format, available_formats)

        assert result is None
        select_dialog_class.assert_not_called()
        usage_tracker_mock.get_most_used_format.assert_not_called()
        usage_tracker_mock.record_conversion.assert_not_called()

    @pytest.mark.parametrize(
        ("most_used", "available_formats", "expected_default"),
        [
            ("WEBP", JPG_TARGETS, "WEBP"),
            ("BMP", JPG_TARGETS, "BMP"),
            ("PNG", JPG_TARGETS, "PNG"),
            ("GIF", JPG_TARGETS, "PNG"),
            (None, JPG_TARGETS, "PNG"),
            ("", JPG_TARGETS, "PNG"),
            ("GIF", ("BMP", "TIFF"), "BMP"),
        ],
        ids=[
            "most-used-wins",
            "most-used-is-not-the-config-default",
            "most-used-equals-the-config-default",
            "most-used-unavailable-uses-config-default",
            "no-history-uses-config-default",
            "empty-history-uses-config-default",
            "nothing-preferred-is-available-uses-first",
        ],
    )
    def test_usage_history_picks_the_default_choice(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        usage_tracker_mock: MagicMock,
        most_used: Optional[str],
        available_formats: Tuple[str, ...],
        expected_default: str,
    ) -> None:
        """With the setting on, the most used available format is preselected."""
        override_settings(preselect_format_by_usage=True)
        usage_tracker_mock.get_most_used_format.return_value = most_used

        base_action._select_format("JPG", available_formats)

        usage_tracker_mock.get_most_used_format.assert_called_once_with("JPG")
        assert select_dialog_class.call_args.kwargs["default_choice"] == (
            expected_default
        )

    @pytest.mark.parametrize(
        ("available_formats", "expected_default"),
        [(JPG_TARGETS, "PNG"), (("BMP", "TIFF"), "BMP")],
        ids=["config-default-available", "config-default-unavailable"],
    )
    def test_setting_off_ignores_the_usage_history(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        usage_tracker_mock: MagicMock,
        available_formats: Tuple[str, ...],
        expected_default: str,
    ) -> None:
        """With the setting off the configured default is used and history ignored."""
        override_settings(preselect_format_by_usage=False)
        usage_tracker_mock.get_most_used_format.return_value = "WEBP"

        base_action._select_format("JPG", available_formats)

        usage_tracker_mock.get_most_used_format.assert_not_called()
        assert select_dialog_class.call_args.kwargs["default_choice"] == (
            expected_default
        )

    @pytest.mark.parametrize(
        ("source_format", "available_formats", "expected_default"),
        [
            ("MP4", ("AVI", "MKV", "MOV"), "MKV"),
            ("MP4", ("AVI", "MOV"), "AVI"),
            ("XYZ", ("AAA", "BBB"), "AAA"),
        ],
        ids=[
            "configured-default",
            "configured-default-unavailable",
            "format-without-group-has-no-default",
        ],
    )
    def test_configured_default_falls_back_to_the_first_available_format(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        source_format: str,
        available_formats: Tuple[str, ...],
        expected_default: str,
    ) -> None:
        """The first available format is used when the configured one is missing."""
        override_settings(preselect_format_by_usage=False)

        base_action._select_format(source_format, available_formats)

        assert select_dialog_class.call_args.kwargs["default_choice"] == (
            expected_default
        )

    def test_dialog_is_built_with_label_choices_default_and_button(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """The dropdown dialog gets the translated label and the Start button."""
        override_settings(preselect_format_by_usage=False)

        base_action._select_format("JPG", JPG_TARGETS)

        select_dialog_class.assert_called_once_with(
            context,
            label=context.text.UI.FORMAT_SELECTION_LABEL,
            choices=JPG_TARGETS,
            default_choice="PNG",
            ok_button_label=context.text.UI.START_BUTTON_LABEL,
        )
        assert select_dialog_class.call_args.kwargs["choices"] is JPG_TARGETS

    @pytest.mark.parametrize("preselect", [True, False], ids=["tracking-on", "off"])
    def test_ok_returns_the_selected_format(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        choose_format: Callable[[Optional[str]], MagicMock],
        usage_tracker_mock: MagicMock,
        preselect: bool,
    ) -> None:
        """The OK answer returns the entry picked in the dropdown."""
        override_settings(preselect_format_by_usage=preselect)
        dialog = choose_format("WEBP")

        result = base_action._select_format("JPG", JPG_TARGETS)

        assert result == "WEBP"
        dialog.get_selected.assert_called_once_with()
        dialog.destroy.assert_called_once_with()
        if preselect:
            usage_tracker_mock.record_conversion.assert_called_once_with("JPG", "WEBP")
        else:
            usage_tracker_mock.record_conversion.assert_not_called()

    @pytest.mark.parametrize("preselect", [True, False], ids=["tracking-on", "off"])
    def test_cancel_returns_none_and_records_nothing(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        choose_format: Callable[[Optional[str]], MagicMock],
        usage_tracker_mock: MagicMock,
        preselect: bool,
    ) -> None:
        """Cancelling reads no selection, records nothing and still closes."""
        override_settings(preselect_format_by_usage=preselect)
        dialog = choose_format(None)

        result = base_action._select_format("JPG", JPG_TARGETS)

        assert result is None
        dialog.get_selected.assert_not_called()
        dialog.destroy.assert_called_once_with()
        usage_tracker_mock.record_conversion.assert_not_called()

    @pytest.mark.parametrize(
        "response",
        [
            Gtk.ResponseType.CANCEL,
            Gtk.ResponseType.DELETE_EVENT,
            Gtk.ResponseType.NONE,
            Gtk.ResponseType.CLOSE,
            None,
        ],
        ids=["cancel", "window-closed", "none", "close", "no-response"],
    )
    def test_any_answer_other_than_ok_cancels(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        usage_tracker_mock: MagicMock,
        response: Optional[int],
    ) -> None:
        """Closing the window or any non-OK answer counts as a cancellation."""
        override_settings(preselect_format_by_usage=True)
        dialog = select_dialog_class.return_value
        dialog.run.return_value = response
        dialog.get_selected.return_value = "PNG"

        assert base_action._select_format("JPG", JPG_TARGETS) is None

        dialog.get_selected.assert_not_called()
        dialog.destroy.assert_called_once_with()
        usage_tracker_mock.record_conversion.assert_not_called()

    @pytest.mark.parametrize("selection", [None, ""], ids=["none", "empty"])
    def test_ok_without_a_selection_records_nothing(
        self,
        base_action: BaseAction,
        override_settings: Callable[..., Dict[str, Any]],
        select_dialog_class: MagicMock,
        usage_tracker_mock: MagicMock,
        selection: Optional[str],
    ) -> None:
        """An empty dropdown answer is not a choice and is not remembered."""
        override_settings(preselect_format_by_usage=True)
        dialog = select_dialog_class.return_value
        dialog.get_selected.return_value = selection

        result = base_action._select_format("JPG", JPG_TARGETS)

        assert not result
        dialog.destroy.assert_called_once_with()
        usage_tracker_mock.record_conversion.assert_not_called()

    def test_real_usage_history_drives_the_preselection_and_is_recorded(
        self,
        override_settings: Callable[..., Dict[str, Any]],
        choose_format: Callable[[Optional[str]], MagicMock],
        select_dialog_class: MagicMock,
        isolated_home: Path,
        context: AppContext,
    ) -> None:
        """A real tracker preselects the favourite and persists the new choice."""
        override_settings(preselect_format_by_usage=True)
        tracker = UsageTracker(context.logger)
        for target_format in ("WEBP", "WEBP", "PNG"):
            tracker.record_conversion("JPG", target_format)
        choose_format("PNG")
        action = BaseAction(dataclasses.replace(context, usage=tracker))

        result = action._select_format("JPG", JPG_TARGETS)

        assert result == "PNG"
        assert select_dialog_class.call_args.kwargs["default_choice"] == "WEBP"
        usage_file = (
            isolated_home / ".config" / "simplyconvertfile" / "usage_stats.json"
        )
        assert json.loads(usage_file.read_text()) == {"JPG": {"WEBP": 2, "PNG": 2}}
