"""Tests for the localisation helpers and the centralised message catalogue."""

import ast
import gettext
import importlib.util
import inspect
import locale
import os
import shutil
import string
import struct
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from simplyconvertfile import APP_ID, APP_URL
from simplyconvertfile import utils as utils_package
from simplyconvertfile.context import AppContext
from simplyconvertfile.utils.text import Text

text_module = importlib.import_module("simplyconvertfile.utils.text")

TEXT_SOURCE = Path(text_module.__file__)
SOURCE_ROOT = TEXT_SOURCE.parent.parent
PACKAGE_PO_DIR = str(SOURCE_ROOT / "po")
PO_FILES = sorted((SOURCE_ROOT / "po").glob("*.po"))
SYSTEM_LOCALE_DIR = "/usr/share/locale"
EXPECTED_GROUPS = {
    "UI",
    "Validation",
    "Conversion",
    "Errors",
    "Operations",
    "Notifications",
    "Security",
    "CLI",
}
MO_MAGIC_NUMBER = 0x950412DE


def collect_messages() -> List[Tuple[str, str, str]]:
    """Collect every message constant of ``Text`` with its group and name.

    Returns:
        List[Tuple[str, str, str]]: ``(group, name, message)`` tuples.
    """
    collected = []
    for group_name, group in vars(Text).items():
        if not inspect.isclass(group):
            continue
        for name, message in vars(group).items():
            if not name.startswith("_"):
                collected.append((group_name, name, message))
    return collected


MESSAGE_PARAMS = [
    pytest.param(group, name, message, id=f"{group}.{name}")
    for group, name, message in collect_messages()
]


def placeholder_names(message: str) -> List[str]:
    """List the replacement fields of a ``str.format`` template.

    Args:
        message: Template to inspect.

    Returns:
        List[str]: Field names in order of appearance.
    """
    return [
        field_name
        for literal_text, field_name, format_spec, conversion in (
            string.Formatter().parse(message)
        )
        if field_name is not None
    ]


