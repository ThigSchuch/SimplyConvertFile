"""Tests for the theme, icon and application-name helpers in ``ui/icons.py``."""

import os
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, call

import pytest

from simplyconvertfile import APP_ID
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui import icons

RESOURCES_DIR = Path(icons.__file__).parent.parent / "resources"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
GSETTINGS_COMMAND = ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]


def completed_gsettings(stdout: str, returncode: int = 0) -> SimpleNamespace:
    """Build what ``subprocess.run`` returns for a gsettings query.

    Args:
        stdout: Text the command printed.
        returncode: Exit status of the command.

    Returns:
        SimpleNamespace: Object with the attributes the icons module reads.
    """
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")


def place_icon(path: Path) -> Path:
    """Create an icon file, including its parent directories.

    Args:
        path: Where the icon should exist.

    Returns:
        Path: The same path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"icon")
    return path


@pytest.fixture
def gsettings_run(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace ``subprocess.run`` as the icons module sees it.

    Args:
        monkeypatch: Pytest fixture used to patch the module.

    Returns:
        MagicMock: The replacement ``run``; it reports a light theme by default.
    """
    run_mock = MagicMock(name="run", return_value=completed_gsettings("'Adwaita'\n"))
    monkeypatch.setattr(icons, "subprocess", SimpleNamespace(run=run_mock))
    return run_mock


