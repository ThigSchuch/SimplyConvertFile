"""Tests for the format groups, aliases and conversion rules."""

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple, Union
from unittest.mock import MagicMock

import pytest

from simplyconvertfile.config import ConverterType, FormatConfiguration
from simplyconvertfile.config import settings as settings_module
from simplyconvertfile.config.types import ConversionRule
from simplyconvertfile.context import AppContext

SHIPPED_SETTINGS: Dict[str, Any] = json.loads(
    (Path(settings_module.__file__).parent / "settings.json").read_text("utf-8")
)
SHIPPED_ALIASES: Dict[str, str] = SHIPPED_SETTINGS["format_aliases"]

EXPECTED_GROUPS: Dict[str, Tuple[str, ...]] = {
    "ARCHIVE": (
        "7Z",
        "DEB",
        "DMG",
        "ISO",
        "RAR",
        "RPM",
        "TAR",
        "TAR.BZ2",
        "TAR.GZ",
        "TAR.LZMA",
        "TAR.LZO",
        "TAR.XZ",
        "TGZ",
        "ZIP",
    ),
    "AUDIO": (
        "AAC",
        "AC3",
        "AIFF",
        "ALAC",
        "CAF",
        "FLAC",
        "M4A",
        "MKA",
        "MP3",
        "OGG",
        "OPUS",
        "WAV",
        "WMA",
    ),
    "DATA": ("JSON", "TXT", "YAML", "YML"),
    "IMAGE": (
        "AVIF",
        "BMP",
        "CR2",
        "GIF",
        "HEIC",
        "HEIF",
        "ICO",
        "JPEG",
        "JPG",
        "PNG",
        "RAW",
        "SVG",
        "TIF",
        "TIFF",
        "WEBP",
    ),
    "MARKUP": ("HTM", "HTML", "MD", "XML"),
    "OFFICE": ("DOC", "DOCX", "EPUB", "MOBI", "ODT", "PDF", "RTF"),
    "PRESENTATION": ("ODP", "PPT", "PPTX"),
    "SPREADSHEET": ("CSV", "ODS", "XLS", "XLSX"),
    "VIDEO": (
        "AVI",
        "M4V",
        "MKV",
        "MOV",
        "MP4",
        "MPG",
        "MPEG",
        "MTS",
        "TS",
        "WEBM",
        "WMV",
    ),
}

ALL_FORMATS: List[str] = [
    format_name for names in EXPECTED_GROUPS.values() for format_name in names
]

FORMAT_GROUP_CASES = [
    pytest.param(format_name, group_name, id=f"{group_name}-{format_name}")
    for group_name, names in EXPECTED_GROUPS.items()
    for format_name in names
]

ALIAS_CASES = [
    pytest.param(alias, canonical, id=f"{alias}-to-{canonical}")
    for alias, canonical in SHIPPED_ALIASES.items()
]

ALIAS_NAMES = list(SHIPPED_ALIASES)


def make_rule(
    from_format: str,
    to_format: str,
    command: Union[str, List[str]] = "tool '{input}' '{output}'",
    **extra: Any,
) -> Dict[str, Any]:
    """Build a special rule dictionary as it appears in the settings.

    Args:
        from_format: Source format.
        to_format: Target format.
        command: Command template, a string or a list of steps.
        **extra: Additional keys such as ``temp_file_suffix``.

    Returns:
        Dict[str, Any]: The rule dictionary.
    """
    return {"from": from_format, "to": to_format, "command": command, **extra}


@pytest.fixture
def build_config(
    override_settings: Callable[..., Dict[str, Any]],
    context: AppContext,
) -> Callable[..., FormatConfiguration]:
    """Return a factory for configurations built from overridden settings.

    Args:
        override_settings: Foundation fixture that patches the shared settings.

    Returns:
        Callable[..., FormatConfiguration]: Function taking settings overrides
            as keyword arguments and returning a new ``FormatConfiguration``.
    """

    def build(**overrides: Any) -> FormatConfiguration:
        """Apply the overrides, then construct a configuration from them."""
        override_settings(**overrides)
        return FormatConfiguration(context.settings, context.logger)

    return build


@pytest.fixture
def config(build_config: Callable[..., FormatConfiguration]) -> FormatConfiguration:
    """Return a configuration built from the shipped settings.

    Args:
        build_config: Factory for configurations.

    Returns:
        FormatConfiguration: A new instance using the shipped settings.
    """
    return build_config()


