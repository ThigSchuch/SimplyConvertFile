"""Tests for the command-line entry point and the file chooser."""

import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, List, Optional
from unittest.mock import MagicMock

import pytest
from gi.repository import Gtk

from simplyconvertfile import __version__
from simplyconvertfile import main as main_module
from simplyconvertfile.config.settings import SettingsManager
from simplyconvertfile.context import AppContext


@pytest.fixture(autouse=True)
def _private_home(isolated_home: Path) -> None:
    """Give every test its own home, since ``main`` creates a settings manager.

    Args:
        isolated_home: Empty per-test home directory.
    """


@pytest.fixture
def created_context(monkeypatch: pytest.MonkeyPatch, context: AppContext) -> MagicMock:
    """Make ``main`` use the shared context and keep the network check away.

    Args:
        monkeypatch: Pytest fixture used to patch the module attributes.
        context: Shared application context.

    Returns:
        MagicMock: The ``create_context`` replacement; it returns ``context``.
    """
    factory = MagicMock(name="create_context", return_value=context)
    monkeypatch.setattr(main_module, "create_context", factory)
    monkeypatch.setattr(
        context.settings, "start_remote_check", MagicMock(name="start_remote_check")
    )
    return factory


@pytest.fixture
def actions(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replace the two conversion actions used by ``main``.

    Args:
        monkeypatch: Pytest fixture used to patch the module attributes.

    Returns:
        SimpleNamespace: ``single`` and ``batch`` mocks standing in for the classes;
            both actions report success.
    """
    single = MagicMock(name="Action")
    batch = MagicMock(name="BatchAction")
    single.return_value.run.return_value = True
    batch.return_value.run.return_value = True
    monkeypatch.setattr(main_module, "Action", single)
    monkeypatch.setattr(main_module, "BatchAction", batch)
    return SimpleNamespace(single=single, batch=batch)


@pytest.fixture
def chooser(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Replace the GTK file chooser dialog and filters used by ``main``.

    The dialog answers Cancel until a test sets ``dialog.run.return_value``.

    Args:
        monkeypatch: Pytest fixture used to patch the module attributes.

    Returns:
        SimpleNamespace: ``dialog``, ``dialog_class`` and the list ``filters`` of
            every filter that was created.
    """
    dialog = MagicMock(name="FileChooserDialog")
    dialog.run.return_value = Gtk.ResponseType.CANCEL
    dialog_class = MagicMock(name="FileChooserDialog class", return_value=dialog)
    filters: List[MagicMock] = []

    def make_filter() -> MagicMock:
        file_filter = MagicMock(name="FileFilter")
        filters.append(file_filter)
        return file_filter

    monkeypatch.setattr(Gtk, "FileChooserDialog", dialog_class)
    monkeypatch.setattr(Gtk, "FileFilter", make_filter)
    return SimpleNamespace(dialog=dialog, dialog_class=dialog_class, filters=filters)


@pytest.fixture
def run_main(
    monkeypatch: pytest.MonkeyPatch, created_context: MagicMock
) -> Callable[..., None]:
    """Return a function that runs ``main`` with the given command line.

    Args:
        monkeypatch: Pytest fixture used to set ``sys.argv``.
        created_context: Makes ``main`` use the shared context.

    Returns:
        Callable[..., None]: Function taking the arguments after the program name.
    """

    def run(*arguments: str) -> None:
        """Run ``main()`` as if started with ``arguments``."""
        monkeypatch.setattr(sys, "argv", ["simplyconvertfile", *arguments])
        main_module.main()

    return run


def exit_code(call: Callable[[], None]) -> Optional[object]:
    """Run a callable that must end the process and return the exit status.

    Args:
        call: Callable expected to raise ``SystemExit``.

    Returns:
        Optional[object]: The code carried by the exception.
    """
    with pytest.raises(SystemExit) as outcome:
        call()
    return outcome.value.code


class TestSupportedExtensions:
    """Extensions offered by the file chooser filter."""

    def test_extensions_are_lowercase_sorted_and_unique(
        self, context: AppContext
    ) -> None:
        """The filter gets a clean list."""
        extensions = main_module._get_supported_extensions(context)

        assert extensions == sorted(set(extensions))
        assert all(
            extension == extension.lower() and not extension.startswith(".")
            for extension in extensions
        )

    def test_extensions_cover_every_configured_format(
        self, context: AppContext
    ) -> None:
        """Nothing the converter knows is hidden from the chooser."""
        expected = {
            name.lower()
            for group in context.formats._format_groups.values()
            for name in group.formats
        }

        assert set(main_module._get_supported_extensions(context)) == expected

    def test_compound_extensions_are_included(self, context: AppContext) -> None:
        """Archives such as ``.tar.bz2`` can be picked."""
        assert "tar.bz2" in main_module._get_supported_extensions(context)

    def test_every_offered_extension_is_accepted_by_the_validator(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """A file picked through the filter is never rejected as unsupported."""
        rejected = []
        for extension in main_module._get_supported_extensions(context):
            picked = make_files(tmp_path, f"sample.{extension}")[0]
            is_valid, _ = context.validator.validate_single_file(picked)
            if not is_valid:
                rejected.append(extension)

        assert rejected == []

    def test_fallback_list_is_used_when_the_configuration_fails(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """A broken configuration still gives a usable filter."""
        monkeypatch.setattr(context.formats, "_format_groups", None)

        extensions = main_module._get_supported_extensions(context)

        assert {"jpg", "png", "mp3", "mp4", "pdf", "tar.gz"} <= set(extensions)
        assert extensions == sorted(extensions)


class TestFileChooser:
    """The dialog shown when no file is given."""

    def test_selected_files_are_returned(
        self, chooser: SimpleNamespace, context: AppContext
    ) -> None:
        """OK returns what the dialog reports."""
        chooser.dialog.run.return_value = Gtk.ResponseType.OK
        chooser.dialog.get_filenames.return_value = ["/data/a.jpg", "/data/b.jpg"]

        assert main_module._open_file_chooser(context) == ["/data/a.jpg", "/data/b.jpg"]

    @pytest.mark.parametrize(
        "response",
        [Gtk.ResponseType.CANCEL, Gtk.ResponseType.DELETE_EVENT],
        ids=["cancel", "window-closed"],
    )
    def test_dismissing_the_dialog_returns_nothing(
        self, chooser: SimpleNamespace, response: int, context: AppContext
    ) -> None:
        """Cancel and closing the window both mean no selection."""
        chooser.dialog.run.return_value = response

        assert main_module._open_file_chooser(context) is None

        chooser.dialog.get_filenames.assert_not_called()

    @pytest.mark.parametrize(
        "response", [Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL], ids=["ok", "cancel"]
    )
    def test_dialog_is_always_destroyed(
        self, chooser: SimpleNamespace, response: int, context: AppContext
    ) -> None:
        """The window is closed whatever the answer."""
        chooser.dialog.run.return_value = response
        chooser.dialog.get_filenames.return_value = []

        main_module._open_file_chooser(context)

        chooser.dialog.destroy.assert_called_once_with()

    def test_several_files_can_be_selected(
        self, chooser: SimpleNamespace, context: AppContext
    ) -> None:
        """Batch conversion needs multiple selection."""
        main_module._open_file_chooser(context)

        chooser.dialog.set_select_multiple.assert_called_once_with(True)

    def test_ok_is_the_default_answer(
        self, chooser: SimpleNamespace, context: AppContext
    ) -> None:
        """Pressing Enter confirms the selection."""
        main_module._open_file_chooser(context)

        chooser.dialog.set_default_response.assert_called_once_with(Gtk.ResponseType.OK)

    def test_supported_filter_matches_every_extension_in_both_cases(
        self, chooser: SimpleNamespace, context: AppContext
    ) -> None:
        """``photo.JPG`` is listed as well as ``photo.jpg``."""
        main_module._open_file_chooser(context)

        patterns = {
            call.args[0] for call in chooser.filters[0].add_pattern.call_args_list
        }
        for extension in main_module._get_supported_extensions(context):
            assert f"*.{extension}" in patterns
            assert f"*.{extension.upper()}" in patterns

    def test_all_files_filter_is_offered_second(
        self, chooser: SimpleNamespace, context: AppContext
    ) -> None:
        """The user can still pick any file."""
        main_module._open_file_chooser(context)

        assert len(chooser.filters) == 2
        chooser.filters[1].add_pattern.assert_called_once_with("*")
        added = [call.args[0] for call in chooser.dialog.add_filter.call_args_list]
        assert added == chooser.filters

    def test_pending_events_are_processed_after_the_dialog_closes(
        self,
        chooser: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """The window is really gone before the conversion starts."""
        pending = iter([True, True, False])
        main_iteration = MagicMock(name="main_iteration")
        monkeypatch.setattr(Gtk, "events_pending", lambda: next(pending))
        monkeypatch.setattr(Gtk, "main_iteration", main_iteration)

        main_module._open_file_chooser(context)

        assert main_iteration.call_count == 2


class TestMain:
    """Command-line handling."""

    def test_version_flag_prints_both_versions_and_exits(
        self, run_main: Callable[..., None], capsys: pytest.CaptureFixture
    ) -> None:
        """The output names the application and settings versions."""
        assert exit_code(lambda: run_main("--version")) == 0

        output = capsys.readouterr().out
        assert f"SimplyConvertFile {__version__}" in output
        assert "settings version" in output

    def test_unknown_option_is_a_usage_error(
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """argparse rejects it with status 2 and nothing runs."""
        assert exit_code(lambda: run_main("--bogus")) == 2

        actions.single.assert_not_called()
        actions.batch.assert_not_called()

    def test_one_file_runs_the_single_action(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        context: AppContext,
    ) -> None:
        """A single path is converted on its own."""
        run_main("photo.jpg")

        actions.single.assert_called_once_with(context, Path("photo.jpg"))
        actions.single.return_value.run.assert_called_once_with()
        actions.batch.assert_not_called()

    def test_several_files_run_the_batch_action(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        context: AppContext,
    ) -> None:
        """Two or more paths go to the batch action unchanged."""
        run_main("a.jpg", "dir/b.png", "c d.gif")

        actions.batch.assert_called_once_with(
            context, ["a.jpg", "dir/b.png", "c d.gif"]
        )
        actions.batch.return_value.run.assert_called_once_with()
        actions.single.assert_not_called()

    def test_file_starting_with_a_dash_can_be_given_after_double_dash(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        context: AppContext,
    ) -> None:
        """The usual ``--`` convention works."""
        run_main("--", "-odd name.jpg")

        actions.single.assert_called_once_with(context, Path("-odd name.jpg"))

    def test_chooser_selection_is_converted_when_no_file_is_given(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """Launching without arguments uses the picked files."""
        monkeypatch.setattr(
            main_module,
            "_open_launcher",
            lambda app_context: ["/x/a.jpg", "/x/b.jpg"],
        )

        run_main()

        actions.batch.assert_called_once_with(context, ["/x/a.jpg", "/x/b.jpg"])

    def test_single_chooser_selection_runs_the_single_action(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """One picked file is not a batch."""
        monkeypatch.setattr(
            main_module, "_open_launcher", lambda app_context: ["/x/a.jpg"]
        )

        run_main()

        actions.single.assert_called_once_with(context, Path("/x/a.jpg"))

    @pytest.mark.parametrize("selection", [None, []], ids=["cancelled", "empty"])
    def test_cancelling_the_chooser_exits_quietly(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        selection: Optional[List[str]],
    ) -> None:
        """No selection ends the program with status 0 and converts nothing."""
        monkeypatch.setattr(
            main_module, "_open_launcher", lambda app_context: selection
        )

        assert exit_code(run_main) == 0

        actions.single.assert_not_called()
        actions.batch.assert_not_called()

    def test_chooser_is_not_opened_when_files_are_given(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Arguments take priority over the dialog."""
        chooser_spy = MagicMock(name="_open_launcher")
        monkeypatch.setattr(main_module, "_open_launcher", chooser_spy)

        run_main("photo.jpg")

        chooser_spy.assert_not_called()

    @pytest.mark.parametrize(
        "files", [["a.jpg"], ["a.jpg", "b.jpg"]], ids=["one", "many"]
    )
    def test_errors_from_the_action_are_not_swallowed(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        files: List[str],
    ) -> None:
        """An unexpected exception is logged and raised again."""
        actions.single.return_value.run.side_effect = RuntimeError("boom")
        actions.batch.return_value.run.side_effect = RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            run_main(*files)

    def test_errors_while_creating_the_action_are_not_swallowed(
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """Construction failures behave like run failures."""
        actions.single.side_effect = ValueError("bad path")

        with pytest.raises(ValueError, match="bad path"):
            run_main("photo.jpg")

    @pytest.mark.parametrize(
        "files", [["a.jpg"], ["a.jpg", "b.jpg"]], ids=["one", "many"]
    )
    def test_failed_conversion_gives_a_failing_exit_status(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        files: List[str],
    ) -> None:
        """The documented behaviour: exit code 1 when the conversion fails."""
        actions.single.return_value.run.return_value = False
        actions.batch.return_value.run.return_value = False

        assert exit_code(lambda: run_main(*files)) == 1

    def test_successful_conversion_returns_normally(
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """Success is not an exit."""
        run_main("photo.jpg")

    def test_one_context_is_created_per_run(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        created_context: MagicMock,
    ) -> None:
        """The services are built once, at startup."""
        run_main("photo.jpg")

        created_context.assert_called_once_with(desktop_alerts=True)

    def test_remote_settings_check_starts_with_the_application(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        context: AppContext,
    ) -> None:
        """The background update check is started explicitly by ``main``."""
        run_main("photo.jpg")

        context.settings.start_remote_check.assert_called_once_with()


class TestModuleExecution:
    """``python -m simplyconvertfile``."""

    def test_module_runs_main(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Running the package as a module behaves like the command."""
        monkeypatch.setattr(sys, "argv", ["simplyconvertfile", "--version"])
        monkeypatch.setattr(
            SettingsManager, "start_remote_check", MagicMock(name="start_remote_check")
        )

        with pytest.raises(SystemExit) as outcome:
            runpy.run_module("simplyconvertfile", run_name="__main__")

        assert outcome.value.code == 0
        assert __version__ in capsys.readouterr().out


class TestHeadlessArguments:
    """``--to`` converts without windows."""

    def test_to_runs_the_headless_conversion(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """The exit code of the conversion becomes the program's."""
        convert = MagicMock(return_value=1)
        monkeypatch.setattr("simplyconvertfile.cli.convert_headless", convert)

        assert exit_code(lambda: run_main("--to", "webp", "a.png")) == 1

        convert.assert_called_once_with(context, ["a.png"], "webp")
        actions.single.assert_not_called()

    def test_to_without_files_is_a_usage_error(
        self, run_main: Callable[..., None]
    ) -> None:
        """No window opens to ask for files."""
        assert exit_code(lambda: run_main("--to", "webp")) == 2

    def test_pick_opens_the_file_picker_directly(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The start window is skipped."""
        launcher_spy = MagicMock(name="_open_launcher")
        monkeypatch.setattr(main_module, "_open_launcher", launcher_spy)
        monkeypatch.setattr(
            main_module, "_open_file_chooser", lambda app_context: ["/x/a.jpg"]
        )

        run_main("--pick")

        launcher_spy.assert_not_called()
        actions.single.assert_called_once()


def test_settings_option_opens_only_the_editor(
    monkeypatch: pytest.MonkeyPatch, context: AppContext
) -> None:
    """``--settings`` shows the editor and asks for no files."""
    open_settings = MagicMock(name="_open_settings")
    open_launcher = MagicMock(name="_open_launcher")
    monkeypatch.setattr(main_module, "create_context", lambda **_options: context)
    monkeypatch.setattr(context.settings, "start_remote_check", lambda: None)
    monkeypatch.setattr(main_module, "_open_settings", open_settings)
    monkeypatch.setattr(main_module, "_open_launcher", open_launcher)
    monkeypatch.setattr(sys, "argv", ["simplyconvertfile", "--settings"])

    with pytest.raises(SystemExit) as exit_info:
        main_module.main()

    assert exit_info.value.code == 0
    open_settings.assert_called_once_with(context)
    open_launcher.assert_not_called()