@pytest.fixture
def fake_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make the icons module believe it lives in an empty package tree.

    Args:
        tmp_path: Per-test directory provided by pytest.
        monkeypatch: Pytest fixture used to patch ``icons.__file__``.

    Returns:
        Path: Root of the fake package with empty ``ui`` and ``resources`` folders.
    """
    package_root = tmp_path / "fake_package"
    (package_root / "ui").mkdir(parents=True)
    (package_root / "resources").mkdir()
    monkeypatch.setattr(icons, "__file__", str(package_root / "ui" / "icons.py"))
    return package_root


class TestIsDarkTheme:
    """Detection of a dark desktop theme through gsettings."""

    @pytest.mark.parametrize(
        "gsettings_output",
        [
            pytest.param("'Adwaita-dark'\n", id="dark"),
            pytest.param("'Orchis-Black'\n", id="black"),
            pytest.param("'Tokyo-Night'\n", id="night"),
            pytest.param("'Nordic'\n", id="nord"),
            pytest.param("'Dracula'\n", id="dracula"),
            pytest.param("'DRACULA'\n", id="uppercase-name"),
            pytest.param('"Yaru-dark"', id="double-quotes"),
            pytest.param("  'Adwaita-dark'  \n", id="surrounding-whitespace"),
        ],
    )
    def test_dark_theme_names_are_detected(
        self, gsettings_run: MagicMock, gsettings_output: str, context: AppContext
    ) -> None:
        """Every dark indicator makes the theme dark, whatever the case or quotes."""
        gsettings_run.return_value = completed_gsettings(gsettings_output)

        assert icons.is_dark_theme(context.logger) is True

    @pytest.mark.parametrize(
        "gsettings_output",
        [
            pytest.param("'Adwaita'\n", id="adwaita"),
            pytest.param("'Yaru'\n", id="yaru"),
            pytest.param("'Breeze'\n", id="breeze"),
            pytest.param("'HighContrast'\n", id="high-contrast"),
            pytest.param("''\n", id="empty-name"),
            pytest.param("", id="no-output"),
        ],
    )
    def test_light_theme_names_are_not_dark(
        self, gsettings_run: MagicMock, gsettings_output: str, context: AppContext
    ) -> None:
        """Themes without a dark indicator, and empty output, count as light."""
        gsettings_run.return_value = completed_gsettings(gsettings_output)

        assert icons.is_dark_theme(context.logger) is False

    def test_gsettings_is_queried_for_the_gtk_theme_with_a_short_timeout(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """The exact command, capture options and timeout are used."""
        icons.is_dark_theme(context.logger)

        gsettings_run.assert_called_once_with(
            GSETTINGS_COMMAND, capture_output=True, text=True, timeout=0.5
        )

    def test_nonzero_exit_status_means_light_even_if_output_looks_dark(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """Output of a failed gsettings call is ignored."""
        gsettings_run.return_value = completed_gsettings("'Adwaita-dark'\n", 1)

        assert icons.is_dark_theme(context.logger) is False

    @pytest.mark.parametrize(
        "failure",
        [
            pytest.param(FileNotFoundError("gsettings"), id="gsettings-not-installed"),
            pytest.param(
                subprocess.TimeoutExpired(cmd="gsettings", timeout=0.5), id="timeout"
            ),
            pytest.param(PermissionError("denied"), id="permission-denied"),
            pytest.param(RuntimeError("unexpected"), id="unexpected-error"),
        ],
    )
    def test_failures_to_run_gsettings_mean_light(
        self, gsettings_run: MagicMock, failure: Exception, context: AppContext
    ) -> None:
        """Any exception while asking gsettings is swallowed and reads as light."""
        gsettings_run.side_effect = failure

        assert icons.is_dark_theme(context.logger) is False

    def test_result_is_cached(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """The command runs once however often the theme is asked for."""
        gsettings_run.return_value = completed_gsettings("'Adwaita-dark'\n")

        results = [icons.is_dark_theme(context.logger) for attempt in range(3)]

        assert results == [True, True, True]
        assert gsettings_run.call_count == 1

    def test_failure_is_cached_too(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """A failed lookup is not retried until the cache is cleared."""
        gsettings_run.side_effect = FileNotFoundError("gsettings")

        icons.is_dark_theme(context.logger)
        icons.is_dark_theme(context.logger)

        assert gsettings_run.call_count == 1

    def test_clearing_the_cache_asks_gsettings_again(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """A theme change is picked up after ``cache_clear``."""
        assert icons.is_dark_theme(context.logger) is False

        gsettings_run.return_value = completed_gsettings("'Adwaita-dark'\n")
        icons.is_dark_theme.cache_clear()

        assert icons.is_dark_theme(context.logger) is True
        assert gsettings_run.call_count == 2


class TestSetApplicationIcon:
    """Default window icon selection."""

    def test_bundled_icon_is_used_when_it_exists(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """With the real package, the icon from the resources folder is set."""
        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once_with(
            str(RESOURCES_DIR / "icon.png")
        )
        fake_gtk.Window.set_default_icon_name.assert_not_called()

    def test_resources_icon_wins_over_the_legacy_location(
        self, fake_package: Path, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """When both locations hold an icon, the resources folder is preferred."""
        resources_icon = place_icon(fake_package / "resources" / "icon.png")
        place_icon(fake_package / "icon.png")

        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once_with(
            str(resources_icon)
        )

    def test_legacy_icon_is_used_when_resources_has_none(
        self, fake_package: Path, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """The icon next to the package is the fallback."""
        legacy_icon = place_icon(fake_package / "icon.png")

        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once_with(
            str(legacy_icon)
        )
        fake_gtk.Window.set_default_icon_name.assert_not_called()

    @pytest.mark.usefixtures("fake_package")
    def test_system_icon_name_is_used_when_no_file_exists(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """Without any icon file the themed ``gtk-convert`` icon is requested."""
        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_name.assert_called_once_with("gtk-convert")
        fake_gtk.Window.set_default_icon_from_file.assert_not_called()

    def test_nothing_is_set_when_gtk_is_unavailable(
        self, monkeypatch: pytest.MonkeyPatch, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """A missing Gtk module skips the setup without raising."""
        monkeypatch.setattr(icons, "Gtk", None)

        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_from_file.assert_not_called()
        fake_gtk.Window.set_default_icon_name.assert_not_called()

    def test_errors_while_setting_the_file_icon_are_suppressed(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """A failing GTK call never escapes."""
        fake_gtk.Window.set_default_icon_from_file.side_effect = RuntimeError("boom")

        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once()

    @pytest.mark.usefixtures("fake_package")
    def test_errors_while_setting_the_icon_name_are_suppressed(
        self, fake_gtk: ModuleType, context: AppContext
    ) -> None:
        """A failing GTK call never escapes in the themed-icon branch either."""
        fake_gtk.Window.set_default_icon_name.side_effect = RuntimeError("boom")

        icons.set_application_icon(context.logger)

        fake_gtk.Window.set_default_icon_name.assert_called_once_with("gtk-convert")


class TestSetApplicationName:
    """Application name registration for the window manager and GLib."""

    def test_wm_class_and_glib_names_are_set(
        self, fake_glib: ModuleType, context: AppContext
    ) -> None:
        """The title goes to ``WM_CLASS`` and GLib, the program name to GLib."""
        assert os.environ["WM_CLASS"] == ""

        icons.set_application_name(context.logger, context.text)

        assert os.environ["WM_CLASS"] == context.text.UI.APPLICATION_TITLE
        fake_glib.set_application_name.assert_called_once_with(
            context.text.UI.APPLICATION_TITLE
        )
        fake_glib.set_prgname.assert_called_once_with("simplyconvertfile")

    def test_program_name_matches_the_application_id(
        self, fake_glib: ModuleType, context: AppContext
    ) -> None:
        """The hard-coded program name stays in sync with ``APP_ID``."""
        icons.set_application_name(context.logger, context.text)

        fake_glib.set_prgname.assert_called_once_with(APP_ID)

    def test_wm_class_is_still_set_when_glib_is_unavailable(
        self,
        fake_glib: ModuleType,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """Without GLib only the environment variable is touched."""
        monkeypatch.setattr(icons, "GLib", None)

        icons.set_application_name(context.logger, context.text)

        assert os.environ["WM_CLASS"] == context.text.UI.APPLICATION_TITLE
        fake_glib.set_application_name.assert_not_called()
        fake_glib.set_prgname.assert_not_called()

    def test_errors_from_glib_are_suppressed(
        self,
        fake_glib: ModuleType,
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """A failing GLib call never escapes and stops further GLib calls."""
        failing_call = MagicMock(side_effect=RuntimeError("boom"))
        monkeypatch.setattr(fake_glib, "set_application_name", failing_call)

        icons.set_application_name(context.logger, context.text)

        failing_call.assert_called_once_with(context.text.UI.APPLICATION_TITLE)
        fake_glib.set_prgname.assert_not_called()


class TestGetNotificationIcon:
    """Theme-dependent notification icon lookup."""

    @pytest.mark.parametrize(
        ("dark_theme", "icon_name"),
        [
            pytest.param(True, "icon_dark.png", id="dark-theme"),
            pytest.param(False, "icon_light.png", id="light-theme"),
        ],
    )
    def test_icon_variant_follows_the_theme(
        self,
        monkeypatch: pytest.MonkeyPatch,
        dark_theme: bool,
        icon_name: str,
        context: AppContext,
    ) -> None:
        """The matching icon from the real resources folder is returned."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=dark_theme))

        icon_path = icons.get_notification_icon(context.logger)

        assert icon_path == str(RESOURCES_DIR / icon_name)
        assert Path(icon_path).is_file()

    def test_theme_detection_feeds_the_icon_choice(
        self, gsettings_run: MagicMock, context: AppContext
    ) -> None:
        """A dark gsettings answer ends up selecting the dark icon."""
        gsettings_run.return_value = completed_gsettings("'Yaru-dark'\n")

        assert icons.get_notification_icon(context.logger) == str(
            RESOURCES_DIR / "icon_dark.png"
        )

    def test_resources_icon_wins_over_the_legacy_location(
        self, fake_package: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """When both folders hold the icon, the resources one is returned."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=True))
        resources_icon = place_icon(fake_package / "resources" / "icon_dark.png")
        place_icon(fake_package / "ui" / "icon_dark.png")

        assert icons.get_notification_icon(context.logger) == str(resources_icon)

    def test_legacy_ui_folder_is_the_fallback(
        self, fake_package: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """An icon beside the module is used when resources has none."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=False))
        legacy_icon = place_icon(fake_package / "ui" / "icon_light.png")

        assert icons.get_notification_icon(context.logger) == str(legacy_icon)

    @pytest.mark.usefixtures("fake_package")
    def test_missing_icon_gives_none(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """No file in either location means no icon."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=False))

        assert icons.get_notification_icon(context.logger) is None

    def test_only_the_icon_for_the_current_theme_counts(
        self, fake_package: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """A light icon does not stand in for a missing dark one."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=True))
        place_icon(fake_package / "resources" / "icon_light.png")

        assert icons.get_notification_icon(context.logger) is None

    def test_theme_detection_errors_give_none(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """An exception while detecting the theme is swallowed."""
        monkeypatch.setattr(
            icons, "is_dark_theme", MagicMock(side_effect=RuntimeError("boom"))
        )

        assert icons.get_notification_icon(context.logger) is None

    def test_result_is_cached(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """The theme is looked up once; later calls reuse the first answer."""
        theme_check = MagicMock(return_value=True)
        monkeypatch.setattr(icons, "is_dark_theme", theme_check)

        first_icon = icons.get_notification_icon(context.logger)
        theme_check.return_value = False
        second_icon = icons.get_notification_icon(context.logger)

        assert first_icon == second_icon == str(RESOURCES_DIR / "icon_dark.png")
        assert theme_check.call_count == 1

    def test_missing_icon_is_cached_too(
        self, fake_package: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """An icon that appears later is not noticed until the cache is cleared."""
        monkeypatch.setattr(icons, "is_dark_theme", MagicMock(return_value=False))

        assert icons.get_notification_icon(context.logger) is None
        place_icon(fake_package / "resources" / "icon_light.png")

        assert icons.get_notification_icon(context.logger) is None


class TestEnsureAppInitialized:
    """One-time application icon and name setup."""

    def test_icon_and_name_are_set_once_in_that_order(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """Repeated calls only initialise the application the first time."""
        parent = MagicMock()
        set_icon, set_name = MagicMock(), MagicMock()
        parent.attach_mock(set_icon, "icon")
        parent.attach_mock(set_name, "name")
        monkeypatch.setattr(icons, "set_application_icon", set_icon)
        monkeypatch.setattr(icons, "set_application_name", set_name)
        assert icons._app_initialized is False

        for attempt in range(3):
            icons._ensure_app_initialized(context.logger, context.text)

        assert parent.mock_calls == [
            call.icon(context.logger),
            call.name(context.logger, context.text),
        ]
        assert icons._app_initialized is True

    def test_real_setup_touches_gtk_and_glib_once(
        self, fake_gtk: ModuleType, fake_glib: ModuleType, context: AppContext
    ) -> None:
        """Without patches, one initialisation reaches both GTK and GLib once."""
        icons._ensure_app_initialized(context.logger, context.text)
        icons._ensure_app_initialized(context.logger, context.text)

        fake_gtk.Window.set_default_icon_from_file.assert_called_once()
        fake_glib.set_application_name.assert_called_once()
        fake_glib.set_prgname.assert_called_once()


class TestBundledIcons:
    """The icon files shipped with the package."""

    @pytest.mark.parametrize(
        "icon_name",
        [
            pytest.param("icon.png", id="window-icon"),
            pytest.param("icon_dark.png", id="notification-dark"),
            pytest.param("icon_light.png", id="notification-light"),
        ],
    )
    def test_icon_is_a_png_file(self, icon_name: str) -> None:
        """Each icon the code looks for exists and starts with the PNG signature."""
        icon_path = RESOURCES_DIR / icon_name

        assert icon_path.is_file()
        assert icon_path.read_bytes().startswith(PNG_SIGNATURE)

    def test_dark_and_light_notification_icons_differ(self) -> None:
        """The two variants are different images."""
        dark_icon = (RESOURCES_DIR / "icon_dark.png").read_bytes()
        light_icon = (RESOURCES_DIR / "icon_light.png").read_bytes()

        assert dark_icon != light_icon
