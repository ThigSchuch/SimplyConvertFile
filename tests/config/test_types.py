"""Tests for the converter type definitions and the ``config`` package exports."""

from typing import Dict, Iterable, Set, Tuple

import pytest

from simplyconvertfile import config as config_package
from simplyconvertfile.config import types as config_types
from simplyconvertfile.config.formats import FormatConfiguration
from simplyconvertfile.config.settings import SettingsManager
from simplyconvertfile.config.types import ConversionRule, ConverterType, FormatGroup

EXPECTED_CONVERTER_TYPES: Dict[str, str] = {
    "IMAGE": "image",
    "VIDEO": "video",
    "AUDIO": "audio",
    "OFFICE": "office",
    "SPREADSHEET": "spreadsheet",
    "PRESENTATION": "presentation",
    "MARKUP": "markup",
    "DATA": "data",
    "ARCHIVE": "archive",
    "SPECIAL": "special",
}


class TestConverterType:
    """The ``ConverterType`` enumeration."""

    def test_members_and_values_match_the_documented_set(self) -> None:
        """Every converter type exists with its value and nothing else does."""
        members = {member.name: member.value for member in ConverterType}

        assert members == EXPECTED_CONVERTER_TYPES

    @pytest.mark.parametrize("member", list(ConverterType), ids=lambda member: member.name)
    def test_value_is_the_lowercase_member_name(self, member: ConverterType) -> None:
        """Values double as settings section prefixes such as ``image_rules``."""
        assert member.value == member.name.lower()

    @pytest.mark.parametrize("member", list(ConverterType), ids=lambda member: member.name)
    def test_members_can_be_looked_up_by_value(self, member: ConverterType) -> None:
        """``ConverterType("image")`` returns the ``IMAGE`` singleton."""
        assert ConverterType(member.value) is member

    @pytest.mark.parametrize(
        "value",
        ["document", "IMAGE", "Image", "", " image", "images"],
        ids=["retired-document", "uppercase", "capitalised", "empty", "space", "plural"],
    )
    def test_unknown_values_are_rejected(self, value: str) -> None:
        """Only the exact lower-case values are valid."""
        with pytest.raises(ValueError):
            ConverterType(value)

    def test_members_are_unique(self) -> None:
        """No two members share a value (which would make one an alias)."""
        values = [member.value for member in ConverterType]

        assert len(values) == len(set(values)) == len(ConverterType.__members__)


class TestConversionRule:
    """The ``ConversionRule`` dataclass."""

    @pytest.mark.parametrize(
        ("from_format", "to_format", "expected"),
        [
            ("gif", "mp4", ("GIF", "MP4")),
            ("Tar.Gz", "zip", ("TAR.GZ", "ZIP")),
            ("JPEG", "PNG", ("JPEG", "PNG")),
            ("mixedCase", "MiXeD", ("MIXEDCASE", "MIXED")),
            ("", "", ("", "")),
        ],
        ids=["lowercase", "dotted-mixed", "already-upper", "camel-case", "empty"],
    )
    def test_format_names_are_upper_cased(
        self, from_format: str, to_format: str, expected: Tuple[str, str]
    ) -> None:
        """Both format names are normalised in ``__post_init__``."""
        rule = ConversionRule(from_format, to_format, ConverterType.SPECIAL)

        assert (rule.from_format, rule.to_format) == expected

    def test_optional_fields_default_to_none(self) -> None:
        """Command template and temp file suffix are optional."""
        rule = ConversionRule("GIF", "MP4", ConverterType.VIDEO)

        assert rule.command_template is None
        assert rule.temp_file_suffix is None

    def test_other_fields_are_stored_unchanged(self) -> None:
        """Only the two format names are normalised."""
        rule = ConversionRule(
            from_format="mobi",
            to_format="docx",
            converter_type=ConverterType.SPECIAL,
            command_template="Convert '{input}' '{temp_file}.Epub'",
            temp_file_suffix=".Epub",
        )

        assert rule.converter_type is ConverterType.SPECIAL
        assert rule.command_template == "Convert '{input}' '{temp_file}.Epub'"
        assert rule.temp_file_suffix == ".Epub"

    def test_rules_differing_only_in_name_case_are_equal(self) -> None:
        """Dataclass equality sees the normalised names."""
        lower = ConversionRule("gif", "mp4", ConverterType.VIDEO, "ffmpeg")
        upper = ConversionRule("GIF", "MP4", ConverterType.VIDEO, "ffmpeg")

        assert lower == upper

    def test_rules_with_different_templates_are_not_equal(self) -> None:
        """The command template takes part in equality."""
        first = ConversionRule("GIF", "MP4", ConverterType.VIDEO, "ffmpeg")
        second = ConversionRule("GIF", "MP4", ConverterType.VIDEO, "convert")

        assert first != second


