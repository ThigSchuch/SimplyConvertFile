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
from simplyconvertfile.config import format_config
from simplyconvertfile.utils.validation import FileValidator


@pytest.fixture(autouse=True)
def _private_home(isolated_home: Path) -> None:
    """Give every test its own home, since ``main`` creates a settings manager.

    Args:
        isolated_home: Empty per-test home directory.
    """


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
def run_main(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Return a function that runs ``main`` with the given command line.

    Args:
        monkeypatch: Pytest fixture used to set ``sys.argv``.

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

    def test_extensions_are_lowercase_sorted_and_unique(self) -> None:
        """The filter gets a clean list."""
        extensions = main_module._get_supported_extensions()

        assert extensions == sorted(set(extensions))
        assert all(
            extension == extension.lower() and not extension.startswith(".")
            for extension in extensions
        )

    def test_extensions_cover_every_configured_format(self) -> None:
        """Nothing the converter knows is hidden from the chooser."""
        expected = {
            name.lower()
            for group in format_config._format_groups.values()
            for name in group.formats
        }

        assert set(main_module._get_supported_extensions()) == expected

    def test_compound_extensions_are_included(self) -> None:
        """Archives such as ``.tar.bz2`` can be picked."""
        assert "tar.bz2" in main_module._get_supported_extensions()

    def test_every_offered_extension_is_accepted_by_the_validator(
        self, make_files: Callable[..., List[Path]], tmp_path: Path
    ) -> None:
        """A file picked through the filter is never rejected as unsupported."""
        rejected = []
        for extension in main_module._get_supported_extensions():
            picked = make_files(tmp_path, f"sample.{extension}")[0]
            is_valid, _ = FileValidator.validate_single_file(picked)
            if not is_valid:
                rejected.append(extension)

        assert rejected == []

    def test_fallback_list_is_used_when_the_configuration_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A broken configuration still gives a usable filter."""
        monkeypatch.setattr(format_config, "_format_groups", None)

        extensions = main_module._get_supported_extensions()

        assert {"jpg", "png", "mp3", "mp4", "pdf", "tar.gz"} <= set(extensions)
        assert extensions == sorted(extensions)


class TestFileChooser:
    """The dialog shown when no file is given."""

    def test_selected_files_are_returned(self, chooser: SimpleNamespace) -> None:
        """OK returns what the dialog reports."""
        chooser.dialog.run.return_value = Gtk.ResponseType.OK
        chooser.dialog.get_filenames.return_value = ["/data/a.jpg", "/data/b.jpg"]

        assert main_module._open_file_chooser() == ["/data/a.jpg", "/data/b.jpg"]

    @pytest.mark.parametrize(
        "response",
        [Gtk.ResponseType.CANCEL, Gtk.ResponseType.DELETE_EVENT],
        ids=["cancel", "window-closed"],
    )
    def test_dismissing_the_dialog_returns_nothing(
        self, chooser: SimpleNamespace, response: int
    ) -> None:
        """Cancel and closing the window both mean no selection."""
        chooser.dialog.run.return_value = response

        assert main_module._open_file_chooser() is None

        chooser.dialog.get_filenames.assert_not_called()

    @pytest.mark.parametrize(
        "response", [Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL], ids=["ok", "cancel"]
    )
    def test_dialog_is_always_destroyed(
        self, chooser: SimpleNamespace, response: int
    ) -> None:
        """The window is closed whatever the answer."""
        chooser.dialog.run.return_value = response
        chooser.dialog.get_filenames.return_value = []

        main_module._open_file_chooser()

        chooser.dialog.destroy.assert_called_once_with()

    def test_several_files_can_be_selected(self, chooser: SimpleNamespace) -> None:
        """Batch conversion needs multiple selection."""
        main_module._open_file_chooser()

        chooser.dialog.set_select_multiple.assert_called_once_with(True)

    def test_ok_is_the_default_answer(self, chooser: SimpleNamespace) -> None:
        """Pressing Enter confirms the selection."""
        main_module._open_file_chooser()

        chooser.dialog.set_default_response.assert_called_once_with(Gtk.ResponseType.OK)

    def test_supported_filter_matches_every_extension_in_both_cases(
        self, chooser: SimpleNamespace
    ) -> None:
        """``photo.JPG`` is listed as well as ``photo.jpg``."""
        main_module._open_file_chooser()

        patterns = {
            call.args[0] for call in chooser.filters[0].add_pattern.call_args_list
        }
        for extension in main_module._get_supported_extensions():
            assert f"*.{extension}" in patterns
            assert f"*.{extension.upper()}" in patterns

    def test_all_files_filter_is_offered_second(self, chooser: SimpleNamespace) -> None:
        """The user can still pick any file."""
        main_module._open_file_chooser()

        assert len(chooser.filters) == 2
        chooser.filters[1].add_pattern.assert_called_once_with("*")
        added = [call.args[0] for call in chooser.dialog.add_filter.call_args_list]
        assert added == chooser.filters

    def test_pending_events_are_processed_after_the_dialog_closes(
        self, chooser: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The window is really gone before the conversion starts."""
        pending = iter([True, True, False])
        main_iteration = MagicMock(name="main_iteration")
        monkeypatch.setattr(Gtk, "events_pending", lambda: next(pending))
        monkeypatch.setattr(Gtk, "main_iteration", main_iteration)

        main_module._open_file_chooser()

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
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """A single path is converted on its own."""
        run_main("photo.jpg")

        actions.single.assert_called_once_with(Path("photo.jpg"))
        actions.single.return_value.run.assert_called_once_with()
        actions.batch.assert_not_called()

    def test_several_files_run_the_batch_action(
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """Two or more paths go to the batch action unchanged."""
        run_main("a.jpg", "dir/b.png", "c d.gif")

        actions.batch.assert_called_once_with(["a.jpg", "dir/b.png", "c d.gif"])
        actions.batch.return_value.run.assert_called_once_with()
        actions.single.assert_not_called()

    def test_file_starting_with_a_dash_can_be_given_after_double_dash(
        self, run_main: Callable[..., None], actions: SimpleNamespace
    ) -> None:
        """The usual ``--`` convention works."""
        run_main("--", "-odd name.jpg")

        actions.single.assert_called_once_with(Path("-odd name.jpg"))

    def test_chooser_selection_is_converted_when_no_file_is_given(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Launching without arguments uses the picked files."""
        monkeypatch.setattr(
            main_module, "_open_file_chooser", lambda: ["/x/a.jpg", "/x/b.jpg"]
        )

        run_main()

        actions.batch.assert_called_once_with(["/x/a.jpg", "/x/b.jpg"])

    def test_single_chooser_selection_runs_the_single_action(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """One picked file is not a batch."""
        monkeypatch.setattr(main_module, "_open_file_chooser", lambda: ["/x/a.jpg"])

        run_main()

        actions.single.assert_called_once_with(Path("/x/a.jpg"))

    @pytest.mark.parametrize("selection", [None, []], ids=["cancelled", "empty"])
    def test_cancelling_the_chooser_exits_quietly(
        self,
        run_main: Callable[..., None],
        actions: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        selection: Optional[List[str]],
    ) -> None:
        """No selection ends the program with status 0 and converts nothing."""
        monkeypatch.setattr(main_module, "_open_file_chooser", lambda: selection)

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
        chooser_spy = MagicMock(name="_open_file_chooser")
        monkeypatch.setattr(main_module, "_open_file_chooser", chooser_spy)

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


class TestModuleExecution:
    """``python -m simplyconvertfile``."""

    def test_module_runs_main(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        """Running the package as a module behaves like the command."""
        monkeypatch.setattr(sys, "argv", ["simplyconvertfile", "--version"])

        with pytest.raises(SystemExit) as outcome:
            runpy.run_module("simplyconvertfile", run_name="__main__")

        assert outcome.value.code == 0
        assert __version__ in capsys.readouterr().out
