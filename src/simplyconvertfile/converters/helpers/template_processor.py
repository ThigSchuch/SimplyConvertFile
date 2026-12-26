#!/usr/bin/python3
"""
Template processing utilities for converters.

This module turns the command templates of the settings into the steps a
conversion runs, creating the temporary files the template asks for.
"""

import contextlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Union

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters.helpers.commands import CommandTemplate, Step
from simplyconvertfile.converters.helpers.temp_file import TempFileManager

FILE_MOVING_TOOLS = frozenset({"mv", "cp", "cat"})


@dataclass
class BuiltCommand:
    """Outcome of building a conversion command from a template.

    Attributes:
        steps: The commands to run in order, empty when nothing was built.
        used_template: Whether a template produced the steps.
        temp_manager: Manager of the temporary file or directory, if one was made.
        error: Message explaining why the template or the fallback failed.
    """

    steps: List[Step] = field(default_factory=list)
    used_template: bool = False
    temp_manager: Optional[TempFileManager] = None
    error: Optional[str] = None


class TemplateProcessor:
    """Handles template-based command building.

    It retrieves the command template for a conversion, parses it once, fills
    in the file paths and falls back to a custom method when there is none.

    Attributes:
        converter_type: The type of converter (e.g., "image", "video").
        target_format: The target format extension in uppercase.

    Examples:
        >>> processor = TemplateProcessor(context, "video", "MP4")
        >>> built = processor.build_command_from_template(
        ...     input_file=Path("/tmp/input.avi"),
        ...     output_file=Path("/tmp/output.mp4")
        ... )
        >>> built.steps[0].argv
        ['ffmpeg', '-i', '/tmp/input.avi', '/tmp/output.mp4']
    """

    def __init__(
        self, context: AppContext, converter_type: str, target_format: str
    ) -> None:
        """Initialize the template processor.

        Args:
            context: Application services.
            converter_type: The converter type identifier (e.g., "image", "video").
            target_format: The target format extension (converted to uppercase).
        """
        self.logger = context.logger
        self.text = context.text
        self.settings_manager = context.settings
        self.validator = context.validator
        self.converter_type = converter_type
        self.target_format = target_format.upper()

    def build_command_from_template(
        self,
        fallback_method: Optional[Callable[[], object]] = None,
        input_file: Optional[Path] = None,
        output_file: Optional[Path] = None,
    ) -> BuiltCommand:
        """Build the steps of a conversion from its template.

        Retrieves the template from the configuration, with automatic fallback
        to a custom method if there is none or it cannot be processed.

        Args:
            fallback_method: Optional method to call if no template is found or
                           template processing fails.
            input_file: Path to the input file for template placeholder replacement.
            output_file: Path to the output file for template placeholder replacement.

        Returns:
            BuiltCommand: The steps, whether a template was used, the temporary
                file manager and the error message, if any.
        """
        self.logger.debug(
            "Building command from template for converter: {}, format: {}",
            self.converter_type,
            self.target_format,
        )
        source_format = self.validator.get_file_format(input_file) if input_file else ""
        template, rule = self.settings_manager.get_converter_template(
            self.converter_type, self.target_format, source_format
        )
        if template:
            self.logger.debug("Found template: {}", template)
            try:
                built = self._process_template(template, input_file, output_file, rule)
                self.logger.debug("Template processed successfully")
                return built
            except (KeyError, ValueError) as error:
                self.logger.error("Template processing failed: {}", str(error))
                error_message = self.text.Conversion.TEMPLATE_ERROR_MESSAGE.format(
                    error=str(error)
                )
                if fallback_method:
                    return self._use_fallback(fallback_method, error_message)
                return BuiltCommand(error=error_message)

        self.logger.debug("No template found, using fallback method")
        if fallback_method:
            return self._use_fallback(fallback_method)
        return BuiltCommand()

    def _process_template(
        self,
        template: Union[str, List[str]],
        input_file: Optional[Path],
        output_file: Optional[Path],
        rule: Optional[dict],
    ) -> BuiltCommand:
        """Parse a template and fill it in.

        Creates the temporary file or directory only when the template uses it.

        Args:
            template: The command template, one line or a list of lines.
            input_file: Path to the input file.
            output_file: Path to the output file.
            rule: Optional rule dictionary with template configuration.

        Returns:
            BuiltCommand: The steps and the temporary file manager.

        Raises:
            ValueError: If the template cannot be parsed.
        """
        self.logger.debug("Processing template: {}", template)
        parsed_template = CommandTemplate.parse(template)

        temp_dir_manager: Optional[TempFileManager] = None
        temp_file_manager: Optional[TempFileManager] = None
        temp_dir_path: Optional[Path] = None
        temp_file_path: Optional[Path] = None

        try:
            if parsed_template.uses("temp_dir"):
                self.logger.debug("Template requires temp directory")
                temp_dir_manager = TempFileManager(self.settings_manager, is_dir=True)
                temp_dir_path = temp_dir_manager.__enter__()
                self.logger.debug("Created temp dir: {}", temp_dir_path)

            if parsed_template.uses("temp_file"):
                self.logger.debug("Template requires temp file")
                suffix: str = self.settings_manager.get("temporary", {}).get(
                    "file_suffix", ".tmp"
                )
                if rule:
                    suffix = rule.get("temp_file_suffix", suffix)
                temp_file_manager = TempFileManager(
                    self.settings_manager, suffix=suffix
                )
                temp_file_path = temp_file_manager.__enter__()
                self.logger.debug("Created temp file: {}", temp_file_path)

            temp_manager = temp_file_manager or temp_dir_manager
            if temp_file_manager and temp_dir_manager:
                temp_file_manager.companions.append(temp_dir_manager)

            steps = parsed_template.render(
                self._placeholder_values(
                    input_file, output_file, temp_dir_path, temp_file_path
                )
            )
            if temp_dir_path or temp_file_path:
                steps = self._inject_file_validation(
                    steps, temp_dir_path, temp_file_path
                )
            self.logger.debug("Built steps: {}", [step.command_line for step in steps])

            return BuiltCommand(
                steps=steps, used_template=bool(steps), temp_manager=temp_manager
            )

        except Exception as error:
            self.logger.error("Template processing failed: {}", str(error))
            for created_manager in (temp_file_manager, temp_dir_manager):
                if created_manager:
                    with contextlib.suppress(Exception):
                        created_manager.__exit__(None, None, None)
            raise error

    def _placeholder_values(
        self,
        input_file: Optional[Path],
        output_file: Optional[Path],
        temp_dir: Optional[Path],
        temp_file: Optional[Path],
    ) -> Dict[str, str]:
        """Return the value of every placeholder a template can use.

        Args:
            input_file: Path to the input file, if any.
            output_file: Path to the output file, if any.
            temp_dir: Path to the temporary directory, if one was created.
            temp_file: Path to the temporary file, if one was created.

        Returns:
            Dict[str, str]: Placeholder names with their values.
        """
        values = {"format": self.target_format.lower()}

        if input_file:
            values["input"] = str(input_file)
            values["input_name"] = input_file.name
            values["input_stem"] = input_file.stem

        if output_file:
            values["output"] = str(output_file)
            values["output_dir"] = str(output_file.parent)

        if temp_file:
            values["temp_file"] = str(temp_file)

        if temp_dir:
            values["temp_dir"] = str(temp_dir)

        return values

    @staticmethod
    def _inject_file_validation(
        steps: List[Step],
        temp_dir_path: Optional[Path],
        temp_file_path: Optional[Path],
    ) -> List[Step]:
        """Check the intermediate file before a step moves it.

        A tool such as LibreOffice can exit with 0 without writing its output.
        Before a later ``mv``, ``cp`` or ``cat`` step reads a file inside the
        temporary directory (or the temporary file itself), a ``test -f`` step
        is inserted so the chain stops with a clear error.

        Args:
            steps: The steps of the conversion.
            temp_dir_path: Path to the temporary directory, if used.
            temp_file_path: Path to the temporary file, if used.

        Returns:
            List[Step]: The steps with the checks inserted.
        """
        validated_steps = steps[:1]

        for step in steps[1:]:
            source_file = TemplateProcessor._intermediate_source(
                step, temp_dir_path, temp_file_path
            )
            if source_file:
                validated_steps.append(Step.from_argv(["test", "-f", source_file]))
            validated_steps.append(step)

        return validated_steps

    @staticmethod
    def _intermediate_source(
        step: Step, temp_dir_path: Optional[Path], temp_file_path: Optional[Path]
    ) -> Optional[str]:
        """Return the temporary file a ``mv``, ``cp`` or ``cat`` step reads.

        Args:
            step: The step to inspect.
            temp_dir_path: Path to the temporary directory, if used.
            temp_file_path: Path to the temporary file, if used.

        Returns:
            Optional[str]: The first operand when it is inside the temporary
                directory or starts with the temporary file path, else None.
        """
        if step.uses_shell or step.argv[0] not in FILE_MOVING_TOOLS:
            return None

        operands = [
            argument for argument in step.argv[1:] if not argument.startswith("-")
        ]
        if not operands:
            return None

        source_file = operands[0]
        if temp_dir_path and source_file.startswith(f"{temp_dir_path}{os.sep}"):
            return source_file
        if temp_file_path and source_file.startswith(str(temp_file_path)):
            return source_file
        return None

    def _use_fallback(
        self, fallback_method: Callable[[], object], error_message: Optional[str] = None
    ) -> BuiltCommand:
        """Use fallback method when template processing fails.

        Executes a fallback command building method when template-based
        processing is not available or fails.

        Args:
            fallback_method: The fallback method to execute.
            error_message: Optional error message from template processing failure.

        Returns:
            BuiltCommand: An empty result carrying the error message.
        """
        try:
            fallback_method()
            return BuiltCommand(error=error_message)
        except Exception as error:
            return BuiltCommand(error=f"Fallback method failed: {str(error)}")
