"""Tests for the package-manager detection and install-command helpers."""

import json
import shlex
import string
from pathlib import Path
from typing import Any, Callable, Iterator, List, Optional, Set

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.utils import dependencies as dependencies_module
from simplyconvertfile.utils.dependencies import (
    PACKAGE_MANAGERS,
    PACKAGE_NAMES,
    DependencyManager,
)

SETTINGS_FILE = (
    Path(dependencies_module.__file__).parent.parent / "config/settings.json"
)
NON_COMMAND_KEYS = {
    "_COMMENT_",
    "_WARNING_",
    "from",
    "to",
    "temp_file_suffix",
    "reason",
}
SHELL_OPERATORS = {"&&", "||", "|", ";", "&"}
PRESENT_ON_EVERY_SYSTEM = {"cd", "mv", "cat", "python3"}

LONE_MANAGER_COMMANDS = [
    pytest.param("apt", "7z", "sudo apt install p7zip-full", id="apt-7z"),
    pytest.param("dnf", "7z", "sudo dnf install p7zip", id="dnf-7z"),
    pytest.param("yum", "7z", "sudo yum install p7zip", id="yum-7z"),
    pytest.param("pacman", "7z", "sudo pacman -S p7zip", id="pacman-7z"),
    pytest.param("zypper", "7z", "sudo zypper install p7zip", id="zypper-7z"),
    pytest.param("emerge", "7z", "sudo emerge app-arch/p7zip", id="emerge-7z"),
    pytest.param("apk", "7z", "sudo apk add p7zip", id="apk-7z"),
    pytest.param(
        "flatpak", "7z", "flatpak install flathub p7zip-full", id="flatpak-7z"
    ),
    pytest.param("snap", "7z", "sudo snap install p7zip-full", id="snap-7z"),
    pytest.param("apt", "ffmpeg", "sudo apt install ffmpeg", id="apt-ffmpeg"),
    pytest.param("dnf", "ffmpeg", "sudo dnf install ffmpeg", id="dnf-ffmpeg"),
    pytest.param(
        "emerge", "ffmpeg", "sudo emerge media-video/ffmpeg", id="emerge-ffmpeg"
    ),
    pytest.param(
        "emerge",
        "libreoffice",
        "sudo emerge app-office/libreoffice",
        id="emerge-office",
    ),
    pytest.param("emerge", "pandoc", "sudo emerge app-text/pandoc", id="emerge-pandoc"),
    pytest.param("apt", "ebook-convert", "sudo apt install calibre", id="apt-calibre"),
    pytest.param(
        "emerge", "ebook-convert", "sudo emerge app-text/calibre", id="emerge-calibre"
    ),
    pytest.param(
        "flatpak",
        "ebook-convert",
        "flatpak install flathub com.calibre_ebook.calibre",
        id="flatpak-calibre",
    ),
    pytest.param(
        "apt", "pdftotext", "sudo apt install poppler-utils", id="apt-pdftotext"
    ),
    pytest.param(
        "pacman", "pdftotext", "sudo pacman -S poppler", id="pacman-pdftotext"
    ),
    pytest.param(
        "zypper",
        "pdftohtml",
        "sudo zypper install poppler-tools",
        id="zypper-pdftohtml",
    ),
    pytest.param(
        "emerge", "pdftohtml", "sudo emerge media-libs/poppler", id="emerge-pdftohtml"
    ),
    pytest.param("dnf", "rpm2cpio", "sudo dnf install rpm", id="dnf-rpm2cpio"),
    pytest.param(
        "pacman", "rpm2cpio", "sudo pacman -S rpm-tools", id="pacman-rpm2cpio"
    ),
    pytest.param("apt", "rpm2cpio", "sudo apt install rpm2cpio", id="apt-rpm2cpio"),
    pytest.param(
        "pacman", "genisoimage", "sudo pacman -S cdrtools", id="pacman-genisoimage"
    ),
    pytest.param(
        "emerge", "genisoimage", "sudo emerge app-cdr/cdrtools", id="emerge-genisoimage"
    ),
    pytest.param("apt", "xz", "sudo apt install xz-utils", id="apt-xz"),
    pytest.param("dnf", "xz", "sudo dnf install xz", id="dnf-xz"),
    pytest.param("emerge", "xz", "sudo emerge app-arch/xz-utils", id="emerge-xz"),
    pytest.param("apt", "zip", "sudo apt install zip", id="apt-zip"),
    pytest.param("emerge", "zip", "sudo emerge zip", id="emerge-zip-default"),
    pytest.param("apt", "dpkg-deb", "sudo apt install dpkg", id="apt-dpkg-deb"),
    pytest.param("apt", "rar", "sudo apt install rar", id="apt-rar"),
    pytest.param("emerge", "rar", "sudo emerge app-arch/rar", id="emerge-rar"),
    pytest.param("emerge", "cpio", "sudo emerge app-arch/cpio", id="emerge-cpio"),
    pytest.param("emerge", "lzop", "sudo emerge app-arch/lzop", id="emerge-lzop"),
    pytest.param(
        "apt", "weasyprint", "sudo apt install weasyprint", id="apt-weasyprint"
    ),
    pytest.param(
        "pacman",
        "weasyprint",
        "sudo pacman -S python-weasyprint",
        id="pacman-weasyprint",
    ),
    pytest.param(
        "apt", "rsvg-convert", "sudo apt install librsvg2-bin", id="apt-rsvg-convert"
    ),
    pytest.param(
        "dnf", "rsvg-convert", "sudo dnf install librsvg2-tools", id="dnf-rsvg-convert"
    ),
    pytest.param(
        "apt", "heif-enc", "sudo apt install libheif-examples", id="apt-heif-enc"
    ),
    pytest.param(
        "dnf", "heif-enc", "sudo dnf install libheif-tools", id="dnf-heif-enc"
    ),
    pytest.param("apt", "sed", "sudo apt install sed", id="apt-sed"),
]

