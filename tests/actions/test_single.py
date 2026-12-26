"""Tests for the single file conversion action."""

from pathlib import Path
from typing import Callable, List, Optional
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile.actions import Action, BaseAction
from simplyconvertfile.actions import single as single_module
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter
from simplyconvertfile.utils.validation import FileValidator


@pytest.fixture
def photo(make_files: Callable[..., List[Path]], tmp_path: Path) -> Path:
    """Create a small JPG file.

    Args:
        make_files: Foundation fixture that writes files.
        tmp_path: Per-test directory.

    Returns:
        Path: Path of the new file.
    """
    return make_files(tmp_path / "pictures", "photo.jpg")[0]


@pytest.fixture
def converter() -> MagicMock:
    """Return a converter double whose conversion succeeds.

    Returns:
        MagicMock: Double shaped like ``Converter``.
    """
    double = MagicMock(spec=Converter, name="converter")
    double.convert.return_value = True
    return double


@pytest.fixture
def converter_factory(
    monkeypatch: pytest.MonkeyPatch, converter: MagicMock
) -> MagicMock:
    """Replace the converter factory used by the single-file action.

    Args:
        monkeypatch: Pytest fixture used to patch the module attribute.
        converter: Converter double the factory returns by default.

    Returns:
        MagicMock: Mock standing in for ``ConverterFactory``.
    """
    factory = MagicMock(name="ConverterFactory")
    factory.create_converter.return_value = converter
    monkeypatch.setattr(single_module, "ConverterFactory", factory)
    return factory


def assert_no_dialog_was_built(*dialog_classes: MagicMock) -> None:
    """Assert that none of the given dialog classes was instantiated.

    Args:
        *dialog_classes: Mocks standing in for dialog classes.
    """
    for dialog_class in dialog_classes:
        dialog_class.assert_not_called()


def test_init_stores_the_file_without_validating_it(
    tmp_path: Path, context: AppContext
) -> None:
    """The path is only stored; validation waits for ``run``."""
    missing = tmp_path / "missing.jpg"

    action = Action(context, missing)

    assert action.file == missing
    assert action.last_converter is None
    assert isinstance(action, BaseAction)