def dotted_name(node: ast.AST) -> List[str]:
    """Flatten an attribute chain such as ``text.UI.TITLE`` into its parts.

    Args:
        node: Expression node to flatten.

    Returns:
        List[str]: Names from the leftmost to the rightmost one.
    """
    parts: List[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def find_message_reference(node: ast.AST) -> Optional[Tuple[str, str]]:
    """Return ``(group, name)`` when an expression reads a ``text`` constant.

    Args:
        node: Expression node, for example ``text.Errors.MISSING_TOOL_MESSAGE``.

    Returns:
        Optional[Tuple[str, str]]: The group and constant name, or ``None``.
    """
    parts = dotted_name(node)
    for index in range(len(parts) - 2):
        if parts[index] in ("text", "Text") and parts[index + 1] in EXPECTED_GROUPS:
            return parts[index + 1], parts[index + 2]
    return None


def parse_application_sources() -> Iterator[Tuple[str, ast.AST]]:
    """Parse every application module except the message catalogue itself.

    Yields:
        Tuple[str, ast.AST]: Path relative to the package and the parsed module.
    """
    for source_file in sorted(SOURCE_ROOT.rglob("*.py")):
        if source_file == TEXT_SOURCE:
            continue
        yield (
            str(source_file.relative_to(SOURCE_ROOT)),
            ast.parse(source_file.read_text(encoding="utf-8")),
        )


def build_mo(translations: Dict[str, str]) -> bytes:
    """Serialise translations into the binary GNU ``.mo`` format.

    Args:
        translations: Mapping of msgid to msgstr; an empty msgid is the header.

    Returns:
        bytes: Content of a ``.mo`` file that ``gettext`` can load.
    """
    entries = sorted(
        (msgid.encode("utf-8"), msgstr.encode("utf-8"))
        for msgid, msgstr in translations.items()
    )
    header_size = 28
    id_table_offset = header_size
    translation_table_offset = id_table_offset + len(entries) * 8
    strings_offset = translation_table_offset + len(entries) * 8

    ids_blob = b""
    translations_blob = b""
    id_slots: List[Tuple[int, int]] = []
    translation_slots: List[Tuple[int, int]] = []
    for msgid_bytes, msgstr_bytes in entries:
        id_slots.append((len(msgid_bytes), len(ids_blob)))
        ids_blob += msgid_bytes + b"\0"
        translation_slots.append((len(msgstr_bytes), len(translations_blob)))
        translations_blob += msgstr_bytes + b"\0"

    ids_start = strings_offset
    translations_start = ids_start + len(ids_blob)
    id_table = b"".join(
        struct.pack("<II", length, ids_start + offset) for length, offset in id_slots
    )
    translation_table = b"".join(
        struct.pack("<II", length, translations_start + offset)
        for length, offset in translation_slots
    )
    header = struct.pack(
        "<IIIIIII",
        MO_MAGIC_NUMBER,
        0,
        len(entries),
        id_table_offset,
        translation_table_offset,
        0,
        0,
    )
    return header + id_table + translation_table + ids_blob + translations_blob


def write_catalogue(locale_dir: Path, language: str, entries: Dict[str, str]) -> Path:
    """Write a compiled catalogue and a matching, older ``.po`` source.

    The ``.po`` file is written first so the ``.mo`` is never considered
    outdated and no ``msgfmt`` call is needed.

    Args:
        locale_dir: Directory that receives ``<language>.po`` and the ``.mo`` tree.
        language: Language code, for example ``"xx"``.
        entries: Translations to compile; the header is added automatically.

    Returns:
        Path: Location of the written ``.mo`` file.
    """
    locale_dir.mkdir(parents=True, exist_ok=True)
    po_file = locale_dir / f"{language}.po"
    po_file.write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")
    mo_dir = locale_dir / language / "LC_MESSAGES"
    mo_dir.mkdir(parents=True, exist_ok=True)
    mo_file = mo_dir / f"{APP_ID}.mo"
    header = {"": "Content-Type: text/plain; charset=UTF-8\n"}
    mo_file.write_bytes(build_mo({**header, **entries}))
    po_timestamp = po_file.stat().st_mtime_ns
    os.utime(mo_file, ns=(po_timestamp + 1_000_000, po_timestamp + 1_000_000))
    return mo_file


def execute_text_module(source: Path = TEXT_SOURCE) -> ModuleType:
    """Run a module-level copy of ``text.py`` under a throw-away module name.

    Args:
        source: Path of the ``text.py`` file to execute.

    Returns:
        ModuleType: The freshly executed module; it is not placed in ``sys.modules``.
    """
    spec = importlib.util.spec_from_file_location(
        "simplyconvertfile.utils._text_probe", source
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocaleProbe:
    """Runs the translation setup with gettext, the shell and the filesystem stubbed.

    Directory existence is simulated for chosen paths and every side effect is
    recorded instead of performed.
    """

    def __init__(self) -> None:
        """Start without recorded calls."""
        self.bind_calls: List[Tuple[str, Optional[str]]] = []
        self.textdomain_calls: List[Optional[str]] = []
        self.compile_calls: List[List[str]] = []
        self.created_directories: List[Path] = []
        self.locale_calls: List[Tuple[int, str]] = []

    def bindtextdomain(self, domain: str, localedir: Optional[str] = None) -> str:
        """Record a ``gettext.bindtextdomain`` call.

        Args:
            domain: Text domain being bound.
            localedir: Directory the domain is bound to.

        Returns:
            str: The directory, like the real function.
        """
        self.bind_calls.append((domain, localedir))
        return str(localedir)

    def textdomain(self, domain: Optional[str] = None) -> Optional[str]:
        """Record a ``gettext.textdomain`` call.

        Args:
            domain: Text domain being selected.

        Returns:
            Optional[str]: The domain, like the real function.
        """
        self.textdomain_calls.append(domain)
        return domain

    def setlocale(self, category: int, locale_name: str) -> str:
        """Record a ``locale.setlocale`` call.

        Args:
            category: Locale category being set.
            locale_name: Locale requested for the category.

        Returns:
            str: The locale name, like the real function.
        """
        self.locale_calls.append((category, locale_name))
        return locale_name

    def run_command(self, arguments: List[str], **keywords: Any) -> Any:
        """Record a ``subprocess.run`` call instead of starting a process.

        Args:
            arguments: Command line the module wanted to run.
            **keywords: Ignored ``subprocess.run`` options.

        Returns:
            subprocess.CompletedProcess: A successful result.
        """
        self.compile_calls.append([str(argument) for argument in arguments])
        return subprocess.CompletedProcess(arguments, 0)

    def run(
        self,
        directory_exists: Dict[str, bool],
        locale_error: bool = False,
        import_only: bool = False,
    ) -> ModuleType:
        """Run ``setup_translations`` with the stubs installed.

        Args:
            directory_exists: Simulated ``Path.is_dir`` answers keyed by path text.
            locale_error: Make ``locale.setlocale`` raise ``locale.Error``.
            import_only: Only execute a copy of the module, without calling
                ``setup_translations``.

        Returns:
            ModuleType: The module that was used.
        """
        original_is_dir = Path.is_dir
        original_glob = Path.glob

        def is_dir(path: Path) -> bool:
            """Answer from the simulation, falling back to the real check."""
            if str(path) in directory_exists:
                return directory_exists[str(path)]
            return original_is_dir(path)

        def glob(path: Path, pattern: str) -> Iterator[Path]:
            """List only directories that really exist."""
            if not os.path.isdir(path):
                return iter(())
            return original_glob(path, pattern)

        def make_directory(path: Path, *arguments: Any, **keywords: Any) -> None:
            """Record the directory instead of creating it."""
            self.created_directories.append(path)

        def failing_setlocale(*arguments: Any) -> str:
            """Behave like an unsupported system locale."""
            raise locale.Error("unsupported locale setting")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(gettext, "bindtextdomain", self.bindtextdomain)
            patch.setattr(gettext, "textdomain", self.textdomain)
            patch.setattr(subprocess, "run", self.run_command)
            patch.setattr(Path, "is_dir", is_dir)
            patch.setattr(Path, "glob", glob)
            patch.setattr(Path, "mkdir", make_directory)
            patch.setattr(
                locale,
                "setlocale",
                failing_setlocale if locale_error else self.setlocale,
            )
            if import_only:
                return execute_text_module()
            text_module.setup_translations()
            return text_module


@pytest.fixture
def restore_gettext_binding() -> Iterator[None]:
    """Put the real gettext domain binding back after a test changed it.

    Yields:
        None: Control returns to the test.
    """
    original_dir = gettext.bindtextdomain(APP_ID)
    original_domain = gettext.textdomain()
    yield
    gettext.bindtextdomain(APP_ID, original_dir)
    gettext.textdomain(original_domain)


class TestMessageCatalogue:
    """Checks that apply to every constant of the ``Text`` class."""

    def test_all_expected_groups_exist(self) -> None:
        """Every group the application reads from is present."""
        groups = {
            name for name, member in vars(Text).items() if inspect.isclass(member)
        }

        assert EXPECTED_GROUPS <= groups

    def test_context_holds_a_text_instance(self, context: AppContext) -> None:
        """The application context carries the translated messages."""
        assert isinstance(context.text, Text)

    def test_text_instance_exposes_the_same_groups(self) -> None:
        """An instance has one group per class group with the same constants."""
        english = Text(translate=lambda message: message)

        for group_name, name, message in collect_messages():
            assert getattr(getattr(english, group_name), name) == message
        for group_name in EXPECTED_GROUPS:
            assert hasattr(english, group_name)

    @pytest.mark.parametrize(("group", "name", "message"), MESSAGE_PARAMS)
    def test_message_is_a_non_empty_string(
        self, group: str, name: str, message: Any
    ) -> None:
        """Every constant is text with visible content."""
        assert isinstance(message, str)
        assert message.strip()

    @pytest.mark.parametrize(("group", "name", "message"), MESSAGE_PARAMS)
    def test_message_uses_only_named_placeholders(
        self, group: str, name: str, message: str
    ) -> None:
        """Messages are formatted with keywords, never with positions."""
        assert all(field.isidentifier() for field in placeholder_names(message))

    @pytest.mark.parametrize(("group", "name", "message"), MESSAGE_PARAMS)
    def test_message_can_be_formatted_with_exactly_its_placeholders(
        self, group: str, name: str, message: str
    ) -> None:
        """Supplying one value per placeholder renders a complete message."""
        values = {field: f"<{field}>" for field in placeholder_names(message)}

        rendered = message.format(**values)

        assert all(value in rendered for value in values.values())
        if not values:
            assert rendered == message
        assert "{" not in rendered
        assert "}" not in rendered

    def test_documented_examples_render_as_in_the_class_docstring(self) -> None:
        """The examples shown in ``Text`` match the English messages."""
        english = Text(translate=lambda message: message)
        rendered = english.Validation.FILE_NOT_FOUND_MESSAGE.format(
            path="/tmp/test.jpg"
        )

        assert english.UI.APPLICATION_TITLE == "File Converter"
        assert rendered == "File not found:\n/tmp/test.jpg\n\nCheck if the file exists."

    def test_github_link_message_takes_the_project_url(self) -> None:
        """The link message is a template that ``main`` fills with the address."""
        message = Text.CLI.GITHUB_LINK_MESSAGE.format(url=APP_URL)

        assert message == f"For more info, visit {APP_URL}"

    def test_application_modules_only_reference_existing_constants(self) -> None:
        """A typo in ``text.<Group>.<NAME>`` would raise at runtime."""
        missing = []
        for relative_path, tree in parse_application_sources():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Attribute):
                    continue
                reference = find_message_reference(node)
                if reference is None:
                    continue
                group, name = reference
                if not hasattr(getattr(Text, group), name):
                    missing.append(f"{relative_path}:{node.lineno} {group}.{name}")

        assert missing == []

    def test_format_calls_pass_exactly_the_declared_placeholders(self) -> None:
        """Every direct ``text.<Group>.<NAME>.format(...)`` call matches its message."""
        problems = []
        for relative_path, tree in parse_application_sources():
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "format"
                ):
                    continue
                reference = find_message_reference(node.func.value)
                if reference is None or any(
                    keyword.arg is None for keyword in node.keywords
                ):
                    continue
                group, name = reference
                message = getattr(getattr(Text, group), name)
                expected = set(placeholder_names(message))
                given = {keyword.arg for keyword in node.keywords}
                if node.args or given != expected:
                    problems.append(
                        f"{relative_path}:{node.lineno} {group}.{name} "
                        f"expects {sorted(expected)}, gets {sorted(given)} "
                        f"and {len(node.args)} positional"
                    )

        assert problems == []


