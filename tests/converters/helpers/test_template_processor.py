"""Tests for the template processor: template lookup, parsing and temp resources."""

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock

import pytest
from testsupport.services import shared_context

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.commands import Step
from simplyconvertfile.converters.helpers.template_processor import (
    BuiltCommand,
    TemplateProcessor,
)

SetRules = Callable[..., None]
Build = Callable[..., BuiltCommand]

TEMPLATE_ERROR_PREFIX = shared_context().text.Conversion.TEMPLATE_ERROR_MESSAGE.split(
    "{error}"
)[0]

LIBREOFFICE_STEPS = [
    "libreoffice --headless --convert-to pdf --outdir '{temp_dir}' '{input}'",
    "mv '{temp_dir}/{input_stem}.pdf' '{output}'",
]


def argv_of(built: BuiltCommand) -> List[List[str]]:
    """Return the argument list of every step of a build.

    Args:
        built: Result of a build.

    Returns:
        List[List[str]]: One list of words per step.
    """
    return [step.argv for step in built.steps]


@pytest.fixture
def set_rules(override_settings: Callable[..., Dict[str, Any]]) -> SetRules:
    """Return a function that replaces the templates of one converter type.

    Args:
        override_settings: Fixture that swaps top-level settings keys.

    Returns:
        SetRules: Function taking the converter type and the new templates.
    """

    def apply(
        converter_type: str = "image",
        default: Any = None,
        by_target: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Install ``default`` and ``by_target`` as ``<type>_rules``."""
        override_settings(
            **{
                f"{converter_type}_rules": {
                    "default": default,
                    "by_target": by_target or {},
                }
            }
        )

    return apply


@pytest.fixture
def build(tmp_path: Path, context: AppContext) -> Build:
    """Return a function that builds a command for an image conversion.

    Args:
        tmp_path: Per-test directory provided by pytest.

    Returns:
        Build: Function taking optional names and returning ``Built``.
    """

    def run(
        stem: str = "photo",
        target_format: str = "PNG",
        converter_type: str = "image",
        input_name: Optional[str] = None,
        fallback: Optional[Callable[[], Any]] = None,
    ) -> BuiltCommand:
        """Run the processor on ``<tmp>/in/<stem>.jpg`` -> ``<tmp>/out/<stem>.png``."""
        processor = TemplateProcessor(context, converter_type, target_format)
        input_file = tmp_path / "in" / (input_name or f"{stem}.jpg")
        output_file = tmp_path / "out" / f"{stem}.{target_format.lower()}"
        return processor.build_command_from_template(fallback, input_file, output_file)

    return run


@pytest.fixture
def temp_leftovers(temp_sandbox: Path) -> Callable[[], List[Path]]:
    """Return a function listing what is left in the converter temp folder.

    Args:
        temp_sandbox: Folder that receives every ``TempFileManager`` artifact.

    Returns:
        Callable[[], List[Path]]: Function returning the entries, sorted.
    """

    def list_entries() -> List[Path]:
        """List the entries, or nothing when the folder was never created."""
        return sorted(temp_sandbox.iterdir()) if temp_sandbox.exists() else []

    return list_entries


def release(built: BuiltCommand) -> None:
    """Clean up the temp resources of a build, as the converter does later.

    Args:
        built: Result of a build.
    """
    if built.temp_manager:
        built.temp_manager.__exit__(None, None, None)


class TestConstruction:
    """State kept by a new processor."""

    def test_target_format_is_uppercased(self, context: AppContext) -> None:
        """Formats are compared upper case everywhere else."""
        assert TemplateProcessor(context, "image", "png").target_format == "PNG"

    def test_converter_type_is_kept(self, context: AppContext) -> None:
        """The type selects the ``<type>_rules`` section."""
        assert TemplateProcessor(context, "video", "MP4").converter_type == "video"


class TestTemplateLookup:
    """Choosing which template applies."""

    def test_format_specific_template_wins_over_the_default(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """``by_target`` has priority over ``default``."""
        set_rules(
            default="generic '{input}' '{output}'",
            by_target={"PNG": "special '{input}' '{output}'"},
        )

        assert build().steps[0].argv[0] == "special"

    def test_default_template_is_used_for_other_targets(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """A target without its own entry falls back to ``default``."""
        set_rules(
            default="generic '{input}' '{output}'",
            by_target={"PNG": "special '{input}' '{output}'"},
        )

        assert build(target_format="WEBP").steps[0].argv[0] == "generic"

    def test_lowercase_target_format_finds_the_template(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """The lookup uses the upper case format the processor stores."""
        set_rules(by_target={"PNG": "special '{input}' '{output}'"})

        assert build(target_format="png").used_template is True

    def test_success_reports_the_template_and_the_parsed_command(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """The whole tuple is filled for a plain command."""
        set_rules(default="convert '{input}' '{output}'")

        built = build()

        assert argv_of(built) == [
            [
                "convert",
                str(tmp_path / "in" / "photo.jpg"),
                str(tmp_path / "out" / "photo.png"),
            ]
        ]
        assert built.used_template is True
        assert built.steps[0].uses_shell is False
        assert built.temp_manager is None
        assert built.error is None

    def test_without_a_template_the_result_is_empty(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Nothing is built and no error is reported."""
        set_rules(default=None)

        built = build()

        assert (built.steps, built.used_template) == ([], False)
        assert built.temp_manager is None
        assert built.error is None

    def test_unknown_converter_type_has_no_template(self, build: Build) -> None:
        """A type without a rules section is not an error."""
        built = build(converter_type="nonexistent")

        assert built.used_template is False
        assert built.steps == []

    def test_empty_template_counts_as_missing(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """An empty string is the same as no template."""
        set_rules(default="")

        assert build().used_template is False


class TestSpecialRules:
    """Special rules are looked up by the source format of the input file."""

    @pytest.mark.parametrize(
        ("input_name", "source_format"),
        [("logo.svg", "SVG"), ("backup.tar.gz", "TAR.GZ")],
        ids=["simple-extension", "compound-extension"],
    )
    def test_rule_is_found_through_the_input_file_format(
        self,
        input_name: str,
        source_format: str,
        override_settings: Callable[..., Dict[str, Any]],
        build: Build,
    ) -> None:
        """The extension of the input file selects the rule, compound ones included."""
        override_settings(
            special_rules=[
                {"from": source_format, "to": "PNG", "command": "repack {input}"}
            ]
        )

        built = build(converter_type="special", input_name=input_name)

        assert built.used_template is True
        assert [step.argv[0] for step in built.steps] == ["repack"]

    def test_file_without_an_extension_matches_no_rule(
        self, override_settings: Callable[..., Dict[str, Any]], build: Build
    ) -> None:
        """Without a source format no special rule can apply."""
        override_settings(
            special_rules=[{"from": "SVG", "to": "PNG", "command": "repack {input}"}]
        )

        built = build(converter_type="special", input_name="no_extension")

        assert built.used_template is False


class TestFallback:
    """The fallback method is called when no template can be used."""

    def test_missing_template_calls_the_fallback_once(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """The fallback builds the command itself, so the tuple stays empty."""
        set_rules(default=None)
        fallback = MagicMock(name="fallback")

        built = build(fallback=fallback)

        fallback.assert_called_once_with()
        assert (built.steps, built.used_template, built.error) == ([], False, None)

    def test_template_is_preferred_over_the_fallback(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """The fallback is not called when a template works."""
        set_rules(default="convert '{input}' '{output}'")
        fallback = MagicMock(name="fallback")

        build(fallback=fallback)

        fallback.assert_not_called()

    def test_failing_fallback_is_reported_not_raised(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """An exception in the fallback becomes an error message."""
        set_rules(default=None)
        fallback = MagicMock(name="fallback", side_effect=RuntimeError("boom"))

        built = build(fallback=fallback)

        assert built.used_template is False
        assert built.error == "Fallback method failed: boom"

    def test_template_error_runs_the_fallback_and_keeps_the_error(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """The user still sees why the template was rejected."""
        set_rules(default=["tool_a '{input}'", "tool_b 'unbalanced"])
        fallback = MagicMock(name="fallback")

        built = build(fallback=fallback)

        fallback.assert_called_once_with()
        assert built.used_template is False
        assert built.error.startswith(TEMPLATE_ERROR_PREFIX)


class TestTemplateErrors:
    """Templates that cannot be turned into a command."""

    def test_unparsable_chain_returns_the_error_message(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """A bad step is reported instead of raised."""
        set_rules(default=["tool_a '{input}'", "tool_b 'unbalanced"])

        built = build()

        assert (built.steps, built.used_template) == ([], False)
        assert built.error.startswith(TEMPLATE_ERROR_PREFIX)

    def test_unparsable_single_command_is_not_reported_as_a_success(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """An empty command must not come back as a used template without error."""
        set_rules(default="convert 'unbalanced")

        built = build()

        assert built.steps != [] or built.error is not None
        assert built.used_template is False

    def test_failure_removes_the_temp_resources_it_created(
        self,
        set_rules: SetRules,
        build: Build,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """A rejected template leaves no temp directory behind."""
        set_rules(default=["tool_a '{temp_dir}'", "tool_b 'unbalanced"])

        built = build()

        assert built.error is not None
        assert temp_leftovers() == []


class TestCommandParsing:
    """How the template becomes steps."""

    def test_pipe_requires_a_shell(self, set_rules: SetRules, build: Build) -> None:
        """A pipeline is one step that runs through a shell."""
        template = "ffmpeg -i '{input}' -f wav - | lame - '{output}'"
        set_rules(default=template)

        built = build()

        assert len(built.steps) == 1
        assert built.steps[0].uses_shell is True
        assert built.steps[0].executables == ["ffmpeg", "lame"]
        assert " | lame - " in built.steps[0].command_line

    def test_redirect_requires_a_shell(self, set_rules: SetRules, build: Build) -> None:
        """A redirect is one step that runs through a shell."""
        set_rules(default="cat '{input}' > '{output}'")

        built = build()

        assert built.steps[0].uses_shell is True
        assert built.steps[0].executables == ["cat"]

    def test_chain_is_split_into_steps(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """Each ``&&`` step becomes its own argument list."""
        set_rules(default="tool_a '{input}' '{output}' && tool_b '{output}'")
        output = str(tmp_path / "out" / "photo.png")

        built = build()

        assert argv_of(built) == [
            ["tool_a", str(tmp_path / "in" / "photo.jpg"), output],
            ["tool_b", output],
        ]
        assert not any(step.uses_shell for step in built.steps)

    def test_list_template_is_one_step_per_line(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """A list of steps runs its lines in order."""
        set_rules(default=["tool_a '{input}'", "tool_b '{output}'"])

        built = build()

        assert [step.argv[0] for step in built.steps] == ["tool_a", "tool_b"]
        assert built.used_template is True

    def test_all_placeholders_are_replaced(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """The derived name, stem and directory placeholders are available."""
        set_rules(
            default="tool '{input_name}' '{input_stem}' '{output_dir}' '{output}'"
        )

        built = build()

        assert argv_of(built) == [
            [
                "tool",
                "photo.jpg",
                "photo",
                str(tmp_path / "out"),
                str(tmp_path / "out" / "photo.png"),
            ]
        ]

    def test_format_placeholder_is_the_lowercase_target_format(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Generic templates such as the office ones need ``{format}``."""
        set_rules(default="tool --convert-to {format} '{input}'")

        built = build(target_format="WEBP")

        assert built.steps[0].argv[:2] == ["tool", "--convert-to"]
        assert built.steps[0].argv[2] == "webp"

    def test_awkward_file_names_reach_the_command_unchanged(
        self, set_rules: SetRules, build: Build, tmp_path: Path, pipeline_stem: str
    ) -> None:
        """Every character of the path survives, whatever the file name."""
        set_rules(default="convert '{input}' '{output}'")

        built = build(stem=pipeline_stem)

        assert argv_of(built) == [
            [
                "convert",
                str(tmp_path / "in" / f"{pipeline_stem}.jpg"),
                str(tmp_path / "out" / f"{pipeline_stem}.png"),
            ]
        ]
        assert built.error is None

    def test_chain_separator_inside_a_file_name_is_not_a_chain(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """A file called ``Tom && Jerry`` is one argument, not two commands."""
        set_rules(default="convert '{input}' '{output}'")

        built = build(stem="Tom && Jerry")

        assert built.error is None
        assert argv_of(built) == [
            [
                "convert",
                str(tmp_path / "in" / "Tom && Jerry.jpg"),
                str(tmp_path / "out" / "Tom && Jerry.png"),
            ]
        ]

    def test_pipe_inside_a_file_name_does_not_make_a_shell_step(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """A file called ``Artist | Title`` cannot become a pipeline."""
        set_rules(default="convert '{input}' '{output}'")

        built = build(stem="Artist | Title")

        assert built.steps[0].uses_shell is False
        assert built.steps[0].executables == ["convert"]

    def test_chained_steps_keep_awkward_file_names_intact(
        self, set_rules: SetRules, build: Build, tmp_path: Path, pipeline_stem: str
    ) -> None:
        """Every step of a chain receives the full path as one argument."""
        set_rules(default=["tool_a '{input}' '{output}'", "tool_b '{output}'"])
        output = str(tmp_path / "out" / f"{pipeline_stem}.png")

        built = build(stem=pipeline_stem)

        assert argv_of(built) == [
            ["tool_a", str(tmp_path / "in" / f"{pipeline_stem}.jpg"), output],
            ["tool_b", output],
        ]

    def test_python_script_gets_the_name_escaped(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """A name with a quote cannot break out of the Python string."""
        set_rules(default="python3 -c \"print(open('{input}').read())\" '{output}'")

        built = build(stem="It's")

        script = built.steps[0].argv[2]
        assert str(tmp_path / "in" / "It\\'s.jpg") in script
        compile(script, "<script>", "exec")


class TestTempResources:
    """Temporary files and directories requested through placeholders."""

    def test_no_placeholder_creates_nothing(
        self,
        set_rules: SetRules,
        build: Build,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """Templates without temp placeholders return no manager."""
        set_rules(default="convert '{input}' '{output}'")

        built = build()

        assert built.temp_manager is None
        assert temp_leftovers() == []

    def test_temp_dir_is_created_and_substituted(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """The placeholder is replaced by an existing directory."""
        set_rules(default="tool '{input}' --outdir '{temp_dir}'")

        built = build()

        temp_dir = built.temp_manager.path
        assert temp_dir.is_dir()
        assert built.steps[0].argv[-1] == str(temp_dir)
        release(built)

    def test_temp_dir_is_removed_when_the_manager_exits(
        self,
        set_rules: SetRules,
        build: Build,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """The converter cleans up through the returned manager."""
        set_rules(default="tool '{input}' --outdir '{temp_dir}'")

        built = build()
        release(built)

        assert temp_leftovers() == []

    def test_temp_file_is_created_with_the_configured_suffix(
        self,
        set_rules: SetRules,
        build: Build,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """The ``temporary.file_suffix`` setting names the file."""
        override_settings(temporary={"file_suffix": ".work"})
        set_rules(default="tool '{input}' '{temp_file}'")

        built = build()

        temp_file = built.temp_manager.path
        assert temp_file.is_file()
        assert temp_file.suffix == ".work"
        assert built.steps[0].argv[-1] == str(temp_file)
        release(built)

    def test_temp_file_uses_the_default_suffix_without_a_setting(
        self,
        set_rules: SetRules,
        build: Build,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """A missing ``file_suffix`` falls back to ``.tmp``."""
        override_settings(temporary={})
        set_rules(default="tool '{input}' '{temp_file}'")

        built = build()

        assert built.temp_manager.path.suffix == ".tmp"
        release(built)

    def test_special_rule_suffix_overrides_the_setting(
        self, override_settings: Callable[..., Dict[str, Any]], build: Build
    ) -> None:
        """``temp_file_suffix`` of a special rule decides the extension."""
        override_settings(
            temporary={"file_suffix": ".work"},
            special_rules=[
                {
                    "from": "MOBI",
                    "to": "RTF",
                    "command": "tool '{input}' '{temp_file}'",
                    "temp_file_suffix": ".epub",
                }
            ],
        )

        built = build(
            stem="book",
            target_format="RTF",
            converter_type="special",
            input_name="book.mobi",
        )

        assert built.temp_manager.path.suffix == ".epub"
        release(built)

    def test_temp_file_and_dir_together_are_both_cleaned_up(
        self,
        set_rules: SetRules,
        build: Build,
        temp_leftovers: Callable[[], List[Path]],
    ) -> None:
        """Using both placeholders must not leak the first resource."""
        set_rules(default="tool '{input}' '{temp_dir}' '{temp_file}'")

        built = build()
        release(built)

        assert temp_leftovers() == []


class TestFileValidationInjection:
    """``test -f`` checks inserted before steps that move temp files."""

    def test_check_is_inserted_before_a_move_from_the_temp_dir(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """A tool that exits 0 without output must not let ``mv`` run."""
        set_rules(converter_type="office", default=LIBREOFFICE_STEPS)

        built = build(stem="report", target_format="PDF", converter_type="office")

        intermediate = str(built.temp_manager.path / "report.pdf")
        assert [step.argv[0] for step in built.steps] == ["libreoffice", "test", "mv"]
        assert built.steps[1].argv == ["test", "-f", intermediate]
        assert built.steps[2].argv == [
            "mv",
            intermediate,
            str(tmp_path / "out" / "report.pdf"),
        ]
        release(built)

    def test_check_names_the_exact_intermediate_file(
        self, set_rules: SetRules, build: Build, pipeline_stem: str
    ) -> None:
        """The checked path is the file the next step moves, whatever its name."""
        set_rules(converter_type="office", default=LIBREOFFICE_STEPS)

        built = build(stem=pipeline_stem, target_format="PDF", converter_type="office")

        intermediate = str(built.temp_manager.path / f"{pipeline_stem}.pdf")
        assert built.steps[1].argv == ["test", "-f", intermediate]
        release(built)

    def test_copy_from_the_temp_file_is_checked_too(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """``cp`` counts as a step that consumes an earlier output."""
        set_rules(
            default=["tool '{input}' '{temp_file}'", "cp '{temp_file}' '{output}'"]
        )

        built = build()

        temp_file = str(built.temp_manager.path)
        assert built.steps[1].argv == ["test", "-f", temp_file]
        release(built)

    def test_no_check_when_the_source_is_not_a_temp_path(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Only files produced by earlier steps need a check."""
        set_rules(
            default=["tool '{input}' --outdir '{temp_dir}'", "mv '{input}' '{output}'"]
        )

        built = build()

        assert [step.argv[0] for step in built.steps] == ["tool", "mv"]
        release(built)

    def test_no_check_without_temp_placeholders(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Plain chains are left as the template wrote them."""
        set_rules(default=["tool '{input}' '{output}'", "mv '{output}' '{output_dir}'"])

        built = build()

        assert [step.argv[0] for step in built.steps] == ["tool", "mv"]

    def test_other_steps_are_left_alone(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Steps that are not ``mv``, ``cp`` or ``cat`` get no check."""
        set_rules(
            default=[
                "tool '{input}' --outdir '{temp_dir}'",
                "cd '{temp_dir}'",
                "tool_b '{temp_dir}/x' '{output}'",
            ]
        )

        built = build()

        assert [step.argv[0] for step in built.steps] == ["tool", "cd", "tool_b"]
        release(built)


class TestEdgeCases:
    """Unusual templates and the direct behaviour of the injection helper."""

    def test_blank_template_is_not_reported_as_used(
        self, set_rules: SetRules, build: Build
    ) -> None:
        """Whitespace is not a command; it must not count as a used template."""
        set_rules(default="   ")

        built = build()

        assert built.used_template is False
        assert built.steps == []

    def test_trailing_empty_step_is_ignored(
        self, set_rules: SetRules, build: Build, tmp_path: Path
    ) -> None:
        """A list ending with an empty string does not add an empty step."""
        set_rules(default=["tool_a '{input}'", ""])

        built = build()

        assert argv_of(built) == [["tool_a", str(tmp_path / "in" / "photo.jpg")]]

    def test_format_specific_template_with_a_temp_file_uses_the_default_suffix(
        self,
        set_rules: SetRules,
        build: Build,
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """Templates found through ``by_target`` come without rule options."""
        override_settings(temporary={})
        set_rules(by_target={"PNG": "tool '{input}' '{temp_file}'"})

        built = build()

        assert built.temp_manager.path.suffix == ".tmp"
        release(built)

    def test_injection_does_nothing_without_temp_paths(self) -> None:
        """Without temporary files there is nothing to check."""
        steps = [Step.parse("tool a b"), Step.parse("mv /somewhere/a.pdf /out/a.pdf")]

        assert TemplateProcessor._inject_file_validation(steps, None, None) == steps

    def test_injection_does_nothing_for_a_single_step(self, tmp_path: Path) -> None:
        """A single command has no earlier step to wait for."""
        steps = [Step.parse(f"mv {tmp_path}/a.pdf /out/a.pdf")]

        assert TemplateProcessor._inject_file_validation(steps, tmp_path, None) == steps

    def test_injection_skips_options_to_find_the_source(self, tmp_path: Path) -> None:
        """``mv -f`` reads the first operand, not the option."""
        steps = [
            Step.parse("tool a"),
            Step.parse(f"mv -f '{tmp_path}/a b.pdf' /out/a.pdf"),
        ]

        result = TemplateProcessor._inject_file_validation(steps, tmp_path, None)

        assert result[1].argv == ["test", "-f", f"{tmp_path}/a b.pdf"]

    def test_injection_ignores_steps_that_use_a_shell(self, tmp_path: Path) -> None:
        """A pipeline is not a plain ``cat`` of one file."""
        steps = [Step.parse("tool a"), Step.parse(f"cat {tmp_path}/a.txt | wc -l")]

        assert TemplateProcessor._inject_file_validation(steps, tmp_path, None) == steps

    def test_injection_ignores_a_directory_that_only_shares_the_prefix(
        self, tmp_path: Path
    ) -> None:
        """``/tmp/work`` does not own ``/tmp/work-other/x``."""
        steps = [Step.parse("tool a"), Step.parse(f"mv {tmp_path}-other/a /out/a")]

        assert TemplateProcessor._inject_file_validation(steps, tmp_path, None) == steps