REALISTIC_SYSTEMS = [
    pytest.param({"apt", "snap", "flatpak"}, "apt", id="ubuntu"),
    pytest.param({"apt"}, "apt", id="debian"),
    pytest.param({"dnf", "yum", "flatpak"}, "dnf", id="fedora"),
    pytest.param({"yum"}, "yum", id="old-centos"),
    pytest.param({"pacman", "flatpak"}, "pacman", id="arch"),
    pytest.param({"zypper", "snap"}, "zypper", id="opensuse"),
    pytest.param({"emerge", "flatpak"}, "emerge", id="gentoo"),
    pytest.param({"apk"}, "apk", id="alpine"),
    pytest.param({"flatpak", "snap"}, "flatpak", id="only-universal-managers"),
    pytest.param(set(PACKAGE_MANAGERS), "apt", id="every-manager-installed"),
]


class SystemTools:
    """Stand-in for ``shutil.which`` backed by a set of command names."""

    def __init__(self) -> None:
        """Start with no installed command and no recorded lookup."""
        self.available: Set[str] = set()
        self.lookups: List[str] = []

    def install(self, *commands: str) -> None:
        """Make commands findable.

        Args:
            *commands: Command names that ``which`` should resolve.
        """
        self.available.update(commands)

    def which(self, command: str, *arguments: Any, **keywords: Any) -> Optional[str]:
        """Resolve a command like ``shutil.which`` and record the lookup.

        Args:
            command: Command name being looked up.
            *arguments: Ignored ``shutil.which`` options.
            **keywords: Ignored ``shutil.which`` options.

        Returns:
            Optional[str]: A fake path for installed commands, otherwise ``None``.
        """
        self.lookups.append(command)
        return f"/usr/bin/{command}" if command in self.available else None


@pytest.fixture
def system_tools(monkeypatch: pytest.MonkeyPatch) -> SystemTools:
    """Replace ``shutil.which`` with a controllable fake.

    Args:
        monkeypatch: Pytest fixture used to patch the function.

    Returns:
        SystemTools: Handle that decides which commands exist.
    """
    tools = SystemTools()
    monkeypatch.setattr(dependencies_module.shutil, "which", tools.which)
    return tools


@pytest.fixture
def apt_manager(system_tools: SystemTools, context: AppContext) -> DependencyManager:
    """Return a manager on a system where only ``apt`` exists.

    Args:
        system_tools: Fake system command table.

    Returns:
        DependencyManager: Fresh manager that will detect ``apt``.
    """
    system_tools.install("apt")
    return DependencyManager(context.logger, context.text)


def commands_in_settings(node: Any) -> Iterator[str]:
    """Walk a settings fragment and yield every command template in it.

    Args:
        node: Settings value: a string, a list or a dictionary.

    Yields:
        str: Command templates found below the node.
    """
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for item in node:
            yield from commands_in_settings(item)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key not in NON_COMMAND_KEYS:
                yield from commands_in_settings(value)