class TestPackageExports:
    """The ``simplyconvertfile.utils`` package no longer builds shared objects."""

    def test_package_exports_no_names(self) -> None:
        """Importing the package exposes no ``__all__`` and no service objects."""
        assert not hasattr(utils_package, "__all__")
        assert not hasattr(utils_package, "dependency_manager")

    def test_text_attribute_is_the_submodule(self) -> None:
        """``utils.text`` is the module, not a message object."""
        assert utils_package.text is text_module
        assert isinstance(text_module, ModuleType)
        assert not hasattr(text_module, "text")


class TestTranslateMarker:
    """Behaviour of the ``_`` marker."""

    @pytest.mark.parametrize(
        "message",
        [
            pytest.param("A message nobody translated", id="plain"),
            pytest.param("Needs {placeholder}", id="with-placeholder"),
            pytest.param("First line\nSecond line", id="multiline"),
            pytest.param("Zażółć gęślą jaźń ✓", id="unicode"),
        ],
    )
    def test_message_is_returned_unchanged(self, message: str) -> None:
        """The marker only flags a message for extraction."""
        assert text_module._(message) == message

    def test_catalogue_is_not_consulted(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        restore_gettext_binding: None,
    ) -> None:
        """Even with a matching catalogue the marker leaves the message alone."""
        write_catalogue(tmp_path / "locales", "xx", {"Cancel": "Abbrechen"})
        gettext.bindtextdomain(APP_ID, str(tmp_path / "locales"))
        gettext.textdomain(APP_ID)
        monkeypatch.setenv("LANGUAGE", "xx")

        assert text_module._("Cancel") == "Cancel"


