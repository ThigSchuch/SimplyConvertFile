"""Dialog that edits the user settings through a form."""

import json
import os
import shutil
from typing import Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")

from simplyconvertfile.config.schema import (
    COMMENT_KEY_PREFIX,
    SettingsIssue,
    remove_invalid_entries,
    validate_settings,
)
from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.commands import CommandTemplate

from .gi import GLib, Gtk
from .keyboard import close_on_shortcuts

WINDOW_WIDTH = 640
WINDOW_HEIGHT = 520
SPACING = 8
MAXIMUM_NUMBER = 9999
COMMAND_HEIGHT = 60
FORMAT_SEPARATOR = ","
# Makes the multi-line command input look like the single-line ones in any theme.
COMMAND_CSS = b"""
scrolledwindow {
    background-color: alpha(@theme_fg_color, 0.06);
    border-radius: 12px;
    padding: 8px 12px;
}
textview, textview text {
    background-color: transparent;
}
"""
RULE_FIELD_COUNT = 4

GENERAL_FLAGS = (
    ("auto_update_settings", "AUTO_UPDATE_LABEL"),
    ("preselect_format_by_usage", "PRESELECT_FORMAT_LABEL"),
    ("use_canonical_formats", "CANONICAL_FORMATS_LABEL"),
    ("allow_dangerous_commands", "DANGEROUS_COMMANDS_LABEL"),
)
GENERAL_NUMBERS = (
    ("settings_check_interval_days", "CHECK_INTERVAL_LABEL"),
    ("directory_creation_threshold", "FOLDER_THRESHOLD_LABEL"),
)
GENERAL_TEXTS = (("output_directory_name", "FOLDER_NAME_LABEL"),)
NOTIFICATION_FLAGS = (
    ("enabled", "NOTIFICATIONS_ENABLED_LABEL"),
    ("on_start", "ON_START_LABEL"),
    ("on_success", "ON_SUCCESS_LABEL"),
    ("on_failure", "ON_FAILURE_LABEL"),
    ("on_cancel", "ON_CANCEL_LABEL"),
    ("on_batch_start", "ON_BATCH_START_LABEL"),
    ("on_batch_finish", "ON_BATCH_FINISH_LABEL"),
    ("on_batch_cancel", "ON_BATCH_CANCEL_LABEL"),
    ("on_batch_step_start", "ON_BATCH_STEP_START_LABEL"),
    ("on_batch_step_success", "ON_BATCH_STEP_SUCCESS_LABEL"),
    ("on_batch_step_failure", "ON_BATCH_STEP_FAILURE_LABEL"),
    ("on_missing_dependency", "ON_MISSING_DEPENDENCY_LABEL"),
    ("on_settings_corrupted", "ON_SETTINGS_CORRUPTED_LABEL"),
)
FORMAT_GROUPS = (
    ("IMAGE", "IMAGE_LABEL"),
    ("VIDEO", "VIDEO_LABEL"),
    ("AUDIO", "AUDIO_LABEL"),
    ("OFFICE", "OFFICE_LABEL"),
    ("SPREADSHEET", "SPREADSHEET_LABEL"),
    ("PRESENTATION", "PRESENTATION_LABEL"),
    ("MARKUP", "MARKUP_LABEL"),
    ("DATA", "DATA_LABEL"),
    ("ARCHIVE", "ARCHIVE_LABEL"),
)

PLACEHOLDERS = (
    ("input", "PLACEHOLDER_INPUT_LABEL"),
    ("output", "PLACEHOLDER_OUTPUT_LABEL"),
    ("input_name", "PLACEHOLDER_INPUT_NAME_LABEL"),
    ("input_stem", "PLACEHOLDER_INPUT_STEM_LABEL"),
    ("output_dir", "PLACEHOLDER_OUTPUT_DIR_LABEL"),
    ("format", "PLACEHOLDER_FORMAT_LABEL"),
    ("temp_file", "PLACEHOLDER_TEMP_FILE_LABEL"),
    ("temp_dir", "PLACEHOLDER_TEMP_DIR_LABEL"),
)