def tools_in_command(command: str) -> Set[str]:
    """Return the program started by every pipeline stage of a shell command.

    Args:
        command: Shell command template.

    Returns:
        Set[str]: First word of each stage separated by ``&&``, ``|`` and friends.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    tools = set()
    expecting_program = True
    for token in lexer:
        if token in SHELL_OPERATORS:
            expecting_program = True
        elif expecting_program:
            tools.add(token)
            expecting_program = False
    return tools


def tools_run_by_shipped_templates() -> Set[str]:
    """Collect the programs started by the command templates of ``settings.json``.

    Returns:
        Set[str]: Program names found in the converter and special-rule templates.
    """
    settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    tools: Set[str] = set()
    for section, content in settings.items():
        if section.endswith("_rules") or section == "special_rules":
            for command in commands_in_settings(content):
                tools |= tools_in_command(command)
    return tools


SHIPPED_TOOLS = sorted(tools_run_by_shipped_templates() - PRESENT_ON_EVERY_SYSTEM)


class TestDetectPackageManager:
    """``detect_package_manager`` picks the first supported manager on ``PATH``."""

    def test_new_manager_has_not_detected_anything(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """Detection is deferred until a command is requested."""
        system_tools.install("apt")

        manager = DependencyManager(context.logger, context.text)

        assert manager._detected_manager is None
        assert system_tools.lookups == []

    @pytest.mark.parametrize("name", list(PACKAGE_MANAGERS))
    def test_detects_each_manager_when_it_is_the_only_one(
        self, system_tools: SystemTools, name: str, context: AppContext
    ) -> None:
        """Every manager of the table can be detected on its own."""
        system_tools.install(name)
        manager = DependencyManager(context.logger, context.text)

        assert manager.detect_package_manager() == name
        assert manager._detected_manager == name

    @pytest.mark.parametrize(("installed", "expected"), REALISTIC_SYSTEMS)
    def test_first_manager_of_the_table_wins(
        self,
        system_tools: SystemTools,
        installed: Set[str],
        expected: str,
        context: AppContext,
    ) -> None:
        """Systems with several managers resolve to the earliest table entry."""
        system_tools.install(*installed)

        assert (
            DependencyManager(context.logger, context.text).detect_package_manager()
            == expected
        )

    def test_lookup_stops_at_the_first_match(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """Managers after the match are never searched."""
        names = list(PACKAGE_MANAGERS)
        system_tools.install("dnf", "pacman")

        DependencyManager(context.logger, context.text).detect_package_manager()

        assert system_tools.lookups == names[: names.index("dnf") + 1]

    def test_every_manager_is_searched_before_giving_up(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """Without a match the whole table is consulted, once each, in order."""
        DependencyManager(context.logger, context.text).detect_package_manager()

        assert system_tools.lookups == list(PACKAGE_MANAGERS)

    def test_returns_none_when_no_manager_is_installed(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """A system without a known manager yields ``None``."""
        system_tools.install("ffmpeg", "convert", "python3")
        manager = DependencyManager(context.logger, context.text)

        assert manager.detect_package_manager() is None
        assert manager._detected_manager is None

    def test_detected_state_follows_the_latest_detection(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """Each call refreshes the stored manager, including back to ``None``."""
        manager = DependencyManager(context.logger, context.text)
        system_tools.install("apt")
        assert manager.detect_package_manager() == "apt"

        system_tools.available.clear()
        assert manager.detect_package_manager() is None
        assert manager._detected_manager is None

        system_tools.install("pacman")
        assert manager.detect_package_manager() == "pacman"
        assert manager._detected_manager == "pacman"

    @pytest.mark.integration
    def test_manager_is_found_on_the_real_path(
        self,
        fake_bin: Callable[[str, str], Path],
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """An executable called like a manager is enough, without any patching."""
        executable = fake_bin("pacman", "exit 0")
        monkeypatch.setenv("PATH", str(executable.parent))

        assert (
            DependencyManager(context.logger, context.text).detect_package_manager()
            == "pacman"
        )

    @pytest.mark.integration
    def test_empty_path_has_no_manager(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """A ``PATH`` without any manager yields ``None`` using the real lookup."""
        monkeypatch.setenv("PATH", str(tmp_path))

        assert (
            DependencyManager(context.logger, context.text).detect_package_manager()
            is None
        )


class TestIsInstalled:
    """``is_installed`` reports whether an executable is on ``PATH``."""

    def test_installed_command_is_reported(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """A resolvable command returns exactly ``True``."""
        system_tools.install("ffmpeg")

        assert (
            DependencyManager(context.logger, context.text).is_installed("ffmpeg")
            is True
        )

    def test_missing_command_is_reported(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """An unresolvable command returns exactly ``False``."""
        assert (
            DependencyManager(context.logger, context.text).is_installed("ffmpeg")
            is False
        )

    def test_only_the_requested_command_is_looked_up(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """No package manager detection happens as a side effect."""
        DependencyManager(context.logger, context.text).is_installed("ffmpeg")

        assert system_tools.lookups == ["ffmpeg"]

    @pytest.mark.integration
    def test_executable_on_the_real_path_is_installed(
        self, fake_bin: Callable[[str, str], Path], context: AppContext
    ) -> None:
        """A fake tool placed on ``PATH`` is found."""
        fake_bin("sample-converter-tool", "exit 0")

        assert (
            DependencyManager(context.logger, context.text).is_installed(
                "sample-converter-tool"
            )
            is True
        )

    @pytest.mark.integration
    def test_file_without_execute_permission_is_not_installed(
        self, fake_bin: Callable[[str, str], Path], context: AppContext
    ) -> None:
        """Only executable files count as installed."""
        fake_bin("plain-file-tool", "exit 0").chmod(0o644)

        assert (
            DependencyManager(context.logger, context.text).is_installed(
                "plain-file-tool"
            )
            is False
        )

    @pytest.mark.integration
    def test_unknown_command_is_not_installed(self, context: AppContext) -> None:
        """A name that exists nowhere is reported missing."""
        assert (
            DependencyManager(context.logger, context.text).is_installed(
                "definitely-missing-tool-4f9c"
            )
            is False
        )


class TestGetInstallCommand:
    """``get_install_command`` maps a dependency onto the detected manager."""

    @pytest.mark.parametrize(
        ("manager_name", "dependency", "expected"), LONE_MANAGER_COMMANDS
    )
    def test_builds_the_command_with_the_manager_specific_package_name(
        self,
        system_tools: SystemTools,
        manager_name: str,
        dependency: str,
        expected: str,
        context: AppContext,
    ) -> None:
        """Package names differ per manager and fall back to the default one."""
        system_tools.install(manager_name)

        assert (
            DependencyManager(context.logger, context.text).get_install_command(
                dependency
            )
            == expected
        )

    def test_unsupported_dependency_returns_none_without_any_lookup(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """Unknown tools are rejected before the system is inspected."""
        assert apt_manager.get_install_command("not-a-supported-tool") is None
        assert system_tools.lookups == []

    def test_no_package_manager_returns_none(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """A supported tool still has no command on a system without a manager."""
        assert (
            DependencyManager(context.logger, context.text).get_install_command(
                "ffmpeg"
            )
            is None
        )

    def test_manager_is_detected_lazily_on_first_use(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """The first supported lookup triggers the detection."""
        system_tools.install("pacman")
        manager = DependencyManager(context.logger, context.text)
        assert manager._detected_manager is None

        manager.get_install_command("zip")

        assert manager._detected_manager == "pacman"

    def test_manager_is_detected_only_once_for_several_dependencies(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """Later dependencies reuse the manager found by the first call."""
        apt_manager.get_install_command("ffmpeg")
        apt_manager.get_install_command("pandoc")
        apt_manager.get_install_command("zip")

        assert system_tools.lookups == ["apt"]

    def test_already_detected_manager_is_used_without_looking_again(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """A manager stored on the instance short-circuits the detection."""
        manager = DependencyManager(context.logger, context.text)
        manager._detected_manager = "dnf"

        assert manager.get_install_command("7z") == "sudo dnf install p7zip"
        assert system_tools.lookups == []

    def test_result_is_cached_per_instance(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """Asking twice for the same dependency does not repeat the work."""
        first = apt_manager.get_install_command("ffmpeg")
        lookups_after_first_call = list(system_tools.lookups)
        second = apt_manager.get_install_command("ffmpeg")

        assert first == second == "sudo apt install ffmpeg"
        assert system_tools.lookups == lookups_after_first_call
        assert DependencyManager.get_install_command.cache_info().hits == 1

    def test_instances_do_not_share_cached_commands(self, context: AppContext) -> None:
        """Each manager answers with its own package manager."""
        apt_instance = DependencyManager(context.logger, context.text)
        apt_instance._detected_manager = "apt"
        dnf_instance = DependencyManager(context.logger, context.text)
        dnf_instance._detected_manager = "dnf"

        assert apt_instance.get_install_command("7z") == "sudo apt install p7zip-full"
        assert dnf_instance.get_install_command("7z") == "sudo dnf install p7zip"
        assert apt_instance.get_install_command("7z") == "sudo apt install p7zip-full"

    @pytest.mark.parametrize("tool", SHIPPED_TOOLS)
    def test_every_tool_run_by_the_shipped_templates_has_an_install_command(
        self, apt_manager: DependencyManager, tool: str
    ) -> None:
        """Tools started by ``settings.json`` must be installable by name.

        The converters look tools up by the program name found in the command
        template, so the lookup table has to be keyed by that name.
        """
        command = apt_manager.get_install_command(tool)

        assert command is not None
        assert command.startswith("sudo apt install ")

    @pytest.mark.parametrize(
        ("tool", "package"),
        [
            pytest.param("convert", "imagemagick", id="convert-from-imagemagick"),
            pytest.param("ar", "binutils", id="ar-from-binutils"),
            pytest.param("lzma", "xz-utils", id="lzma-from-xz-utils"),
        ],
    )
    def test_tools_named_differently_from_their_package_resolve_to_it(
        self, apt_manager: DependencyManager, tool: str, package: str
    ) -> None:
        """The image converter runs ``convert`` but ships in ``imagemagick``."""
        assert apt_manager.get_install_command(tool) == f"sudo apt install {package}"


class TestGetInstallInstructions:
    """``get_install_instructions`` explains how to obtain a missing tool."""

    def test_installed_tool_needs_no_instructions(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """An available tool yields ``None``."""
        system_tools.install("ffmpeg")

        assert apt_manager.get_install_instructions("ffmpeg") is None

    def test_installed_tool_is_not_resolved_against_the_package_manager(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """Only the tool itself is searched when it is already installed."""
        system_tools.install("ffmpeg")

        apt_manager.get_install_instructions("ffmpeg")

        assert system_tools.lookups == ["ffmpeg"]

    def test_installed_tool_without_a_package_entry_still_needs_no_instructions(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """Support in the table is irrelevant for tools that are present."""
        system_tools.install("python3")

        assert apt_manager.get_install_instructions("python3") is None

    def test_missing_tool_gets_the_install_command(
        self, apt_manager: DependencyManager
    ) -> None:
        """A missing, supported tool is answered with the manager's command."""
        assert (
            apt_manager.get_install_instructions("pandoc") == "sudo apt install pandoc"
        )

    def test_missing_unsupported_tool_gets_the_manual_installation_message(
        self, apt_manager: DependencyManager
    ) -> None:
        """Tools outside the table fall back to the manual message."""
        instructions = apt_manager.get_install_instructions("mystery-tool")

        assert instructions == (
            "No installation instructions available. "
            "Please install 'mystery-tool' manually."
        )

    def test_missing_supported_tool_without_a_manager_gets_the_manual_message(
        self, system_tools: SystemTools, context: AppContext
    ) -> None:
        """Without a package manager even supported tools need manual steps."""
        instructions = DependencyManager(
            context.logger, context.text
        ).get_install_instructions("ffmpeg")

        assert instructions == (
            "No installation instructions available. "
            "Please install 'ffmpeg' manually."
        )

    def test_result_is_cached_per_instance(
        self, apt_manager: DependencyManager, system_tools: SystemTools
    ) -> None:
        """A second request does not search the system again."""
        first = apt_manager.get_install_instructions("ffmpeg")
        lookups_after_first_call = list(system_tools.lookups)
        second = apt_manager.get_install_instructions("ffmpeg")

        assert first == second == "sudo apt install ffmpeg"
        assert system_tools.lookups == lookups_after_first_call
        assert DependencyManager.get_install_instructions.cache_info().hits == 1

    def test_missing_convert_gets_the_imagemagick_install_command(
        self, apt_manager: DependencyManager
    ) -> None:
        """The image converter template runs ``convert``; it must be installable."""
        assert (
            apt_manager.get_install_instructions("convert")
            == "sudo apt install imagemagick"
        )