class TestShippedTranslations:
    """The catalogues that come with the application."""

    @pytest.mark.skipif(shutil.which("msgfmt") is None, reason="needs msgfmt")
    @pytest.mark.parametrize("po_file", PO_FILES, ids=lambda po_file: po_file.stem)
    def test_error_window_buttons_have_their_own_shortcut(
        self, po_file: Path, tmp_path: Path
    ) -> None:
        """Every button of a window answers to a different Alt+letter."""
        mo_file = tmp_path / "messages.mo"
        subprocess.run(["msgfmt", "-o", str(mo_file), str(po_file)], check=True)
        with mo_file.open("rb") as catalogue:
            buttons = Text(translate=gettext.GNUTranslations(catalogue).gettext).UI

        windows = [
            [
                buttons.COPY_ERROR_BUTTON_LABEL,
                buttons.REPORT_ERROR_BUTTON_LABEL,
                buttons.OK_BUTTON_LABEL,
            ],
            [
                buttons.COPY_ERROR_BUTTON_LABEL,
                buttons.REPORT_ERROR_BUTTON_LABEL,
                buttons.CLOSE_BUTTON_LABEL,
            ],
            [buttons.COPY_COMMAND_BUTTON_LABEL, buttons.CLOSE_BUTTON_LABEL],
        ]
        for labels in windows:
            letters = [label.partition("_")[2][:1].lower() for label in labels]
            assert all(letter.isalpha() for letter in letters), labels
            assert len(set(letters)) == len(labels), labels


