"""Tests for the format compatibility checks of batch conversions."""

from pathlib import Path
from typing import Any, Callable, Dict, List, Set, Tuple
from unittest.mock import MagicMock

import pytest
from testsupport.services import shared_context

from simplyconvertfile.actions.batch_helpers import FormatValidator
from simplyconvertfile.context import AppContext
from simplyconvertfile.utils.validation import FileValidator

VIDEO_TARGETS = {
    "AAC",
    "AVI",
    "GIF",
    "MKV",
    "MOV",
    "MP3",
    "MP4",
    "MPEG",
    "MTS",
    "TS",
    "WEBM",
    "WMV",
}


class TestValidateBatchFiles:
    """``validate_batch_files`` hands the files to the shared validator."""

    def test_returns_exactly_what_the_file_validator_returns(
        self, monkeypatch: pytest.MonkeyPatch, context: AppContext
    ) -> None:
        """The result of ``FileValidator.validate_file_list`` is passed through."""
        outcome = ([Path("a.jpg")], {"IMAGE"}, ["an error"])
        validator = MagicMock(return_value=outcome)
        monkeypatch.setattr(FileValidator, "validate_file_list", validator)
        files = [Path("a.jpg"), Path("b.jpg")]

        assert FormatValidator(context).validate_batch_files(files) is outcome

        validator.assert_called_once_with(files)

    def test_empty_list_has_nothing_valid_and_no_errors(
        self, context: AppContext
    ) -> None:
        """An empty selection validates to empty results."""
        assert FormatValidator(context).validate_batch_files([]) == ([], set(), [])

    def test_real_files_are_split_into_valid_files_groups_and_errors(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """Supported files are kept; every problem yields a message."""
        first_image, second_image, unsupported, extensionless = make_files(
            tmp_path, "a.jpg", "b.png", "data.xyz", "README"
        )
        missing = tmp_path / "missing.jpg"

        valid_files, groups, errors = FormatValidator(context).validate_batch_files(
            [first_image, missing, second_image, unsupported, extensionless]
        )

        assert valid_files == [first_image, second_image]
        assert groups == {"IMAGE"}
        assert errors == [
            context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(path=missing),
            context.text.Validation.UNSUPPORTED_FORMAT_ERROR_MESSAGE.format(
                extension="XYZ"
            ),
            context.text.Validation.MISSING_EXTENSION_MESSAGE.format(
                path=extensionless
            ),
        ]

    def test_files_of_different_kinds_report_every_group(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """Mixed selections are not rejected here; groups just add up."""
        image, video, audio = make_files(tmp_path, "a.jpg", "b.mp4", "c.mp3")

        valid_files, groups, errors = FormatValidator(context).validate_batch_files(
            [image, video, audio]
        )

        assert valid_files == [image, video, audio]
        assert groups == {"IMAGE", "VIDEO", "AUDIO"}
        assert errors == []


class TestGetCommonFormats:
    """``get_common_formats`` finds targets every source format can produce."""

    def test_no_source_formats_gives_an_empty_tuple(self, context: AppContext) -> None:
        """Nothing is common to an empty batch."""
        assert FormatValidator(context).get_common_formats([]) == ()

    def test_single_format_returns_its_sorted_targets(
        self, context: AppContext
    ) -> None:
        """One source format needs no intersection and gets no extras."""
        result = FormatValidator(context).get_common_formats(["MP4"])

        assert result == tuple(sorted(context.formats.get_available_formats("MP4")))
        assert "MP4" not in result
        assert "MP3" in result

    def test_unknown_single_format_has_no_targets(self, context: AppContext) -> None:
        """A format nobody knows produces nothing."""
        assert FormatValidator(context).get_common_formats(["XYZ"]) == ()

    @pytest.mark.parametrize(
        ("source_formats", "expected"),
        [
            (["MP4", "AVI"], VIDEO_TARGETS),
            (["AVI", "MP4"], VIDEO_TARGETS),
            (["MP4", "AVI", "MKV"], VIDEO_TARGETS),
            (["MP4", "MP3"], {"AAC", "MP3"}),
            (
                ["JPG", "PNG"],
                {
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
                },
            ),
            (
                ["PNG", "PNG"],
                set(shared_context().formats.get_available_formats("PNG")),
            ),
            (["JPG", "MP4"], {"GIF"}),
            (["MP4", "PDF"], set()),
            (["MP3", "JPG"], set()),
            (["MP4", "XYZ"], set()),
        ],
        ids=[
            "two-videos",
            "two-videos-reversed",
            "three-videos",
            "video-and-audio",
            "two-images",
            "duplicated-format",
            "image-and-video-share-gif",
            "video-and-document",
            "audio-and-image",
            "video-and-unknown",
        ],
    )
    def test_several_formats_intersect_their_targets_and_add_cross_formats(
        self, source_formats: List[str], expected: Set[str], context: AppContext
    ) -> None:
        """The result is the intersection plus formats the others can produce."""
        result = FormatValidator(context).get_common_formats(source_formats)

        assert set(result) == expected

    def test_result_is_a_sorted_tuple_without_duplicates(
        self, context: AppContext
    ) -> None:
        """Targets come back as a sorted tuple, whatever the input order."""
        result = FormatValidator(context).get_common_formats(["WEBM", "MP4", "AVI"])

        assert isinstance(result, tuple)
        assert list(result) == sorted(set(result))

    def test_source_format_producible_by_another_source_is_offered(
        self, context: AppContext
    ) -> None:
        """MP3 is offered for MP4 + MP3 because MP4 can produce MP3."""
        assert "MP3" not in context.formats.get_available_formats("MP3")
        assert FormatValidator(context).get_common_formats(["MP4", "MP3"]) == (
            "AAC",
            "MP3",
        )

    def test_input_list_is_not_modified(self, context: AppContext) -> None:
        """The caller's list keeps its order and contents."""
        source_formats = ["MP4", "AVI"]

        FormatValidator(context).get_common_formats(source_formats)

        assert source_formats == ["MP4", "AVI"]

    def test_target_allowed_by_a_user_rule_needs_every_source_to_allow_it(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """A restricted output enabled for one format is not common to the batch."""
        raw_rule = {"from": "PNG", "to": "RAW", "command": "echo '{input}' '{output}'"}
        override_settings(special_rules=[raw_rule])

        assert "RAW" in FormatValidator(context).get_common_formats(["PNG"])
        assert "RAW" not in FormatValidator(context).get_common_formats(["PNG", "GIF"])

    def test_target_allowed_by_user_rules_for_all_sources_is_common(
        self, override_settings: Callable[..., Dict[str, Any]], context: AppContext
    ) -> None:
        """Once every source format may produce it, the target is offered."""
        override_settings(
            special_rules=[
                {"from": "PNG", "to": "RAW", "command": "echo '{input}' '{output}'"},
                {"from": "GIF", "to": "RAW", "command": "echo '{input}' '{output}'"},
            ]
        )

        assert "RAW" in FormatValidator(context).get_common_formats(["PNG", "GIF"])


class TestCrossFormatConversions:
    """``_get_cross_format_conversions`` finds sources reachable from others."""

    @pytest.mark.parametrize("source_formats", [[], ["MP4"]], ids=["empty", "single"])
    def test_fewer_than_two_formats_have_no_cross_conversions(
        self, source_formats: List[str], context: AppContext
    ) -> None:
        """A cross conversion needs at least two source formats."""
        assert (
            FormatValidator(context)._get_cross_format_conversions(source_formats)
            == set()
        )

    @pytest.mark.parametrize(
        ("source_formats", "expected"),
        [
            (["MP4", "AVI"], {"MP4", "AVI"}),
            (["MP4", "GIF"], {"MP4", "GIF"}),
            (["MP4", "MP3"], {"MP3"}),
            (["MP3", "MP4"], {"MP3"}),
            (["JPG", "PNG"], {"PNG"}),
            (["JPG", "MP4"], set()),
            (["PNG", "PNG"], set()),
        ],
        ids=[
            "videos-reach-each-other",
            "video-and-gif-reach-each-other",
            "audio-reachable-from-video",
            "audio-reachable-from-video-reversed",
            "png-reachable-from-jpg",
            "nothing-reachable",
            "duplicate",
        ],
    )
    def test_returns_the_sources_that_another_source_can_produce(
        self, source_formats: List[str], expected: Set[str], context: AppContext
    ) -> None:
        """Only source formats that some other source can output are returned."""
        result = FormatValidator(context)._get_cross_format_conversions(source_formats)

        assert isinstance(result, set)
        assert result == expected


class TestFormatGroupsCompatibility:
    """``check_format_groups_compatibility`` only needs one detected group."""

    @pytest.mark.parametrize(
        ("format_groups", "expected"),
        [
            (set(), False),
            ({"IMAGE"}, True),
            ({"IMAGE", "VIDEO"}, True),
            ({"IMAGE", "VIDEO", "AUDIO", "ARCHIVE"}, True),
            ({"SPECIAL"}, True),
        ],
        ids=["no-groups", "one-group", "two-groups", "many-groups", "special-group"],
    )
    def test_compatible_when_at_least_one_group_was_found(
        self, format_groups: Set[str], expected: bool, context: AppContext
    ) -> None:
        """Mixed groups are allowed; only an empty result is rejected."""
        result = FormatValidator(context).check_format_groups_compatibility(
            format_groups
        )

        assert result is expected

    def test_other_collections_are_judged_by_their_length(
        self, context: AppContext
    ) -> None:
        """Any sized collection works, not only sets."""
        compatibility = FormatValidator(context).check_format_groups_compatibility
        groups: Tuple[str, ...] = ("IMAGE",)

        assert compatibility(groups) is True  # type: ignore[arg-type]
        assert compatibility(()) is False  # type: ignore[arg-type]