class TestFormatGroup:
    """The ``FormatGroup`` dataclass."""

    def test_formats_and_default_formats_are_upper_cased(self) -> None:
        """``__post_init__`` normalises both collections."""
        group = FormatGroup(
            name="IMAGE",
            formats={"jpg", "Png", "WEBP"},
            default_converter=ConverterType.IMAGE,
            default_formats=["png", "Jpeg"],
        )

        assert group.formats == {"JPG", "PNG", "WEBP"}
        assert group.default_formats == ["PNG", "JPEG"]

    def test_internal_conversions_default_to_true(self) -> None:
        """Groups allow conversions between their own formats unless disabled."""
        group = FormatGroup("DATA", {"JSON"}, ConverterType.DATA, ["JSON"])

        assert group.internal_conversions is True

    def test_internal_conversions_can_be_disabled(self) -> None:
        """The flag is stored as given."""
        group = FormatGroup(
            "DATA", {"JSON"}, ConverterType.DATA, ["JSON"], internal_conversions=False
        )

        assert group.internal_conversions is False

    def test_names_differing_only_in_case_collapse_into_one_format(self) -> None:
        """Upper-casing happens before the set is built."""
        group = FormatGroup("IMAGE", {"jpg", "JPG", "Jpg"}, ConverterType.IMAGE, [])

        assert group.formats == {"JPG"}

    def test_default_formats_keep_order_and_duplicates(self) -> None:
        """The default list is a priority order, not a set."""
        group = FormatGroup(
            "IMAGE", {"PNG"}, ConverterType.IMAGE, ["png", "jpeg", "png"]
        )

        assert group.default_formats == ["PNG", "JPEG", "PNG"]

    @pytest.mark.parametrize(
        "formats",
        [
            ["png", "jpg"],
            ("png", "jpg"),
            frozenset({"png", "jpg"}),
            (name for name in ("png", "jpg")),
        ],
        ids=["list", "tuple", "frozenset", "generator"],
    )
    def test_any_iterable_of_formats_becomes_a_set(self, formats: Iterable[str]) -> None:
        """The formats are rebuilt as a plain ``set``."""
        group = FormatGroup("IMAGE", formats, ConverterType.IMAGE, [])

        assert group.formats == {"PNG", "JPG"}
        assert type(group.formats) is set

    def test_name_and_converter_are_left_untouched(self) -> None:
        """Only formats and default formats are normalised."""
        group = FormatGroup("image", {"png"}, ConverterType.IMAGE, ["png"])

        assert group.name == "image"
        assert group.default_converter is ConverterType.IMAGE

    def test_empty_collections_are_accepted(self) -> None:
        """A group without formats or defaults is valid."""
        group = FormatGroup("EMPTY", set(), ConverterType.DATA, [])

        assert group.formats == set()
        assert group.default_formats == []

    def test_group_does_not_share_the_callers_set(self) -> None:
        """Mutating the input afterwards does not change the group."""
        source_formats: Set[str] = {"png"}
        group = FormatGroup("IMAGE", source_formats, ConverterType.IMAGE, [])

        source_formats.add("gif")

        assert group.formats == {"PNG"}


class TestPackageExports:
    """The public names re-exported by ``simplyconvertfile.config``."""

    def test_all_lists_the_public_names(self) -> None:
        """``__all__`` names exactly the documented objects."""
        assert sorted(config_package.__all__) == sorted(
            [
                "ConversionRule",
                "ConverterType",
                "FormatConfiguration",
                "FormatGroup",
                "SettingsManager",
                "format_config",
                "settings_manager",
            ]
        )

    def test_every_exported_name_exists(self) -> None:
        """Nothing in ``__all__`` is missing from the package namespace."""
        for name in config_package.__all__:
            assert hasattr(config_package, name), name

    def test_type_exports_are_the_objects_defined_in_types(self) -> None:
        """The package re-exports rather than copies the type definitions."""
        assert config_package.ConversionRule is config_types.ConversionRule
        assert config_package.ConverterType is config_types.ConverterType
        assert config_package.FormatGroup is config_types.FormatGroup

    def test_singletons_are_instances_of_the_exported_classes(self) -> None:
        """``format_config`` and ``settings_manager`` are ready-made instances."""
        assert isinstance(config_package.format_config, FormatConfiguration)
        assert isinstance(config_package.settings_manager, SettingsManager)
        assert config_package.FormatConfiguration is FormatConfiguration
        assert config_package.SettingsManager is SettingsManager