class TestGetPackageName:
    """``_get_package_name`` selects the package for the detected manager."""

    @pytest.mark.parametrize(
        ("manager_name", "dependency", "expected"),
        [
            pytest.param("apt", "7z", "p7zip-full", id="default-name"),
            pytest.param("dnf", "7z", "p7zip", id="manager-specific-name"),
            pytest.param("emerge", "7z", "app-arch/p7zip", id="category-name"),
            pytest.param(
                "flatpak", "ebook-convert", "com.calibre_ebook.calibre", id="app-id"
            ),
            pytest.param("snap", "zip", "zip", id="default-only-entry"),
        ],
    )
    def test_manager_entry_wins_over_the_default(
        self, manager_name: str, dependency: str, expected: str, context: AppContext
    ) -> None:
        """A manager-specific name is preferred, the default is the fallback."""
        manager = DependencyManager(context.logger, context.text)
        manager._detected_manager = manager_name

        assert manager._get_package_name(dependency) == expected

    def test_default_is_used_when_no_manager_was_detected(
        self, context: AppContext
    ) -> None:
        """Without a detected manager the default package name applies."""
        assert (
            DependencyManager(context.logger, context.text)._get_package_name("7z")
            == "p7zip-full"
        )

    def test_unknown_dependency_is_returned_as_its_own_package_name(
        self, context: AppContext
    ) -> None:
        """Tools outside the table are assumed to be packaged under their name."""
        manager = DependencyManager(context.logger, context.text)
        manager._detected_manager = "apt"

        assert manager._get_package_name("mystery-tool") == "mystery-tool"

    def test_entry_without_default_falls_back_to_the_dependency_name(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """An incomplete table entry still yields a usable package name."""
        monkeypatch.setitem(PACKAGE_NAMES, "custom-tool", {"apt": "custom-package"})
        manager = DependencyManager(context.logger, context.text)
        manager._detected_manager = "dnf"

        assert manager._get_package_name("custom-tool") == "custom-tool"

    def test_context_holds_a_dependency_manager(self, context: AppContext) -> None:
        """The instance shared through the context has the public interface."""
        assert isinstance(context.dependencies, DependencyManager)


class TestPackageTables:
    """Consistency of the static package-manager and package-name tables."""

    @pytest.mark.parametrize("name", list(PACKAGE_MANAGERS))
    def test_command_template_has_exactly_one_package_placeholder(
        self, name: str
    ) -> None:
        """Every template is filled with ``package`` and nothing else."""
        template = PACKAGE_MANAGERS[name]
        fields = [
            field_name
            for literal_text, field_name, format_spec, conversion in (
                string.Formatter().parse(template)
            )
            if field_name is not None
        ]

        assert fields == ["package"]
        assert "{package}" in template
        assert "sample-package" in template.format(package="sample-package")

    @pytest.mark.parametrize("dependency", sorted(PACKAGE_NAMES))
    def test_every_dependency_has_a_default_package_name(self, dependency: str) -> None:
        """The ``default`` entry guarantees an answer for every manager."""
        default = PACKAGE_NAMES[dependency].get("default")

        assert isinstance(default, str)
        assert default.strip()

    @pytest.mark.parametrize("dependency", sorted(PACKAGE_NAMES))
    def test_manager_keys_exist_in_the_manager_table(self, dependency: str) -> None:
        """A typo in a manager key would silently disable its override."""
        manager_keys = set(PACKAGE_NAMES[dependency]) - {"default"}

        assert manager_keys <= set(PACKAGE_MANAGERS)

    @pytest.mark.parametrize("dependency", sorted(PACKAGE_NAMES))
    def test_package_names_are_single_words(self, dependency: str) -> None:
        """Package names are non-empty and contain no whitespace."""
        for package_name in PACKAGE_NAMES[dependency].values():
            assert package_name == package_name.strip()
            assert package_name
            assert len(package_name.split()) == 1

    @pytest.mark.parametrize("name", list(PACKAGE_MANAGERS))
    def test_every_dependency_resolves_to_a_command_for_every_manager(
        self, name: str, context: AppContext
    ) -> None:
        """No dependency/manager combination produces a malformed command."""
        manager = DependencyManager(context.logger, context.text)
        manager._detected_manager = name
        prefix = PACKAGE_MANAGERS[name].split("{package}")[0]

        for dependency in PACKAGE_NAMES:
            command = manager.get_install_command(dependency)

            assert command is not None
            assert command.startswith(prefix)
            assert command != prefix
            assert "{" not in command