class TestRunStopsEarly:
    """``run`` returns False without converting when a step cannot proceed."""

    def test_invalid_file_stops_after_the_validation_dialog(
        self,
        tmp_path: Path,
        converter_factory: MagicMock,
        info_dialog_class: MagicMock,
        select_dialog_class: MagicMock,
        notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """A missing file is reported and nothing else happens."""
        missing = tmp_path / "missing.jpg"

        assert Action(context, missing).run() is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(path=missing),
        )
        select_dialog_class.assert_not_called()
        converter_factory.create_converter.assert_not_called()
        assert notification_mock.mock_calls == []

    def test_format_without_targets_shows_the_no_options_error(
        self,
        photo: Path,
        monkeypatch: pytest.MonkeyPatch,
        converter_factory: MagicMock,
        info_dialog_class: MagicMock,
        select_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """No target formats means an explanatory dialog and no selection."""
        monkeypatch.setattr(
            Action, "_get_available_formats", MagicMock(return_value=())
        )

        assert Action(context, photo).run() is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Conversion.NO_CONVERSION_OPTIONS_MESSAGE.format(
                extension="JPG", filename="photo.jpg"
            ),
        )
        select_dialog_class.assert_not_called()
        converter_factory.create_converter.assert_not_called()

    @pytest.mark.parametrize("detected", [None, ""], ids=["none", "empty-string"])
    def test_undetected_format_is_reported_as_unknown(
        self,
        photo: Path,
        monkeypatch: pytest.MonkeyPatch,
        converter_factory: MagicMock,
        info_dialog_class: MagicMock,
        select_dialog_class: MagicMock,
        detected: Optional[str],
        context: AppContext,
    ) -> None:
        """A file whose format cannot be detected is treated as ``unknown``."""
        monkeypatch.setattr(
            Action, "_get_file_format", MagicMock(return_value=detected)
        )

        assert Action(context, photo).run() is False

        info_dialog_class.assert_called_once_with(
            context,
            message=context.text.Conversion.NO_CONVERSION_OPTIONS_MESSAGE.format(
                extension="unknown", filename="photo.jpg"
            ),
        )
        select_dialog_class.assert_not_called()

    def test_cancelled_selection_stops_before_creating_a_converter(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter_factory: MagicMock,
        notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """Cancelling the format dialog ends the run quietly."""
        choose_format(None)
        action = Action(context, photo)

        assert action.run() is False

        converter_factory.create_converter.assert_not_called()
        assert notification_mock.mock_calls == []
        assert action.last_converter is None

    def test_missing_converter_shows_the_converter_error(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter_factory: MagicMock,
        error_dialog_class: MagicMock,
        notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """When no converter exists the dialog explains the failed combination."""
        choose_format("PNG")
        converter_factory.create_converter.return_value = None
        action = Action(context, photo)

        assert action.run() is False

        error_dialog_class.assert_called_once_with(
            context,
            message=context.text.Conversion.NO_SUITABLE_CONVERTER_MESSAGE,
            error_details=context.text.Conversion.CONVERTER_ERROR_DETAILS_MESSAGE.format(
                source="JPG", target="PNG", file=photo
            ),
        )
        error_dialog_class.return_value.run.assert_called_once_with()
        error_dialog_class.return_value.destroy.assert_called_once_with()
        assert action.last_converter is None
        assert notification_mock.mock_calls == []


class TestRunConverts:
    """``run`` drives the conversion once a format is chosen."""

    def test_the_dialog_offers_the_targets_of_the_detected_format(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter_factory: MagicMock,
        select_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """The dropdown lists the targets of the file's own format."""
        choose_format("PNG")

        Action(context, photo).run()

        choices = select_dialog_class.call_args.kwargs["choices"]
        assert choices == context.validator.get_available_formats("JPG")
        assert "PNG" in choices

    def test_success_notifies_start_converts_then_notifies_success(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter: MagicMock,
        converter_factory: MagicMock,
        notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """The success path notifies around the call to ``convert``."""
        choose_format("PNG")
        notification_mock.attach_mock(converter.convert, "convert")
        action = Action(context, photo)

        assert action.run() is True

        converter_factory.create_converter.assert_called_once_with(
            context, photo, "PNG"
        )
        assert notification_mock.mock_calls == [
            call.notify_conversion_started(file_name="photo.jpg", extension="PNG"),
            call.convert(),
            call.notify_conversion_success(file_name="photo.jpg", extension="PNG"),
        ]
        assert action.last_converter is converter

    def test_failure_notifies_the_start_but_not_the_success(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter: MagicMock,
        converter_factory: MagicMock,
        notification_mock: MagicMock,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """A failed conversion is left to the converter to report."""
        choose_format("PNG")
        converter.convert.return_value = False
        action = Action(context, photo)

        assert action.run() is False

        assert notification_mock.mock_calls == [
            call.notify_conversion_started(file_name="photo.jpg", extension="PNG")
        ]
        assert action.last_converter is converter
        assert_no_dialog_was_built(error_dialog_class, info_dialog_class)

    def test_the_real_factory_builds_a_converter_for_the_chosen_format(
        self,
        photo: Path,
        monkeypatch: pytest.MonkeyPatch,
        choose_format: Callable[[Optional[str]], MagicMock],
        notification_mock: MagicMock,
        context: AppContext,
    ) -> None:
        """With the real factory the action keeps a ready converter."""
        choose_format("PNG")
        monkeypatch.setattr(Converter, "convert", MagicMock(return_value=True))
        action = Action(context, photo)

        assert action.run() is True

        assert isinstance(action.last_converter, Converter)
        assert action.last_converter.file == photo
        assert action.last_converter.format == "PNG"
        assert action.last_converter.target_file == photo.with_name("photo.png")
        notification_mock.notify_conversion_success.assert_called_once_with(
            file_name="photo.jpg", extension="PNG"
        )


class TestRunHandlesExceptions:
    """Exceptions never escape ``run``; only unexpected ones are shown."""

    @pytest.mark.parametrize(
        "message",
        [
            "Operation cancelled by user",
            "CANCELLED",
            "cancel",
            "Conversion canceled",
            "error",
            "Error",
            "ERROR",
        ],
        ids=[
            "sentence-with-cancel",
            "uppercase-cancelled",
            "bare-cancel",
            "american-spelling",
            "exactly-error",
            "capitalised-error",
            "uppercase-error",
        ],
    )
    def test_cancellation_and_bare_error_are_silent(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter: MagicMock,
        converter_factory: MagicMock,
        notification_mock: MagicMock,
        error_dialog_class: MagicMock,
        info_dialog_class: MagicMock,
        message: str,
        context: AppContext,
    ) -> None:
        """Messages meaning a cancellation, or exactly ``error``, stay silent."""
        choose_format("PNG")
        converter.convert.side_effect = RuntimeError(message)
        action = Action(context, photo)

        assert action.run() is False

        assert_no_dialog_was_built(error_dialog_class, info_dialog_class)
        notification_mock.notify_conversion_success.assert_not_called()
        assert action.last_converter is converter

    @pytest.mark.parametrize(
        "message",
        ["boom", "", "error: disk full", " error ", "errors", "terror", "failed"],
        ids=[
            "plain",
            "empty",
            "error-with-detail",
            "padded-error",
            "plural",
            "contains-error",
            "failed",
        ],
    )
    def test_other_exceptions_show_the_unexpected_error_dialog(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter: MagicMock,
        converter_factory: MagicMock,
        error_dialog_class: MagicMock,
        message: str,
        context: AppContext,
    ) -> None:
        """Any other exception is reported with its message and traceback."""
        choose_format("PNG")
        converter.convert.side_effect = RuntimeError(message)

        assert Action(context, photo).run() is False

        error_dialog_class.assert_called_once()
        keyword_arguments = error_dialog_class.call_args.kwargs
        assert (
            keyword_arguments["message"] == context.text.Errors.UNEXPECTED_ERROR_MESSAGE
        )
        assert keyword_arguments["error_details"].startswith(f"Error: {message}\n")
        assert "Traceback" in keyword_arguments["error_details"]
        assert "RuntimeError" in keyword_arguments["error_details"]

    @pytest.mark.parametrize("stage", ["factory", "notification", "validation"])
    def test_exceptions_from_every_stage_are_handled(
        self,
        photo: Path,
        monkeypatch: pytest.MonkeyPatch,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter_factory: MagicMock,
        notification_mock: MagicMock,
        error_dialog_class: MagicMock,
        stage: str,
        context: AppContext,
    ) -> None:
        """A failure in any step is caught and shown, not raised."""
        choose_format("PNG")
        failure = OSError("stage failed")
        if stage == "factory":
            converter_factory.create_converter.side_effect = failure
        elif stage == "notification":
            notification_mock.notify_conversion_started.side_effect = failure
        else:
            monkeypatch.setattr(
                FileValidator, "validate_single_file", MagicMock(side_effect=failure)
            )

        assert Action(context, photo).run() is False

        details = error_dialog_class.call_args.kwargs["error_details"]
        assert details.startswith("Error: stage failed\n")

    def test_exceptions_that_are_not_errors_propagate(
        self,
        photo: Path,
        choose_format: Callable[[Optional[str]], MagicMock],
        converter: MagicMock,
        converter_factory: MagicMock,
        error_dialog_class: MagicMock,
        context: AppContext,
    ) -> None:
        """A keyboard interrupt is not swallowed by the generic handler."""
        choose_format("PNG")
        converter.convert.side_effect = KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            Action(context, photo).run()

        error_dialog_class.assert_not_called()