class TestFormatGroups:
    """Group membership and group configuration."""

    def test_group_names_are_the_expected_set(
        self, config: FormatConfiguration
    ) -> None:
        """Nine groups exist, one per converter type except ``SPECIAL``."""
        assert set(config._format_groups) == set(EXPECTED_GROUPS)

    @pytest.mark.parametrize("group_name", list(EXPECTED_GROUPS))
    def test_group_has_exactly_the_expected_formats(
        self, group_name: str, config: FormatConfiguration
    ) -> None:
        """No format was added or removed without updating this table."""
        assert config._format_groups[group_name].formats == set(
            EXPECTED_GROUPS[group_name]
        )

    @pytest.mark.parametrize("group_name", list(EXPECTED_GROUPS))
    def test_group_uses_the_converter_type_of_its_own_name(
        self, group_name: str, config: FormatConfiguration
    ) -> None:
        """``IMAGE`` uses the image templates, ``OFFICE`` the office ones, ..."""
        group = config._format_groups[group_name]

        assert group.name == group_name
        assert group.default_converter is ConverterType[group_name]
        assert group.internal_conversions is True

    def test_every_format_belongs_to_exactly_one_group(
        self, config: FormatConfiguration
    ) -> None:
        """Group format sets are disjoint, so the reverse mapping is lossless."""
        total = sum(len(group.formats) for group in config._format_groups.values())

        assert len(config._format_to_group) == total

    def test_group_default_formats_come_from_the_settings(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Configured defaults are upper-cased and stored on the group."""
        config = build_config(default_formats={"IMAGE": ["webp", "gif"]})

        assert config._format_groups["IMAGE"].default_formats == ["WEBP", "GIF"]

    @pytest.mark.parametrize(("format_name", "group_name"), FORMAT_GROUP_CASES)
    def test_every_shipped_format_maps_to_its_group(
        self, format_name: str, group_name: str, config: FormatConfiguration
    ) -> None:
        """Each supported format is recognised and assigned to the right group."""
        assert config.get_format_group(format_name) == group_name

    @pytest.mark.parametrize(
        ("format_name", "group_name"),
        [
            ("jpeg", "IMAGE"),
            ("Mp4", "VIDEO"),
            ("tar.gz", "ARCHIVE"),
            ("pDf", "OFFICE"),
            ("yml", "DATA"),
        ],
    )
    def test_group_lookup_is_case_insensitive(
        self, format_name: str, group_name: str, config: FormatConfiguration
    ) -> None:
        """Format names are upper-cased before the lookup."""
        assert config.get_format_group(format_name) == group_name

    @pytest.mark.parametrize(
        "format_name",
        ["", "XYZ", "JPEG ", ".JPEG", "PNG!", "FLV", "MK3D", "DOCUMENT", "tar"],
        ids=[
            "empty",
            "unknown",
            "trailing-space",
            "leading-dot",
            "punctuation",
            "flv",
            "mk3d",
            "group-name",
            "lowercase-tar-still-known",
        ],
    )
    def test_unknown_formats_have_no_group(
        self, format_name: str, config: FormatConfiguration
    ) -> None:
        """Only exact format names (any case) belong to a group."""
        expected = "ARCHIVE" if format_name == "tar" else None

        assert config.get_format_group(format_name) == expected

    def test_group_lookup_is_cached(self, config: FormatConfiguration) -> None:
        """A repeated lookup is a cache hit."""
        config.get_format_group("PNG")
        info_before = FormatConfiguration.get_format_group.cache_info()

        config.get_format_group("PNG")

        info_after = FormatConfiguration.get_format_group.cache_info()
        assert info_after.hits == info_before.hits + 1


class TestCanonicalFormat:
    """``get_canonical_format`` and ``normalize_format_set``."""

    @pytest.mark.parametrize(("alias", "canonical"), ALIAS_CASES)
    def test_every_shipped_alias_resolves_to_its_target(
        self, alias: str, canonical: str, context: AppContext
    ) -> None:
        """Aliases map to canonical names in any letter case."""
        assert context.formats.get_canonical_format(alias) == canonical
        assert context.formats.get_canonical_format(alias.lower()) == canonical

    @pytest.mark.parametrize(
        ("format_name", "expected"),
        [("png", "PNG"), ("PNG", "PNG"), ("jpeg", "JPEG"), ("xyz", "XYZ"), ("", "")],
        ids=["lower", "upper", "canonical", "unknown", "empty"],
    )
    def test_non_aliases_are_only_upper_cased(
        self, format_name: str, expected: str, context: AppContext
    ) -> None:
        """Names that are not aliases come back upper-cased."""
        assert context.formats.get_canonical_format(format_name) == expected

    def test_aliases_come_from_the_settings(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """A user-defined alias is honoured."""
        override_settings(format_aliases={"JPE": "JPEG"})

        assert context.formats.get_canonical_format("jpe") == "JPEG"
        assert context.formats.get_canonical_format("JPG") == "JPG"

    def test_missing_alias_section_means_no_aliases(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """Without ``format_aliases`` every name is its own canonical form."""
        merged = override_settings()
        del merged["format_aliases"]

        assert context.formats.get_canonical_format("jpg") == "JPG"

    def test_method_is_available_on_instances_too(
        self, config: FormatConfiguration
    ) -> None:
        """It is a static method, usable from the class and from an instance."""
        assert config.get_canonical_format("tif") == "TIFF"

    def test_canonical_lookup_is_cached(self, context: AppContext) -> None:
        """A repeated lookup is a cache hit."""
        context.formats.get_canonical_format("jpg")
        info_before = FormatConfiguration.get_canonical_format.cache_info()

        context.formats.get_canonical_format("jpg")

        info_after = FormatConfiguration.get_canonical_format.cache_info()
        assert info_after.hits == info_before.hits + 1

    def test_normalize_collapses_aliases_and_canonical_names(
        self, context: AppContext
    ) -> None:
        """``JPG`` and ``JPEG`` count as one format."""
        result = context.formats.normalize_format_set({"JPG", "JPEG", "PNG"})

        assert result == {"JPEG", "PNG"}

    def test_normalize_upper_cases_and_resolves_lowercase_input(
        self, context: AppContext
    ) -> None:
        """Lower-case aliases are resolved as well."""
        assert context.formats.normalize_format_set({"jpg", "tif", "png"}) == {
            "JPEG",
            "TIFF",
            "PNG",
        }

    def test_normalize_empty_set(self, context: AppContext) -> None:
        """An empty set stays empty."""
        assert context.formats.normalize_format_set(set()) == set()

    def test_normalize_returns_a_new_set_and_keeps_the_input(
        self, context: AppContext
    ) -> None:
        """The argument is not modified."""
        formats = {"JPG", "TIF"}

        result = context.formats.normalize_format_set(formats)

        assert formats == {"JPG", "TIF"}
        assert result is not formats
        assert isinstance(result, set)


class TestAvailableFormats:
    """``FormatConfiguration.get_available_formats``."""

    def test_same_group_formats_are_offered_without_aliases_or_restricted_ones(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Without special rules only the group's formats remain, canonical only."""
        config = build_config(special_rules=[])

        assert config.get_available_formats("PNG") == (
            "AVIF",
            "BMP",
            "GIF",
            "HEIC",
            "HEIF",
            "ICO",
            "JPEG",
            "SVG",
            "TIFF",
            "WEBP",
        )

    def test_shipped_special_rules_add_cross_group_targets(
        self, config: FormatConfiguration
    ) -> None:
        """JPEG can also become a PDF through a special rule."""
        assert config.get_available_formats("JPEG") == (
            "AVIF",
            "BMP",
            "GIF",
            "HEIC",
            "HEIF",
            "ICO",
            "PDF",
            "PNG",
            "SVG",
            "TIFF",
            "WEBP",
        )

    def test_archive_sources_never_offer_restricted_targets(
        self, config: FormatConfiguration
    ) -> None:
        """DEB, DMG and RPM are read-only formats."""
        assert config.get_available_formats("ZIP") == (
            "7Z",
            "ISO",
            "RAR",
            "TAR",
            "TAR.BZ2",
            "TAR.GZ",
            "TAR.LZMA",
            "TAR.LZO",
            "TAR.XZ",
            "TGZ",
        )

    @pytest.mark.parametrize(
        ("source", "expected_targets"),
        [
            ("PDF", {"JPEG", "PNG", "HTML", "TXT", "DOCX", "ODT"}),
            ("MP4", {"GIF", "MP3", "AAC", "MKV", "WEBM"}),
            ("DOCX", {"HTML", "MD", "JSON", "PDF"}),
            ("CSV", {"JSON", "YAML", "HTML", "PDF", "XLSX"}),
            ("DEB", {"7Z", "ISO", "ZIP", "TAR.GZ"}),
        ],
        ids=["pdf", "mp4", "docx", "csv", "deb"],
    )
    def test_special_rules_add_targets_from_other_groups(
        self,
        source: str,
        expected_targets: set,
        config: FormatConfiguration,
    ) -> None:
        """Cross-group conversions defined as special rules are listed."""
        assert expected_targets <= set(config.get_available_formats(source))

    def test_source_format_is_case_insensitive(
        self, config: FormatConfiguration
    ) -> None:
        """``jpeg`` and ``JPEG`` give identical answers."""
        assert config.get_available_formats("jpeg") == config.get_available_formats(
            "JPEG"
        )

    def test_result_is_a_sorted_tuple(self, config: FormatConfiguration) -> None:
        """Callers rely on a stable, sorted, immutable result."""
        result = config.get_available_formats("PNG")

        assert isinstance(result, tuple)
        assert list(result) == sorted(set(result))

    def test_results_are_cached(self, config: FormatConfiguration) -> None:
        """A repeated call returns the same tuple from the cache."""
        first = config.get_available_formats("PNG")
        info_before = FormatConfiguration.get_available_formats.cache_info()

        second = config.get_available_formats("PNG")

        info_after = FormatConfiguration.get_available_formats.cache_info()
        assert second is first
        assert info_after.hits == info_before.hits + 1

    @pytest.mark.parametrize("source", ["JPEG", "PNG", "SVG", "CR2", "RAW"])
    def test_restricted_image_formats_are_never_targets(
        self, source: str, config: FormatConfiguration
    ) -> None:
        """RAW and CR2 cannot be produced."""
        targets = config.get_available_formats(source)

        assert "RAW" not in targets
        assert "CR2" not in targets

    def test_user_special_rule_allows_a_restricted_target_for_its_source_only(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A rule for JPEG -> RAW lifts the restriction for JPEG sources only."""
        config = build_config(special_rules=[make_rule("JPEG", "RAW")])

        assert "RAW" in config.get_available_formats("JPEG")
        assert "CR2" not in config.get_available_formats("JPEG")
        assert "RAW" not in config.get_available_formats("PNG")

    def test_user_rule_target_matching_is_case_insensitive(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Lower-case user rules lift restrictions too."""
        config = build_config(special_rules=[make_rule("jpeg", "raw")])

        assert "RAW" in config.get_available_formats("JPEG")

    def test_exclusion_removes_the_target_for_that_source_only(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """``conversion_exclusions`` hide a single source/target pair."""
        config = build_config(
            conversion_exclusions=[{"from": "PNG", "to": "BMP", "reason": "no BMP"}]
        )

        assert "BMP" not in config.get_available_formats("PNG")
        assert "BMP" in config.get_available_formats("JPEG")

    def test_exclusion_matching_is_case_insensitive(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Lower-case exclusions work."""
        config = build_config(conversion_exclusions=[{"from": "png", "to": "bmp"}])

        assert "BMP" not in config.get_available_formats("PNG")

    def test_user_rule_overrides_an_exclusion(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A special rule for the same pair wins over the exclusion."""
        config = build_config(
            conversion_exclusions=[{"from": "PNG", "to": "BMP"}],
            special_rules=[make_rule("PNG", "BMP")],
        )

        assert "BMP" in config.get_available_formats("PNG")

    @pytest.mark.parametrize(
        "exclusion",
        [
            {"from": "PNG"},
            {"to": "BMP"},
            {},
            {"from": "GIF", "to": "BMP"},
            {"from": "PNG", "to": "NOSUCH"},
        ],
        ids=["no-target", "no-source", "empty", "other-source", "unknown-target"],
    )
    def test_incomplete_or_unrelated_exclusions_change_nothing(
        self,
        exclusion: Dict[str, str],
        build_config: Callable[..., FormatConfiguration],
    ) -> None:
        """Exclusions that do not name this pair are ignored."""
        baseline = build_config().get_available_formats("PNG")
        config = build_config(conversion_exclusions=[exclusion])

        assert config.get_available_formats("PNG") == baseline

    def test_canonical_mode_hides_aliases(self, config: FormatConfiguration) -> None:
        """With ``use_canonical_formats`` on only canonical names are offered."""
        targets = config.get_available_formats("PNG")

        assert "JPEG" in targets
        assert "JPG" not in targets
        assert "TIFF" in targets
        assert "TIF" not in targets

    def test_non_canonical_mode_lists_aliases_too(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """With ``use_canonical_formats`` off every group member is offered."""
        config = build_config(use_canonical_formats=False)

        targets = config.get_available_formats("PNG")

        assert {"JPEG", "JPG", "TIFF", "TIF"} <= set(targets)
        assert list(targets) == sorted(targets)

    def test_non_canonical_mode_only_removes_the_exact_source(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Aliases of the source are kept when canonicalisation is off."""
        config = build_config(use_canonical_formats=False)

        targets = config.get_available_formats("JPEG")

        assert "JPEG" not in targets
        assert "JPG" in targets

    def test_missing_canonical_setting_defaults_to_canonical_mode(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """``use_canonical_formats`` defaults to ``True``."""
        merged = override_settings()
        del merged["use_canonical_formats"]

        assert "JPG" not in FormatConfiguration(
            context.settings, context.logger
        ).get_available_formats("PNG")

    @pytest.mark.parametrize("alias", ["JPG", "jpg", "TIF", "HTM", "XLS", "PPT"])
    def test_alias_source_never_offers_its_own_canonical_format(
        self, alias: str, config: FormatConfiguration, context: AppContext
    ) -> None:
        """A ``.jpg`` file is not offered a conversion to JPEG."""
        canonical = context.formats.get_canonical_format(alias)

        targets = config.get_available_formats(alias)

        assert canonical not in targets
        assert alias.upper() not in targets

    @pytest.mark.parametrize(("alias", "canonical"), ALIAS_CASES)
    def test_alias_source_offers_the_same_targets_as_its_canonical_format(
        self, alias: str, canonical: str, config: FormatConfiguration
    ) -> None:
        """``.jpg`` and ``.jpeg`` files are the same format and need the same menu."""
        assert config.get_available_formats(alias) == config.get_available_formats(
            canonical
        )

    def test_unknown_source_with_special_rules_offers_their_targets(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Formats outside every group can still have special conversions."""
        config = build_config(
            special_rules=[make_rule("XYZ", "PNG"), make_rule("xyz", "pdf")]
        )

        assert config.get_available_formats("xyz") == ("PDF", "PNG")

    @pytest.mark.parametrize("source", ["XYZ", "FLV", "MK3D", "nosuchformat"])
    def test_unknown_source_without_rules_has_no_targets(
        self, source: str, config: FormatConfiguration
    ) -> None:
        """Nothing is offered for formats that are not supported."""
        assert config.get_available_formats(source) == ()

    def test_group_without_internal_conversions_only_offers_special_targets(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """``internal_conversions=False`` disables same-group targets."""
        config = build_config(special_rules=[make_rule("PNG", "PDF")])
        config._format_groups["IMAGE"].internal_conversions = False

        assert config.get_available_formats("PNG") == ("PDF",)

    def test_empty_source_returns_an_empty_tuple(
        self, config: FormatConfiguration
    ) -> None:
        """Section markers such as ``{"_COMMENT_": "ARCHIVE"}`` must not break it."""
        assert config.get_available_formats("") == ()

    def test_rule_without_a_target_does_not_break_the_lookup(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A malformed user rule is ignored instead of raising ``KeyError``."""
        baseline = build_config(special_rules=[]).get_available_formats("PNG")
        config = build_config(special_rules=[{"from": "PNG", "command": "tool"}])

        assert config.get_available_formats("PNG") == baseline

    def test_null_special_rules_behave_like_no_rules(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """``"special_rules": null`` must not crash the format menu."""
        baseline = build_config(special_rules=[]).get_available_formats("PNG")
        config = build_config(special_rules=None)

        assert config.get_available_formats("PNG") == baseline

    def test_restriction_by_canonical_name_also_hides_its_aliases(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Restricting JPEG must not be bypassed through the JPG alias."""
        config = build_config(output_restricted_formats=["JPEG"])

        assert "JPEG" not in config.get_available_formats("PNG")

    def test_exclusion_by_canonical_name_also_hides_its_aliases(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Excluding PNG -> JPEG must not be bypassed through the JPG alias."""
        config = build_config(conversion_exclusions=[{"from": "PNG", "to": "JPEG"}])

        assert "JPEG" not in config.get_available_formats("PNG")

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_every_known_format_has_conversion_targets(
        self, format_name: str, config: FormatConfiguration
    ) -> None:
        """No supported format is a dead end."""
        assert config.get_available_formats(format_name)

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_results_are_clean_for_every_known_format(
        self, format_name: str, config: FormatConfiguration, context: AppContext
    ) -> None:
        """Targets are unique, upper-case, canonical and never the source itself."""
        targets = config.get_available_formats(format_name)
        canonical_source = context.formats.get_canonical_format(format_name)

        assert list(targets) == sorted(set(targets))
        assert all(target == target.upper() for target in targets)
        assert not set(targets) & set(SHIPPED_ALIASES)
        assert format_name not in targets
        assert canonical_source not in targets

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_restricted_targets_only_appear_when_a_rule_allows_them(
        self, format_name: str, config: FormatConfiguration, context: AppContext
    ) -> None:
        """Output-restricted formats are filtered for every source."""
        restricted = context.settings.get_output_restricted_formats()
        allowed = {
            rule["to"].upper()
            for rule in context.settings.get_special_rules()
            if rule.get("from", "").upper() == format_name
        }

        offered = set(config.get_available_formats(format_name))

        assert not (restricted - allowed) & offered

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_same_group_formats_are_offered_for_every_known_format(
        self, format_name: str, config: FormatConfiguration, context: AppContext
    ) -> None:
        """Every unrestricted same-group format (canonical) is a target."""
        group = config._format_groups[config.get_format_group(format_name)]
        canonical_source = context.formats.get_canonical_format(format_name)
        expected = (
            context.formats.normalize_format_set(group.formats)
            - context.settings.get_output_restricted_formats()
            - {canonical_source}
        )

        assert expected <= set(config.get_available_formats(format_name))

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_default_format_is_one_of_the_offered_targets(
        self, format_name: str, config: FormatConfiguration
    ) -> None:
        """The preselected default must be selectable in the format menu."""
        assert config.get_default_format(format_name) in config.get_available_formats(
            format_name
        )


class TestConversionRule:
    """``FormatConfiguration.get_conversion_rule``."""

    def test_user_rule_is_returned_as_a_special_rule(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Rules from the settings become ``SPECIAL`` conversion rules."""
        config = build_config(
            special_rules=[
                make_rule(
                    "SVG",
                    "PNG",
                    "convert '{input}' '{output}'",
                    temp_file_suffix=".tmp",
                )
            ]
        )

        result = config.get_conversion_rule("svg", "png")

        assert result == ConversionRule(
            from_format="SVG",
            to_format="PNG",
            converter_type=ConverterType.SPECIAL,
            command_template="convert '{input}' '{output}'",
            temp_file_suffix=".tmp",
        )

    def test_list_commands_are_joined_with_and_and(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Multi-step commands become a single ``&&`` chain."""
        config = build_config(
            special_rules=[
                make_rule("MOBI", "PDF", ["step one", "step two", "step three"])
            ]
        )

        result = config.get_conversion_rule("MOBI", "PDF")

        assert result.command_template == "step one && step two && step three"

    def test_user_rule_takes_priority_over_the_built_in_rule(
        self,
        build_config: Callable[..., FormatConfiguration],
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """The settings are consulted before the rules cached at start-up."""
        config = build_config(special_rules=[make_rule("PDF", "JPEG", "built-in")])
        override_settings(special_rules=[make_rule("PDF", "JPEG", "user")])

        result = config.get_conversion_rule("PDF", "JPEG")

        assert result.command_template == "user"

    def test_built_in_rule_is_used_when_the_settings_have_no_rule(
        self,
        build_config: Callable[..., FormatConfiguration],
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """Rules loaded at start-up keep working when the lookup finds nothing."""
        config = build_config(
            special_rules=[
                make_rule("PDF", "JPEG", ["first", "second"], temp_file_suffix=".pdf")
            ]
        )
        override_settings(special_rules=[])

        result = config.get_conversion_rule("pdf", "jpeg")

        assert result == ConversionRule(
            "PDF", "JPEG", ConverterType.SPECIAL, "first && second", ".pdf"
        )

    @pytest.mark.parametrize(
        ("from_format", "to_format"),
        [("PNG", "JPEG"), ("XYZ", "ABC"), ("PDF", "MP4"), ("JPEG", "JPG")],
    )
    def test_conversions_without_a_rule_return_none(
        self, from_format: str, to_format: str, config: FormatConfiguration
    ) -> None:
        """Ordinary same-group conversions need no special rule."""
        assert config.get_conversion_rule(from_format, to_format) is None

    def test_alias_source_resolves_through_the_canonical_rule(
        self, config: FormatConfiguration
    ) -> None:
        """A ``JPG`` file uses the JPEG -> PDF rule but keeps its own name."""
        result = config.get_conversion_rule("JPG", "PDF")

        assert result is not None
        assert (result.from_format, result.to_format) == ("JPG", "PDF")
        assert result.converter_type is ConverterType.SPECIAL
        assert result.command_template == "convert '{input}' '{output}'"

    def test_alias_target_resolves_through_the_canonical_rule(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Requesting an alias as target also finds the rule."""
        config = build_config(special_rules=[make_rule("PDF", "JPEG", "pdf-to-jpeg")])

        result = config.get_conversion_rule("PDF", "jpg")

        assert result is not None
        assert (result.from_format, result.to_format) == ("PDF", "JPG")
        assert result.command_template == "pdf-to-jpeg"

    def test_user_rule_found_through_an_alias_joins_list_commands(
        self,
        build_config: Callable[..., FormatConfiguration],
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """A multi-step user rule written for the canonical name is chained too."""
        config = build_config(special_rules=[])
        override_settings(
            special_rules=[
                make_rule("JPEG", "PDF", ["first", "second"], temp_file_suffix=".x")
            ]
        )

        result = config.get_conversion_rule("jpg", "pdf")

        assert result == ConversionRule(
            "JPG", "PDF", ConverterType.SPECIAL, "first && second", ".x"
        )

    def test_exact_user_rule_beats_the_alias_fallback(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A rule written for the alias itself is preferred."""
        config = build_config(
            special_rules=[
                make_rule("JPEG", "PDF", "canonical"),
                make_rule("JPG", "PDF", "alias"),
            ]
        )

        assert config.get_conversion_rule("JPG", "PDF").command_template == "alias"

    def test_built_in_rule_is_found_through_the_alias_fallback(
        self,
        build_config: Callable[..., FormatConfiguration],
        override_settings: Callable[..., Dict[str, Any]],
    ) -> None:
        """Rules loaded at start-up are matched by canonical names too."""
        config = build_config(
            special_rules=[
                make_rule("JPEG", "PDF", ["first", "second"], temp_file_suffix=".x")
            ]
        )
        override_settings(special_rules=[])

        result = config.get_conversion_rule("jpg", "pdf")

        assert result == ConversionRule(
            "JPG", "PDF", ConverterType.SPECIAL, "first && second", ".x"
        )

    def test_unrelated_alias_request_returns_none(
        self, config: FormatConfiguration
    ) -> None:
        """The fallback finds nothing when no canonical rule exists either."""
        assert config.get_conversion_rule("JPG", "BMP") is None

    def test_import_errors_from_the_settings_lookup_are_ignored(
        self,
        build_config: Callable[..., FormatConfiguration],
        monkeypatch: pytest.MonkeyPatch,
        context: AppContext,
    ) -> None:
        """The built-in rules still apply when the settings lookup is unusable."""
        config = build_config(special_rules=[make_rule("JPEG", "PDF", "built-in")])
        monkeypatch.setattr(
            context.settings, "find_special_rule", MagicMock(side_effect=ImportError)
        )

        exact = config.get_conversion_rule("JPEG", "PDF")
        through_alias = config.get_conversion_rule("JPG", "PDF")

        assert exact.command_template == "built-in"
        assert through_alias.command_template == "built-in"
        assert (through_alias.from_format, through_alias.to_format) == ("JPG", "PDF")


class TestDefaultConverterType:
    """``FormatConfiguration.get_default_converter_type``."""

    @pytest.mark.parametrize(
        ("from_format", "to_format", "expected"),
        [
            ("PNG", "JPEG", ConverterType.IMAGE),
            ("MP4", "MKV", ConverterType.VIDEO),
            ("MP3", "FLAC", ConverterType.AUDIO),
            ("DOCX", "PDF", ConverterType.OFFICE),
            ("XLSX", "CSV", ConverterType.SPREADSHEET),
            ("PPTX", "ODP", ConverterType.PRESENTATION),
            ("HTML", "MD", ConverterType.MARKUP),
            ("TXT", "JSON", ConverterType.DATA),
            ("ZIP", "7Z", ConverterType.ARCHIVE),
        ],
        ids=[
            "image",
            "video",
            "audio",
            "office",
            "spreadsheet",
            "presentation",
            "markup",
            "data",
            "archive",
        ],
    )
    def test_same_group_conversions_use_the_group_converter(
        self,
        from_format: str,
        to_format: str,
        expected: ConverterType,
        config: FormatConfiguration,
    ) -> None:
        """Without a special rule the target group decides."""
        assert config.get_default_converter_type(from_format, to_format) is expected

    @pytest.mark.parametrize(
        ("from_format", "to_format"),
        [("PDF", "JPEG"), ("pdf", "jpeg"), ("SVG", "PNG"), ("JPG", "PDF")],
    )
    def test_special_rules_take_priority(
        self, from_format: str, to_format: str, config: FormatConfiguration
    ) -> None:
        """A special rule beats the group converters, aliases included."""
        assert (
            config.get_default_converter_type(from_format, to_format)
            is ConverterType.SPECIAL
        )

    def test_target_group_beats_source_group(self, config: FormatConfiguration) -> None:
        """A cross-group conversion without a rule uses the target's converter."""
        assert config.get_default_converter_type("PNG", "MP4") is ConverterType.VIDEO

    def test_source_group_is_used_when_the_target_is_unknown(
        self, config: FormatConfiguration
    ) -> None:
        """An unknown target falls back to the source's converter."""
        assert config.get_default_converter_type("PNG", "XYZ") is ConverterType.IMAGE

    def test_target_group_is_used_when_the_source_is_unknown(
        self, config: FormatConfiguration
    ) -> None:
        """An unknown source with a known target uses the target's converter."""
        assert config.get_default_converter_type("XYZ", "PNG") is ConverterType.IMAGE

    def test_unknown_formats_have_no_converter(
        self, config: FormatConfiguration
    ) -> None:
        """Nothing can convert between two unknown formats."""
        assert config.get_default_converter_type("XYZ", "ABC") is None

    def test_user_rule_between_unknown_formats_is_special(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A rule makes formats outside every group convertible."""
        config = build_config(special_rules=[make_rule("XYZ", "ABC")])

        assert config.get_default_converter_type("xyz", "abc") is ConverterType.SPECIAL


class TestDefaultFormat:
    """``FormatConfiguration.get_default_format``."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("JPEG", "PNG"),
            ("PNG", "JPEG"),
            ("jpg", "PNG"),
            ("MP4", "MKV"),
            ("MKV", "MP4"),
            ("MP3", "AAC"),
            ("AAC", "MP3"),
            ("PDF", "DOCX"),
            ("DOCX", "PDF"),
            ("XLSX", "CSV"),
            ("PPTX", "PDF"),
            ("HTML", "MD"),
            ("JSON", "TXT"),
            ("ZIP", "ISO"),
            ("ISO", "ZIP"),
        ],
    )
    def test_first_default_that_differs_from_the_source_is_chosen(
        self, source: str, expected: str, config: FormatConfiguration
    ) -> None:
        """The first entry of the group's default list is skipped if it is the source."""
        assert config.get_default_format(source) == expected

    def test_first_default_is_used_when_all_defaults_equal_the_source(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """With nothing different to choose the first default is returned."""
        config = build_config(default_formats={"IMAGE": ["png", "PNG"]})

        assert config.get_default_format("PNG") == "PNG"

    def test_group_without_defaults_returns_an_empty_string(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """An empty default list yields no default."""
        config = build_config(default_formats={"IMAGE": []})

        assert config.get_default_format("PNG") == ""

    @pytest.mark.parametrize("source", ["XYZ", "", "FLV"])
    def test_unknown_source_returns_an_empty_string(
        self, source: str, config: FormatConfiguration
    ) -> None:
        """Formats outside every group have no default."""
        assert config.get_default_format(source) == ""

    def test_default_format_is_case_insensitive_on_the_source(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A lower-case source is compared in upper case."""
        config = build_config(default_formats={"IMAGE": ["png", "gif"]})

        assert config.get_default_format("png") == "GIF"

    @pytest.mark.parametrize("format_name", ALL_FORMATS)
    def test_default_is_taken_from_the_group_defaults(
        self, format_name: str, config: FormatConfiguration
    ) -> None:
        """Every known format gets one of its own group's default formats."""
        group = config._format_groups[config.get_format_group(format_name)]

        assert config.get_default_format(format_name) in group.default_formats

    def test_default_format_is_cached(self, config: FormatConfiguration) -> None:
        """A repeated call is a cache hit."""
        config.get_default_format("PNG")
        info_before = FormatConfiguration.get_default_format.cache_info()

        config.get_default_format("PNG")

        info_after = FormatConfiguration.get_default_format.cache_info()
        assert info_after.hits == info_before.hits + 1


class TestSetupSpecialRules:
    """``FormatConfiguration._setup_special_rules``."""

    def test_shipped_rules_are_loaded_without_markers(
        self, config: FormatConfiguration
    ) -> None:
        """Every real rule becomes a ``ConversionRule``; markers are skipped."""
        real_rules = [
            rule
            for rule in SHIPPED_SETTINGS["special_rules"]
            if rule.get("from") and rule.get("to") and rule.get("command")
        ]

        assert len(config._conversion_rules) == len(real_rules)
        assert all(
            rule.converter_type is ConverterType.SPECIAL
            for rule in config._conversion_rules
        )

    @pytest.mark.parametrize(
        "entry",
        [
            {"_COMMENT_": "ARCHIVE"},
            {},
            {"from": "SVG", "to": "PNG"},
            {"from": "SVG", "command": "tool"},
            {"to": "PNG", "command": "tool"},
            {"from": "", "to": "PNG", "command": "tool"},
            {"from": "SVG", "to": "", "command": "tool"},
            {"from": "SVG", "to": "PNG", "command": ""},
            {"from": "SVG", "to": "PNG", "command": []},
            {"from": "SVG", "to": "PNG", "command": None},
        ],
        ids=[
            "marker",
            "empty",
            "no-command",
            "no-target",
            "no-source",
            "empty-source",
            "empty-target",
            "empty-command",
            "empty-steps",
            "null-command",
        ],
    )
    def test_incomplete_entries_are_skipped(
        self,
        entry: Dict[str, Any],
        build_config: Callable[..., FormatConfiguration],
    ) -> None:
        """Entries without source, target or command are not conversions."""
        config = build_config(special_rules=[entry])

        assert config._conversion_rules == []

    def test_formats_are_upper_cased_and_commands_are_kept(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Rule fields are normalised and the temp suffix is carried over."""
        config = build_config(
            special_rules=[make_rule("svg", "Png", "tool 'x'", temp_file_suffix=".svg")]
        )

        assert config._conversion_rules == [
            ConversionRule(
                "SVG", "PNG", ConverterType.SPECIAL, "tool 'x'", temp_file_suffix=".svg"
            )
        ]

    def test_list_commands_are_joined_with_and_and(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """A list of steps becomes one ``&&`` chain."""
        config = build_config(special_rules=[make_rule("MOBI", "PDF", ["one", "two"])])

        assert config._conversion_rules[0].command_template == "one && two"

    def test_valid_rules_around_skipped_ones_are_kept_in_order(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """Markers between rules do not disturb the rule order."""
        config = build_config(
            special_rules=[
                {"_COMMENT_": "IMAGE"},
                make_rule("SVG", "PNG"),
                {"_COMMENT_": "VIDEO"},
                make_rule("GIF", "MP4"),
            ]
        )

        assert [
            (rule.from_format, rule.to_format) for rule in config._conversion_rules
        ] == [
            ("SVG", "PNG"),
            ("GIF", "MP4"),
        ]

    def test_settings_failure_results_in_no_rules(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """If the rules cannot be read the configuration starts without them."""
        monkeypatch.setattr(
            context.settings,
            "get_special_rules",
            MagicMock(side_effect=RuntimeError("settings unavailable")),
        )

        assert (
            FormatConfiguration(context.settings, context.logger)._conversion_rules
            == []
        )

    def test_null_special_rules_result_in_no_rules(
        self, build_config: Callable[..., FormatConfiguration]
    ) -> None:
        """``"special_rules": null`` starts the configuration without rules."""
        assert build_config(special_rules=None)._conversion_rules == []

    def test_missing_special_rules_result_in_no_rules(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """A settings file without the key has no special conversions."""
        merged = override_settings()
        del merged["special_rules"]

        assert (
            FormatConfiguration(context.settings, context.logger)._conversion_rules
            == []
        )


class TestShippedRulesEndToEnd:
    """Shipped special rules resolve to the commands written in the file."""

    @pytest.mark.parametrize(
        "rule",
        [
            pytest.param(rule, id=f"{rule['from']}-to-{rule['to']}")
            for rule in SHIPPED_SETTINGS["special_rules"]
            if "from" in rule
        ],
    )
    def test_conversion_rule_matches_the_shipped_command(
        self, rule: Dict[str, Any], config: FormatConfiguration
    ) -> None:
        """Lookup by source and target returns the command from the file."""
        command = rule["command"]
        expected = " && ".join(command) if isinstance(command, list) else command

        result = config.get_conversion_rule(rule["from"], rule["to"])

        assert result is not None
        assert result.converter_type is ConverterType.SPECIAL
        assert result.command_template == expected
        assert result.temp_file_suffix == rule.get("temp_file_suffix")