class TestTextTranslation:
    """``Text`` translates its constants when an instance is created."""

    @pytest.fixture
    def catalogue_dir(self, tmp_path: Path) -> Path:
        """Write a German-like catalogue for the language ``xx``.

        Args:
            tmp_path: Per-test directory.

        Returns:
            Path: Directory holding the compiled catalogue.
        """
        progress_label = "Converting\n{file} to {extension}"
        locale_dir = tmp_path / "po"
        write_catalogue(
            locale_dir,
            "xx",
            {
                "Cancel": "Abbrechen",
                progress_label: "Konvertiere\n{file} nach {extension}",
                "For more info, visit {url}": "Mehr Infos: {url}",
            },
        )
        return locale_dir

    @pytest.fixture
    def translated(self, catalogue_dir: Path) -> Text:
        """Build a ``Text`` that translates with the ``xx`` catalogue.

        Args:
            catalogue_dir: Directory holding the compiled catalogue.

        Returns:
            Text: Translated messages.
        """
        translation = gettext.translation(APP_ID, str(catalogue_dir), languages=["xx"])
        return Text(translate=translation.gettext)

    def test_constants_use_the_given_catalogue(self, translated: Text) -> None:
        """Strings found in the catalogue are translated, the rest stay English."""
        assert translated.UI.CANCEL_BUTTON_LABEL == "Abbrechen"
        assert translated.UI.OK_BUTTON_LABEL == "_OK"

    def test_translated_link_message_is_filled_with_the_url(
        self, translated: Text
    ) -> None:
        """The URL is substituted into the translated link message."""
        message = translated.CLI.GITHUB_LINK_MESSAGE.format(url=APP_URL)

        assert message == f"Mehr Infos: {APP_URL}"

    def test_translated_template_keeps_its_placeholders(self, translated: Text) -> None:
        """A translated template is formatted exactly like the English one."""
        rendered = translated.UI.CONVERSION_PROGRESS_LABEL.format(
            file="a.jpg", extension="png"
        )

        assert rendered == "Konvertiere\na.jpg nach png"

    def test_creating_an_instance_leaves_the_class_untouched(
        self, translated: Text
    ) -> None:
        """Translating never changes the English messages kept on the class."""
        assert translated.UI.CANCEL_BUTTON_LABEL == "Abbrechen"
        assert Text.UI.CANCEL_BUTTON_LABEL == "Cancel"

    def test_instances_translate_independently(self, translated: Text) -> None:
        """Another instance with another translate function is not affected."""
        shouting = Text(translate=str.upper)

        assert shouting.UI.CANCEL_BUTTON_LABEL == "CANCEL"
        assert translated.UI.CANCEL_BUTTON_LABEL == "Abbrechen"

    def test_private_names_are_not_copied(self, translated: Text) -> None:
        """Only the public constants of a group become attributes."""
        private_names = [name for name in vars(translated.UI) if name.startswith("_")]

        assert private_names == ["__doc__"]
        assert translated.UI.__doc__ == Text.UI.__doc__

    def test_default_translation_uses_the_bound_catalogue(
        self,
        catalogue_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        restore_gettext_binding: None,
    ) -> None:
        """Without a ``translate`` argument gettext supplies the translations."""
        gettext.bindtextdomain(APP_ID, str(catalogue_dir))
        gettext.textdomain(APP_ID)
        monkeypatch.setenv("LANGUAGE", "xx")

        assert Text().UI.CANCEL_BUTTON_LABEL == "Abbrechen"

    def test_the_catalogue_is_searched_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every message is translated with the same catalogue."""
        find_catalogue = MagicMock(name="find", side_effect=gettext.find)
        monkeypatch.setattr(gettext, "find", find_catalogue)

        Text()

        find_catalogue.assert_called_once()

    def test_default_translation_keeps_english_for_other_languages(
        self,
        catalogue_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        restore_gettext_binding: None,
    ) -> None:
        """A catalogue for another language is not applied."""
        gettext.bindtextdomain(APP_ID, str(catalogue_dir))
        gettext.textdomain(APP_ID)
        monkeypatch.setenv("LANGUAGE", "en")

        assert Text().UI.CANCEL_BUTTON_LABEL == "Cancel"


class TestImportHasNoSideEffects:
    """Loading the module neither binds gettext nor touches the system."""

    def test_nothing_is_bound_compiled_or_localised(self) -> None:
        """Only ``setup_translations`` may bind, compile or set the locale."""
        probe = LocaleProbe()

        probe.run({}, import_only=True)

        assert probe.bind_calls == []
        assert probe.textdomain_calls == []
        assert probe.compile_calls == []
        assert probe.created_directories == []
        assert probe.locale_calls == []


def write_po_files(po_dir: Path, *languages: str) -> List[Path]:
    """Create minimal ``.po`` files.

    Args:
        po_dir: Directory that receives the files.
        *languages: Language codes used as file names.

    Returns:
        List[Path]: Paths of the created ``.po`` files.
    """
    po_dir.mkdir(parents=True, exist_ok=True)
    created = []
    for language in languages:
        po_file = po_dir / f"{language}.po"
        po_file.write_text(f'msgid ""\nmsgstr ""\n"Language: {language}\\n"\n')
        created.append(po_file)
    return created


def mo_path(po_dir: Path, language: str) -> Path:
    """Return where ``_compile_po_files`` writes the catalogue of a language.

    Args:
        po_dir: Directory holding the ``.po`` files.
        language: Language code.

    Returns:
        Path: Expected ``.mo`` location.
    """
    return po_dir / language / "LC_MESSAGES" / f"{APP_ID}.mo"


def set_modification_time(path: Path, seconds_offset: int, reference: Path) -> None:
    """Set a file's mtime relative to another file's mtime.

    Args:
        path: File to change.
        seconds_offset: Seconds added to the reference time (may be negative).
        reference: File whose modification time is the starting point.
    """
    reference_ns = reference.stat().st_mtime_ns
    target_ns = reference_ns + seconds_offset * 1_000_000_000
    os.utime(path, ns=(target_ns, target_ns))


class TestCompilePoFiles:
    """Behaviour of ``_compile_po_files`` against a fake ``msgfmt``."""

    @pytest.fixture
    def msgfmt_log(self, tmp_path: Path, fake_bin: Callable[[str, str], Path]) -> Path:
        """Install a fake ``msgfmt`` that logs its arguments and writes the output.

        Args:
            tmp_path: Per-test directory.
            fake_bin: Foundation fixture that creates tools on ``PATH``.

        Returns:
            Path: File that receives one tab-separated line per invocation.
        """
        log_file = tmp_path / "msgfmt.log"
        fake_bin(
            "msgfmt",
            f"printf '%s\\t' \"$@\" >> '{log_file}'\n"
            f"printf '\\n' >> '{log_file}'\n"
            "printf 'compiled' > \"$2\"",
        )
        return log_file

    @staticmethod
    def invocations(log_file: Path) -> List[List[str]]:
        """Read back the arguments of every fake ``msgfmt`` run.

        Args:
            log_file: Log written by the fake tool.

        Returns:
            List[List[str]]: One argument list per invocation.
        """
        if not log_file.exists():
            return []
        return [
            line.rstrip("\t").split("\t") for line in log_file.read_text().splitlines()
        ]

    def test_compiles_every_po_file_when_no_catalogue_exists(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """Each ``.po`` is compiled into ``<lang>/LC_MESSAGES/<app>.mo``."""
        po_dir = tmp_path / "po"
        po_files = write_po_files(po_dir, "de", "pt_BR", "fr")

        text_module._compile_po_files(po_dir)

        for po_file in po_files:
            assert mo_path(po_dir, po_file.stem).read_text() == "compiled"
        assert sorted(self.invocations(msgfmt_log)) == sorted(
            ["-o", str(mo_path(po_dir, po_file.stem)), str(po_file)]
            for po_file in po_files
        )

    def test_creates_the_catalogue_directories(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """Missing ``<lang>/LC_MESSAGES`` directories are created on demand."""
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        text_module._compile_po_files(po_dir)

        assert (po_dir / "de" / "LC_MESSAGES").is_dir()

    def test_catalogue_name_follows_the_application_id(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """The compiled file is called ``simplyconvertfile.mo``."""
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        text_module._compile_po_files(po_dir)

        assert (po_dir / "de" / "LC_MESSAGES" / "simplyconvertfile.mo").is_file()

    def test_recompiles_when_the_catalogue_is_older_than_the_po_file(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """A newer ``.po`` triggers a rebuild of the ``.mo``."""
        po_dir = tmp_path / "po"
        (po_file,) = write_po_files(po_dir, "de")
        mo_file = mo_path(po_dir, "de")
        mo_file.parent.mkdir(parents=True)
        mo_file.write_text("stale")
        set_modification_time(mo_file, -100, reference=po_file)

        text_module._compile_po_files(po_dir)

        assert mo_file.read_text() == "compiled"
        assert len(self.invocations(msgfmt_log)) == 1

    def test_skips_a_catalogue_that_is_newer_than_the_po_file(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """An up-to-date ``.mo`` is left alone and ``msgfmt`` is not started."""
        po_dir = tmp_path / "po"
        (po_file,) = write_po_files(po_dir, "de")
        mo_file = mo_path(po_dir, "de")
        mo_file.parent.mkdir(parents=True)
        mo_file.write_text("fresh")
        set_modification_time(mo_file, 100, reference=po_file)

        text_module._compile_po_files(po_dir)

        assert mo_file.read_text() == "fresh"
        assert self.invocations(msgfmt_log) == []

    def test_skips_a_catalogue_with_the_same_timestamp_as_the_po_file(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """Equal modification times count as up to date."""
        po_dir = tmp_path / "po"
        (po_file,) = write_po_files(po_dir, "de")
        mo_file = mo_path(po_dir, "de")
        mo_file.parent.mkdir(parents=True)
        mo_file.write_text("fresh")
        set_modification_time(mo_file, 0, reference=po_file)

        text_module._compile_po_files(po_dir)

        assert mo_file.read_text() == "fresh"
        assert self.invocations(msgfmt_log) == []

    def test_only_outdated_catalogues_are_recompiled(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """Languages are judged independently."""
        po_dir = tmp_path / "po"
        stale_po, fresh_po = write_po_files(po_dir, "de", "fr")
        for language, po_file, offset in (
            ("de", stale_po, -100),
            ("fr", fresh_po, 100),
        ):
            mo_file = mo_path(po_dir, language)
            mo_file.parent.mkdir(parents=True)
            mo_file.write_text("existing")
            set_modification_time(mo_file, offset, reference=po_file)

        text_module._compile_po_files(po_dir)

        assert mo_path(po_dir, "de").read_text() == "compiled"
        assert mo_path(po_dir, "fr").read_text() == "existing"
        assert len(self.invocations(msgfmt_log)) == 1

    def test_files_that_are_not_po_files_are_ignored(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """Templates, compiled catalogues and notes are never compiled."""
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")
        for ignored in ("template.pot", "old.mo", "notes.txt", "backup.po.bak"):
            (po_dir / ignored).write_text("ignored")

        text_module._compile_po_files(po_dir)

        assert [call[2] for call in self.invocations(msgfmt_log)] == [
            str(po_dir / "de.po")
        ]

    def test_directory_without_po_files_is_left_untouched(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """No catalogue directories appear when there is nothing to compile."""
        po_dir = tmp_path / "po"
        po_dir.mkdir()

        text_module._compile_po_files(po_dir)

        assert list(po_dir.iterdir()) == []
        assert self.invocations(msgfmt_log) == []

    def test_msgfmt_output_is_captured(
        self,
        tmp_path: Path,
        fake_bin: Callable[[str, str], Path],
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Whatever ``msgfmt`` prints never reaches the terminal."""
        fake_bin("msgfmt", 'echo "to stdout"\necho "to stderr" >&2\nprintf x > "$2"')
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        text_module._compile_po_files(po_dir)

        captured = capfd.readouterr()
        assert captured.out == ""
        assert captured.err == ""

    def test_missing_msgfmt_is_tolerated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without ``msgfmt`` nothing is compiled and nothing is raised."""
        empty_path = tmp_path / "empty-path"
        empty_path.mkdir()
        monkeypatch.setenv("PATH", str(empty_path))
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de", "fr")

        text_module._compile_po_files(po_dir)

        assert not mo_path(po_dir, "de").exists()
        assert not mo_path(po_dir, "fr").exists()

    def test_non_executable_msgfmt_is_tolerated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A ``msgfmt`` that cannot be started raises ``OSError``, which is ignored."""
        broken_path = tmp_path / "broken-path"
        broken_path.mkdir()
        broken_tool = broken_path / "msgfmt"
        broken_tool.write_text("#!/bin/sh\nexit 0\n")
        broken_tool.chmod(0o644)
        monkeypatch.setenv("PATH", str(broken_path))
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        text_module._compile_po_files(po_dir)

        assert not mo_path(po_dir, "de").exists()

    def test_failing_msgfmt_is_tolerated(
        self, tmp_path: Path, fake_bin: Callable[[str, str], Path]
    ) -> None:
        """A non-zero exit status is swallowed and leaves no catalogue."""
        fake_bin("msgfmt", "echo 'syntax error' >&2\nexit 1")
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        text_module._compile_po_files(po_dir)

        assert not mo_path(po_dir, "de").exists()

    def test_one_failing_catalogue_does_not_stop_the_others(
        self, tmp_path: Path, fake_bin: Callable[[str, str], Path]
    ) -> None:
        """The loop continues after a failed compilation."""
        fake_bin("msgfmt", 'case "$3" in *broken.po) exit 1;; esac\nprintf ok > "$2"')
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "broken", "good", "other")

        text_module._compile_po_files(po_dir)

        assert not mo_path(po_dir, "broken").exists()
        assert mo_path(po_dir, "good").read_text() == "ok"
        assert mo_path(po_dir, "other").read_text() == "ok"

    def test_unwritable_directory_is_tolerated(
        self, tmp_path: Path, msgfmt_log: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A directory that cannot be created is skipped without calling msgfmt."""
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de")

        def deny_directory_creation(
            path: Path, *arguments: Any, **keywords: Any
        ) -> None:
            """Behave like a read-only file system."""
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(Path, "mkdir", deny_directory_creation)

        text_module._compile_po_files(po_dir)

        assert self.invocations(msgfmt_log) == []
        assert not mo_path(po_dir, "de").exists()

    def test_catalogue_directory_blocked_by_a_file_is_tolerated(
        self, tmp_path: Path, msgfmt_log: Path
    ) -> None:
        """A regular file where ``<lang>`` should be a directory does not raise."""
        po_dir = tmp_path / "po"
        write_po_files(po_dir, "de", "fr")
        (po_dir / "de").write_text("not a directory")

        text_module._compile_po_files(po_dir)

        assert (po_dir / "de").read_text() == "not a directory"
        assert mo_path(po_dir, "fr").read_text() == "compiled"


class TestLocaleDirectorySelection:
    """The first existing locale directory is compiled and bound to the domain."""

    @pytest.fixture
    def user_locale_dir(self, isolated_home: Path) -> Path:
        """Return the legacy per-user locale directory of the isolated home.

        Args:
            isolated_home: Per-test home directory.

        Returns:
            Path: ``~/.local/share/locale`` (not created).
        """
        return isolated_home / ".local" / "share" / "locale"

    def test_candidates_are_listed_in_priority_order(
        self, user_locale_dir: Path
    ) -> None:
        """Package ``po``, system locale directory, then the user directory."""
        assert text_module.get_locale_directories() == [
            PACKAGE_PO_DIR,
            SYSTEM_LOCALE_DIR,
            str(user_locale_dir),
        ]

    def test_home_directory_is_resolved_when_the_list_is_built(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The legacy directory follows the home that is active at the call."""
        first_home = tmp_path / "first"
        second_home = tmp_path / "second"

        monkeypatch.setenv("HOME", str(first_home))
        first_user_dir = text_module.get_locale_directories()[2]
        monkeypatch.setenv("HOME", str(second_home))
        second_user_dir = text_module.get_locale_directories()[2]

        assert first_user_dir == str(first_home / ".local" / "share" / "locale")
        assert second_user_dir == str(second_home / ".local" / "share" / "locale")

    def test_setup_binds_the_package_catalogues(
        self, restore_gettext_binding: None
    ) -> None:
        """In this checkout the ``po`` directory next to the code is bound."""
        text_module.setup_translations()

        assert gettext.bindtextdomain(APP_ID) == PACKAGE_PO_DIR
        assert gettext.textdomain() == APP_ID

    def test_system_locale_is_applied_from_the_environment(
        self, user_locale_dir: Path
    ) -> None:
        """An empty locale name asks ``setlocale`` to use the environment."""
        probe = LocaleProbe()

        probe.run({})

        assert probe.locale_calls == [(locale.LC_ALL, "")]

    @pytest.mark.parametrize(
        ("package_exists", "system_exists", "user_exists", "expected_dir"),
        [
            pytest.param(True, True, True, "package", id="all-exist"),
            pytest.param(True, False, False, "package", id="only-package"),
            pytest.param(True, False, True, "package", id="package-and-user"),
            pytest.param(False, True, True, "system", id="system-and-user"),
            pytest.param(False, True, False, "system", id="only-system"),
            pytest.param(False, False, True, "user", id="only-user"),
            pytest.param(False, False, False, "package", id="none-exist"),
        ],
    )
    def test_binds_the_first_existing_directory(
        self,
        user_locale_dir: Path,
        package_exists: bool,
        system_exists: bool,
        user_exists: bool,
        expected_dir: str,
    ) -> None:
        """The domain is bound once, to the first candidate that is a directory."""
        probe = LocaleProbe()
        expected_paths = {
            "package": PACKAGE_PO_DIR,
            "system": SYSTEM_LOCALE_DIR,
            "user": str(user_locale_dir),
        }

        probe.run(
            {
                PACKAGE_PO_DIR: package_exists,
                SYSTEM_LOCALE_DIR: system_exists,
                str(user_locale_dir): user_exists,
            }
        )

        assert probe.bind_calls == [(APP_ID, expected_paths[expected_dir])]
        assert probe.textdomain_calls == [APP_ID]

    def test_only_the_chosen_directory_is_compiled(self, user_locale_dir: Path) -> None:
        """Catalogues in lower-priority directories are not touched."""
        write_po_files(user_locale_dir, "de")
        probe = LocaleProbe()

        probe.run({PACKAGE_PO_DIR: False, SYSTEM_LOCALE_DIR: True})

        compiled_sources = [Path(call[3]) for call in probe.compile_calls]
        assert user_locale_dir / "de.po" not in compiled_sources

    def test_chosen_directory_is_compiled_before_binding(
        self, user_locale_dir: Path
    ) -> None:
        """A user directory holding ``.po`` files gets its catalogues built."""
        (po_file,) = write_po_files(user_locale_dir, "de")
        probe = LocaleProbe()

        probe.run({PACKAGE_PO_DIR: False, SYSTEM_LOCALE_DIR: False})

        assert probe.compile_calls == [
            [
                "msgfmt",
                "-o",
                str(mo_path(user_locale_dir, "de")),
                str(po_file),
            ]
        ]
        assert probe.created_directories == [mo_path(user_locale_dir, "de").parent]
        assert probe.bind_calls == [(APP_ID, str(user_locale_dir))]

    def test_unsupported_system_locale_does_not_break_the_setup(
        self, user_locale_dir: Path
    ) -> None:
        """``locale.Error`` from ``setlocale`` is ignored."""
        probe = LocaleProbe()

        probe.run({}, locale_error=True)

        assert probe.bind_calls == [(APP_ID, PACKAGE_PO_DIR)]
        assert probe.textdomain_calls == [APP_ID]