PLACEHOLDER_CSS = b"""
.placeholder-card {
    background-color: alpha(@theme_fg_color, 0.05);
    border-radius: 12px;
    padding: 14px 16px;
}
.placeholder-name {
    background-color: alpha(@theme_selected_bg_color, 0.22);
    border-radius: 6px;
    padding: 2px 8px;
}
.placeholder-card:focus {
    box-shadow: inset 0 0 0 2px @theme_selected_bg_color;
}
"""
PLACEHOLDER_COLUMN_SPACING = 16

SettingPath = Tuple[str, ...]


def _read_path(
    document: Dict[str, object], path: SettingPath, default: object = None
) -> object:
    """Return the value at a path, or ``default`` if the document does not have it."""
    node: object = document
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]

    return node


def _paths_overlap(first_path: SettingPath, second_path: SettingPath) -> bool:
    """Tell whether one of two settings paths contains the other."""
    shared_length = min(len(first_path), len(second_path))

    return first_path[:shared_length] == second_path[:shared_length]


def _write_path(document: Dict[str, object], path: SettingPath, value: object) -> None:
    """Set the value at a path, creating the objects on the way."""
    node = document
    for key in path[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = node[key] = {}
        node = child

    node[path[-1]] = value


def _remove_group(document: Dict[str, object], path: SettingPath) -> None:
    """Remove every spelling of a format group, such as ``image`` for ``IMAGE``."""
    section_name, group = path
    section = document.get(section_name)
    if not isinstance(section, dict):
        return

    for name in [name for name in section if name.upper() == group]:
        del section[name]


def _is_comment(rule: object) -> bool:
    """Tell whether a rule entry only labels a section of the file."""
    return (
        isinstance(rule, dict)
        and bool(rule)
        and all(str(key).startswith(COMMENT_KEY_PREFIX) for key in rule)
    )


def _find_unparsable_commands(document: Dict[str, object]) -> List[SettingsIssue]:
    """Find the custom rules whose command the application cannot read.

    Args:
        document: Settings that passed ``validate_settings``.

    Returns:
        List[SettingsIssue]: One issue per command that cannot be parsed.
    """
    issues: List[SettingsIssue] = []
    for position, rule in enumerate(document.get("special_rules", [])):
        if _is_comment(rule):
            continue
        try:
            CommandTemplate.parse(rule["command"])
        except ValueError as error:
            path = ("special_rules", position, "command")
            issues.append(SettingsIssue(path, str(error)))

    return issues


def _describe_placeholders(context: AppContext) -> str:
    """Return the placeholder help as one text, for screen readers."""
    labels = context.text.Settings
    lines = [labels.PLACEHOLDERS_TITLE]
    lines.extend(
        f"{{{name}}}: {getattr(labels, label_name)}"
        for name, label_name in PLACEHOLDERS
    )

    return "\n".join(lines)


class _RuleRow:
    """Inputs of one custom conversion rule."""

    def __init__(self, context: AppContext, rule: Dict[str, object]) -> None:
        """Build the inputs and fill them with a rule.

        Args:
            context: Application services.
            rule: Rule as written in the settings file; may be empty.
        """
        labels = context.text.Settings
        self.rule = rule
        self.source_entry = Gtk.Entry()
        self.source_entry.set_text(str(rule.get("from", "")))
        self.target_entry = Gtk.Entry()
        self.target_entry.set_text(str(rule.get("to", "")))
        self.suffix_entry = Gtk.Entry()
        self.suffix_entry.set_text(str(rule.get("temp_file_suffix", "")))

        command = rule.get("command", "")
        self.command_view = Gtk.TextView()
        self.command_view.set_accepts_tab(False)
        self.command_view.get_accessible().set_description(
            _describe_placeholders(context)
        )
        self.command_view.set_monospace(True)
        self.command_view.get_buffer().set_text(
            "\n".join(command) if isinstance(command, list) else str(command)
        )

        command_window = Gtk.ScrolledWindow()
        command_window.set_size_request(-1, COMMAND_HEIGHT)
        command_window.add(self.command_view)

        style_provider = Gtk.CssProvider()
        style_provider.load_from_data(COMMAND_CSS)
        for widget in (command_window, self.command_view):
            widget.get_style_context().add_provider(
                style_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        grid = Gtk.Grid(row_spacing=SPACING, column_spacing=SPACING)
        grid.set_border_width(SPACING)
        for position, (label, widget) in enumerate(
            (
                (labels.RULE_SOURCE_LABEL, self.source_entry),
                (labels.RULE_TARGET_LABEL, self.target_entry),
                (labels.RULE_COMMAND_LABEL, command_window),
                (labels.RULE_SUFFIX_LABEL, self.suffix_entry),
            )
        ):
            widget.set_hexpand(True)
            field_label = Gtk.Label(label=label, xalign=0)
            # Screen readers read this label as the name of the input.
            field_label.set_mnemonic_widget(
                self.command_view if widget is command_window else widget
            )
            grid.attach(field_label, 0, position, 1, 1)
            grid.attach(widget, 1, position, 1, 1)

        self.remove_button = Gtk.Button(label=context.text.UI.REMOVE_FILE_TOOLTIP)
        self.remove_button.set_halign(Gtk.Align.END)
        grid.attach(self.remove_button, 1, RULE_FIELD_COUNT, 1, 1)

        self.widget = Gtk.Frame()
        self.widget.add(grid)

        self.initial_inputs = self._read_inputs()

    def read(self) -> Optional[Dict[str, object]]:
        """Return the rule typed in the inputs.

        Returns:
            Optional[Dict[str, object]]: The rule, exactly as given if no input
                changed, or None if every input is empty.
        """
        inputs = self._read_inputs()
        # Rebuilding an untouched rule could split or reformat its command.
        if self.rule and inputs == self.initial_inputs:
            return self.rule

        source, target, command_text, suffix = inputs
        commands = [line.strip() for line in command_text.splitlines() if line.strip()]
        if not (source or target or suffix or commands):
            return None

        rule = dict(self.rule)
        rule["from"] = source
        rule["to"] = target
        rule["command"] = commands[0] if len(commands) == 1 else commands
        if suffix:
            rule["temp_file_suffix"] = suffix
        else:
            rule.pop("temp_file_suffix", None)

        return rule

    def _read_inputs(self) -> Tuple[str, str, str, str]:
        """Return the source, target, command and suffix as typed."""
        buffer = self.command_view.get_buffer()

        return (
            self.source_entry.get_text().strip(),
            self.target_entry.get_text().strip(),
            buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True),
            self.suffix_entry.get_text().strip(),
        )


class SettingsEditorDialog:
    """Form for the user settings that only saves valid documents."""

    def __init__(self, context: AppContext, parent: Optional[Gtk.Window]) -> None:
        """Build the form with the current settings.

        Args:
            context: Application services.
            parent: Window the dialog stays on top of, if there is one.
        """
        self.context = context
        self.logger = context.logger
        self.text = context.text
        self.flags: Dict[SettingPath, Gtk.CheckButton] = {}
        self.numbers: Dict[SettingPath, Gtk.SpinButton] = {}
        self.texts: Dict[SettingPath, Gtk.Entry] = {}
        self.formats: Dict[SettingPath, Gtk.Entry] = {}
        self.rule_rows: List[_RuleRow] = []

        self.dialog = Gtk.Dialog(
            title=self.text.UI.SETTINGS_MENU_LABEL,
            transient_for=parent,
            modal=True,
        )
        self.dialog.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)
        close_on_shortcuts(self.dialog)
        self.dialog.add_buttons(
            self.text.Settings.RESET_BUTTON_LABEL,
            Gtk.ResponseType.APPLY,
            self.text.UI.CANCEL_BUTTON_LABEL,
            Gtk.ResponseType.CANCEL,
            self.text.UI.SAVE_BUTTON_LABEL,
            Gtk.ResponseType.OK,
        )

        notebook = Gtk.Notebook()
        for title, page in (
            (self.text.Settings.GENERAL_TAB_LABEL, self._build_general_page()),
            (
                self.text.Settings.NOTIFICATIONS_TAB_LABEL,
                self._build_notifications_page(),
            ),
            (self.text.Settings.FORMATS_TAB_LABEL, self._build_formats_page()),
            (self.text.Settings.RULES_TAB_LABEL, self._build_rules_page()),
        ):
            scrolled_window = Gtk.ScrolledWindow()
            scrolled_window.add(page)
            notebook.append_page(scrolled_window, Gtk.Label(label=title))

        self.error_label = Gtk.Label(xalign=0)
        self.error_label.set_line_wrap(True)
        self.error_label.set_selectable(True)
        self.error_label.set_no_show_all(True)

        content = self.dialog.get_content_area()
        content.set_spacing(SPACING)
        content.set_border_width(SPACING)
        content.pack_start(notebook, True, True, 0)
        content.pack_start(self.error_label, False, False, 0)

        self._load()

    def run(self) -> None:
        """Show the dialog until the settings are saved or the user gives up."""
        self.dialog.show_all()

        while True:
            response = self.dialog.run()
            if response == Gtk.ResponseType.APPLY:
                self.reset()
            elif response != Gtk.ResponseType.OK or self.save():
                break

        self.dialog.destroy()

    def reset(self) -> None:
        """Put the shipped defaults in the form; nothing is written."""
        # An invalid entry without an input would otherwise block every save.
        self.document = remove_invalid_entries(
            self.document, validate_settings(self.document)
        )
        self._fill(self.context.settings.default_settings, [])
        self.dialog.set_response_sensitive(Gtk.ResponseType.OK, True)
        self.error_label.set_visible(False)

    def save(self) -> bool:
        """Validate the form, write it to the settings file and apply it.

        Returns:
            bool: True if saved, False if an error is shown instead.
        """
        document = self._build_document()

        issues = validate_settings(document) or _find_unparsable_commands(document)
        if issues:
            self._show_error(self._describe_issues(issues))
            return False

        try:
            self._write(json.dumps(document, indent=4, ensure_ascii=False) + "\n")
        except OSError as error:
            self._show_error(self.text.Settings.SAVE_FAILED_MESSAGE.format(error=error))
            return False

        self._apply_settings()
        self.logger.info("User settings saved")

        return True

    def _apply_settings(self) -> None:
        """Make the application use what is in the settings file now."""
        self.context.settings.load_settings(force_reload=True)
        self.context.formats.reload()
        self.context.notification.settings = self.context.settings.get(
            "notifications", {}
        )

    def _load(self) -> None:
        """Fill the form with the settings on disk and the user's own rules."""
        self.document: Dict[str, object] = {}
        settings_file = self.context.settings.user_config_file

        try:
            document = json.loads(settings_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            self._reject_file(
                self.text.Settings.INVALID_JSON_MESSAGE.format(
                    line=error.lineno, column=error.colno, error=error.msg
                )
            )
        except (OSError, UnicodeDecodeError) as error:
            self._reject_file(str(error))
        else:
            if isinstance(document, dict):
                self.document = document
                # The file may have changed since the application read it.
                self._apply_settings()
            else:
                issues = validate_settings(document)
                self._reject_file(self._describe_issues(issues))

        rules = self.document.get("special_rules")
        self._fill(
            self.context.settings.load_settings(),
            [
                rule
                for rule in (rules if isinstance(rules, list) else [])
                if isinstance(rule, dict) and not _is_comment(rule)
            ],
        )
        self.loaded_values = self._read_values()

    def _fill(
        self, settings: Dict[str, object], rules: List[Dict[str, object]]
    ) -> None:
        """Put settings values and custom rules in the inputs."""
        for path, check_button in self.flags.items():
            # A missing switch is on, and null is off, as the application reads it.
            check_button.set_active(bool(_read_path(settings, path, default=True)))

        for path, spin_button in self.numbers.items():
            value = _read_path(settings, path)
            number = value if isinstance(value, int) else 0
            spin_button.set_range(0, max(MAXIMUM_NUMBER, number))
            spin_button.set_value(number)

        for path, entry in self.texts.items():
            entry.set_text(str(_read_path(settings, path) or ""))

        default_formats = settings.get("default_formats")
        # Group names are matched in any case, as the application does.
        formats_by_group = {
            name.upper(): names
            for name, names in (
                default_formats.items() if isinstance(default_formats, dict) else ()
            )
        }
        for (_, group), entry in self.formats.items():
            value = formats_by_group.get(group)
            entry.set_text(", ".join(value) if isinstance(value, list) else "")

        for row in list(self.rule_rows):
            self._remove_rule_row(row)
        for rule in rules:
            self._add_rule_row(rule)

    def _read_values(self) -> Dict[SettingPath, object]:
        """Return the value of every input that maps to one setting."""
        values: Dict[SettingPath, object] = {}
        for path, check_button in self.flags.items():
            values[path] = check_button.get_active()

        for path, spin_button in self.numbers.items():
            values[path] = spin_button.get_value_as_int()

        for path, entry in self.texts.items():
            values[path] = entry.get_text().strip()

        for path, entry in self.formats.items():
            names = entry.get_text().split(FORMAT_SEPARATOR)
            values[path] = [name.strip().upper() for name in names if name.strip()]

        return values

    def _build_document(self) -> Dict[str, object]:
        """Merge the form into the user's document.

        Only the inputs that changed are written, so everything else stays as the
        user wrote it or keeps following the shipped defaults. Unusable entries
        behind an input are left out, as the application already ignores them.

        Returns:
            Dict[str, object]: Content to save.
        """
        values = self._read_values()
        unusable_inputs = [
            issue
            for issue in validate_settings(self.document)
            if any(_paths_overlap(issue.path, path) for path in values)
        ]
        # This also copies the document, so the loaded one is left alone.
        document = remove_invalid_entries(self.document, unusable_inputs)

        for path, value in values.items():
            if value == self.loaded_values[path]:
                continue

            if path in self.formats:
                _remove_group(document, path)
            _write_path(document, path, value)

        original_rules = self.document.get("special_rules")
        rows_by_rule = {id(row.rule): row for row in self.rule_rows}
        entries: List[object] = []
        # Walking the file's own list keeps every comment where it was.
        for entry in original_rules if isinstance(original_rules, list) else []:
            if _is_comment(entry):
                entries.append(entry)
            elif id(entry) in rows_by_rule:
                entries.append(rows_by_rule.pop(id(entry)).read())
        entries.extend(row.read() for row in rows_by_rule.values())
        rules = [entry for entry in entries if entry is not None]
        if rules or "special_rules" in document:
            document["special_rules"] = rules

        return document

    def _build_general_page(self) -> Gtk.Box:
        """Create the inputs of the general settings."""
        page = self._build_page()

        for key, label_name in GENERAL_FLAGS:
            self._add_flag(page, (key,), label_name)

        for key, label_name in GENERAL_NUMBERS:
            spin_button = Gtk.SpinButton.new_with_range(0, MAXIMUM_NUMBER, 1)
            self.numbers[(key,)] = spin_button
            self._add_field(page, label_name, spin_button)

        for key, label_name in GENERAL_TEXTS:
            entry = Gtk.Entry()
            self.texts[(key,)] = entry
            self._add_field(page, label_name, entry)

        return page

    def _build_notifications_page(self) -> Gtk.Box:
        """Create the notification switches."""
        page = self._build_page()

        for key, label_name in NOTIFICATION_FLAGS:
            self._add_flag(page, ("notifications", key), label_name)

        return page

    def _build_formats_page(self) -> Gtk.Box:
        """Create one input per format group for its default formats."""
        page = self._build_page()

        for group, label_name in FORMAT_GROUPS:
            entry = Gtk.Entry()
            self.formats[("default_formats", group)] = entry
            self._add_field(page, label_name, entry)

        return page

    def _build_rules_page(self) -> Gtk.Box:
        """Create the list of custom rules and its add button."""
        page = self._build_page()

        self.rules_box = self._build_page()
        add_button = Gtk.Button(label=self.text.Settings.ADD_RULE_BUTTON_LABEL)
        add_button.set_halign(Gtk.Align.START)
        add_button.connect("clicked", lambda _button: self._add_rule_row({}))

        page.pack_start(self._build_placeholder_help(), False, False, 0)
        page.pack_start(self.rules_box, False, False, 0)
        page.pack_start(add_button, False, False, 0)

        return page

    def _build_placeholder_help(self) -> Gtk.Box:
        """Create the card listing the placeholders a command can use."""
        labels = self.text.Settings
        style_provider = Gtk.CssProvider()
        style_provider.load_from_data(PLACEHOLDER_CSS)

        def style(widget: Gtk.Widget, class_name: str) -> None:
            style_context = widget.get_style_context()
            style_context.add_class(class_name)
            style_context.add_provider(
                style_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        title = Gtk.Label(xalign=0)
        title.set_markup(f"<b>{GLib.markup_escape_text(labels.PLACEHOLDERS_TITLE)}</b>")

        grid = Gtk.Grid(row_spacing=SPACING, column_spacing=PLACEHOLDER_COLUMN_SPACING)
        for position, (name, label_name) in enumerate(PLACEHOLDERS):
            name_label = Gtk.Label(xalign=0)
            name_label.set_markup(f"<tt>{{{name}}}</tt>")
            name_label.set_halign(Gtk.Align.START)
            name_label.set_selectable(True)
            # A focused selectable label shows all of its text selected.
            name_label.set_can_focus(False)
            style(name_label, "placeholder-name")

            description = Gtk.Label(label=getattr(labels, label_name), xalign=0)
            description.set_line_wrap(True)
            description.get_style_context().add_class("dim-label")

            grid.attach(name_label, 0, position, 1, 1)
            grid.attach(description, 1, position, 1, 1)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING)
        style(card, "placeholder-card")
        card.pack_start(title, False, False, 0)
        card.pack_start(grid, False, False, 0)
        # Focusable so that a screen reader can reach the whole list with Tab.
        card.set_can_focus(True)
        card.get_accessible().set_name(_describe_placeholders(self.context))

        return card

    def _build_page(self) -> Gtk.Box:
        """Create an empty vertical box."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING)
        page.set_border_width(SPACING)

        return page

    def _add_flag(self, page: Gtk.Box, path: SettingPath, label_name: str) -> None:
        """Add the check button of an on/off setting to a page."""
        label = getattr(self.text.Settings, label_name)
        self.flags[path] = Gtk.CheckButton(label=label)
        page.pack_start(self.flags[path], False, False, 0)

    def _add_field(self, page: Gtk.Box, label_name: str, widget: Gtk.Widget) -> None:
        """Add a labelled input to a page."""
        label = Gtk.Label(label=getattr(self.text.Settings, label_name), xalign=0)
        label.set_mnemonic_widget(widget)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING)
        row.pack_start(label, True, True, 0)
        row.pack_end(widget, False, False, 0)
        page.pack_start(row, False, False, 0)

    def _add_rule_row(self, rule: Dict[str, object]) -> None:
        """Append the inputs of one rule."""
        row = _RuleRow(self.context, rule)
        row.remove_button.connect("clicked", lambda _button: self._remove_rule_row(row))

        self.rule_rows.append(row)
        self.rules_box.pack_start(row.widget, False, False, 0)
        row.widget.show_all()

    def _remove_rule_row(self, row: _RuleRow) -> None:
        """Take one rule out of the form."""
        self.rule_rows.remove(row)
        self.rules_box.remove(row.widget)

    def _write(self, content: str) -> None:
        """Replace the settings file without ever leaving it half written.

        Args:
            content: New content of the file.

        Raises:
            OSError: If the file cannot be written.
        """
        # Resolved so that a symlinked settings file stays a link.
        target = self.context.settings.user_config_file.resolve()
        temporary_file = target.with_name(f"{target.name}.tmp")

        temporary_file.write_text(content, encoding="utf-8")
        if target.exists():
            shutil.copymode(target, temporary_file)
        os.replace(temporary_file, target)

    def _describe_issues(self, issues: List[SettingsIssue]) -> str:
        """Return the message that lists what is wrong with the settings."""
        return self.text.Settings.INVALID_SETTINGS_MESSAGE.format(
            errors="\n".join(str(issue) for issue in issues)
        )

    def _reject_file(self, message: str) -> None:
        """Explain why the file cannot be edited and disable Save.

        Args:
            message: Text of the error.
        """
        self._show_error(message)
        # Saving would replace the file, so only Reset allows it.
        self.dialog.set_response_sensitive(Gtk.ResponseType.OK, False)

    def _show_error(self, message: str) -> None:
        """Show why the settings cannot be read or saved.

        Args:
            message: Text of the error.
        """
        self.error_label.set_text(message)
        self.error_label.set_visible(True)
        # Focusing it makes a screen reader read the error.
        self.error_label.grab_focus()
