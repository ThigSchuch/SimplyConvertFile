"""Tests for the file validator: format detection, naming and validation."""

from pathlib import Path
from typing import Any, Callable, Dict, List

import pytest

from simplyconvertfile.context import AppContext

AWKWARD_NAMES = [
    "my file",
    "it's mine",
    "report (final)",
    "R&D plan",
    "a;b",
    "one | two",
    "100% done",
    "cost $5",
    "résumé 日本語",
    "[draft] v2",
    'say "hi"',
    "Tom && Jerry",
]

SpecialRules = Callable[..., Dict[str, Any]]


@pytest.fixture
def special_only_rule(
    override_settings: SpecialRules,
    monkeypatch: pytest.MonkeyPatch,
    context: AppContext,
) -> None:
    """Add a conversion rule for a format that belongs to no format group.

    The rule objects are rebuilt, as they would be at startup with such a rule
    in the user settings.

    Args:
        override_settings: Fixture that swaps top-level settings keys.
        monkeypatch: Pytest fixture used to replace the built rules.
    """
    override_settings(
        special_rules=[
            {"from": "FOO", "to": "PNG", "command": "foo2png '{input}' '{output}'"}
        ]
    )
    monkeypatch.setattr(
        context.formats, "_conversion_rules", context.formats._setup_special_rules()
    )


class TestGetFileFormat:
    """Detection of the format from the file name."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("photo.jpg", "JPG"),
            ("PHOTO.JPG", "JPG"),
            ("Photo.JpG", "JPG"),
            ("song.mp3", "MP3"),
            ("my.holiday.photo.jpg", "JPG"),
            ("photo.jpg.txt", "TXT"),
        ],
    )
    def test_simple_extension_is_uppercased(
        self, name: str, expected: str, context: AppContext
    ) -> None:
        """Only the last extension counts and the result is upper case."""
        assert context.validator.get_file_format(Path(name)) == expected

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("archive.tar.bz2", "TAR.BZ2"),
            ("ARCHIVE.TAR.GZ", "TAR.GZ"),
            ("backup.tar.xz", "TAR.XZ"),
            ("v1.2.3.tar.gz", "TAR.GZ"),
        ],
    )
    def test_compound_extension_wins_over_its_last_part(
        self, name: str, expected: str, context: AppContext
    ) -> None:
        """``.tar.bz2`` is one format, not ``BZ2``."""
        assert context.validator.get_file_format(Path(name)) == expected

    def test_unknown_extension_falls_back_to_the_suffix(
        self, context: AppContext
    ) -> None:
        """Formats the configuration does not know are still reported."""
        assert context.validator.get_file_format(Path("data.weird")) == "WEIRD"

    @pytest.mark.parametrize("name", ["noext", ".bashrc", "folder.d/noext"])
    def test_name_without_an_extension_has_no_format(
        self, name: str, context: AppContext
    ) -> None:
        """Hidden files and bare names have an empty format."""
        assert context.validator.get_file_format(Path(name)) == ""

    def test_known_format_name_must_follow_a_dot(self, context: AppContext) -> None:
        """``photo.xjpg`` is not a JPG."""
        assert context.validator.get_file_format(Path("photo.xjpg")) == "XJPG"

    def test_only_the_file_name_is_inspected(self, context: AppContext) -> None:
        """Dots in folder names do not matter."""
        path = Path("/data/my.tar.gz/photo.jpg")

        assert context.validator.get_file_format(path) == "JPG"

    @pytest.mark.parametrize("stem", AWKWARD_NAMES)
    def test_awkward_names_keep_their_format(
        self, stem: str, context: AppContext
    ) -> None:
        """Special characters in the name do not disturb the detection."""
        assert context.validator.get_file_format(Path(f"{stem}.jpg")) == "JPG"

    def test_alias_formats_keep_their_own_name(self, context: AppContext) -> None:
        """``jpeg`` is reported as written, not folded into ``JPG``."""
        assert context.validator.get_file_format(Path("photo.jpeg")) == "JPEG"


class TestGetBaseNameAndExtension:
    """Splitting a name into base name and extension."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("photo.jpg", ("photo", ".jpg")),
            ("PHOTO.JPG", ("PHOTO", ".jpg")),
            ("my.holiday.photo.jpg", ("my.holiday.photo", ".jpg")),
            ("archive.tar.bz2", ("archive", ".tar.bz2")),
            ("My.Archive.TAR.GZ", ("My.Archive", ".tar.gz")),
            ("data.weird", ("data", ".weird")),
            ("noext", ("noext", "")),
            (".bashrc", (".bashrc", "")),
            ("photo.jpg.txt", ("photo.jpg", ".txt")),
        ],
    )
    def test_split(self, name: str, expected: tuple, context: AppContext) -> None:
        """Compound extensions leave the base name intact."""
        assert context.validator.get_base_name_and_extension(Path(name)) == expected

    @pytest.mark.parametrize("stem", AWKWARD_NAMES)
    def test_awkward_base_names_are_preserved(
        self, stem: str, context: AppContext
    ) -> None:
        """The base name is returned character for character."""
        base_name, extension = context.validator.get_base_name_and_extension(
            Path(f"{stem}.tar.bz2")
        )

        assert (base_name, extension) == (stem, ".tar.bz2")

    def test_base_name_and_extension_rebuild_the_name(
        self, context: AppContext
    ) -> None:
        """Nothing is lost by the split, apart from the extension's case."""
        path = Path("Some Report.v2.TAR.XZ")

        base_name, extension = context.validator.get_base_name_and_extension(path)

        assert (base_name + extension).lower() == path.name.lower()


class TestValidateSingleFile:
    """Checks on one file path."""

    def test_existing_supported_file_is_valid(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """A normal file passes."""
        photo = make_files(tmp_path, "photo.jpg")[0]

        assert context.validator.validate_single_file(photo) == (True, None)

    @pytest.mark.parametrize("stem", AWKWARD_NAMES)
    def test_awkward_names_are_valid(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        stem: str,
        context: AppContext,
    ) -> None:
        """Special characters in the name are no reason to reject a file."""
        photo = make_files(tmp_path, f"{stem}.jpg")[0]

        assert context.validator.validate_single_file(photo) == (True, None)

    def test_compound_extension_is_valid(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """``.tar.bz2`` archives are recognised."""
        archive = make_files(tmp_path, "backup.tar.bz2")[0]

        assert context.validator.validate_single_file(archive) == (True, None)

    def test_uppercase_extension_is_valid(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """Extensions are matched without regard to case."""
        photo = make_files(tmp_path, "PHOTO.JPG")[0]

        assert context.validator.validate_single_file(photo) == (True, None)

    def test_symlink_to_a_file_is_valid(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """A link is followed like the file it points to."""
        photo = make_files(tmp_path, "photo.jpg")[0]
        link = tmp_path / "link.jpg"
        link.symlink_to(photo)

        assert context.validator.validate_single_file(link) == (True, None)

    def test_missing_file_is_reported(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """The message names the path."""
        missing = tmp_path / "missing.jpg"

        assert context.validator.validate_single_file(missing) == (
            False,
            context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(path=missing),
        )

    def test_broken_symlink_is_reported_as_missing(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """A link to nothing is not a file."""
        link = tmp_path / "link.jpg"
        link.symlink_to(tmp_path / "gone.jpg")

        is_valid, message = context.validator.validate_single_file(link)

        assert is_valid is False
        assert message == context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(
            path=link
        )

    def test_directory_is_not_a_file(self, tmp_path: Path, context: AppContext) -> None:
        """A folder named like a picture is rejected."""
        folder = tmp_path / "folder.jpg"
        folder.mkdir()

        assert context.validator.validate_single_file(folder) == (
            False,
            context.text.Validation.INVALID_FILE_MESSAGE.format(path=folder),
        )

    @pytest.mark.parametrize("name", ["noext", ".bashrc"])
    def test_file_without_an_extension_is_rejected(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        name: str,
        context: AppContext,
    ) -> None:
        """The format cannot be guessed without an extension."""
        file_path = make_files(tmp_path, name)[0]

        assert context.validator.validate_single_file(file_path) == (
            False,
            context.text.Validation.MISSING_EXTENSION_MESSAGE.format(path=file_path),
        )

    def test_unsupported_extension_is_rejected(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """The message names the unsupported format."""
        file_path = make_files(tmp_path, "data.xyz")[0]

        assert context.validator.validate_single_file(file_path) == (
            False,
            context.text.Validation.UNSUPPORTED_FORMAT_ERROR_MESSAGE.format(
                extension="XYZ"
            ),
        )

    def test_name_ending_with_a_dot_is_rejected(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """``photo.`` has no usable extension."""
        file_path = make_files(tmp_path, "photo.")[0]

        is_valid, message = context.validator.validate_single_file(file_path)

        assert is_valid is False
        assert message

    def test_format_known_only_through_special_rules_is_valid(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        special_only_rule: None,
        context: AppContext,
    ) -> None:
        """A rule for the pair is enough, even without a format group."""
        file_path = make_files(tmp_path, "thing.foo")[0]

        assert context.validator.validate_single_file(file_path) == (True, None)

    def test_format_without_group_or_rule_is_rejected(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        special_only_rule: None,
        context: AppContext,
    ) -> None:
        """Another unknown format is still refused when a rule exists elsewhere."""
        file_path = make_files(tmp_path, "thing.bar")[0]

        is_valid, _ = context.validator.validate_single_file(file_path)

        assert is_valid is False

    def test_empty_file_is_valid(self, tmp_path: Path, context: AppContext) -> None:
        """Content is not inspected, so a zero-byte file passes."""
        photo = tmp_path / "empty.jpg"
        photo.touch()

        assert context.validator.validate_single_file(photo) == (True, None)


class TestValidateFileList:
    """Validation of a selection of files."""

    def test_empty_selection_gives_empty_results(self, context: AppContext) -> None:
        """Nothing in, nothing out."""
        assert context.validator.validate_file_list([]) == ([], set(), [])

    def test_valid_files_are_returned_in_order_with_their_group(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """The order of the selection is kept."""
        photos = make_files(tmp_path, "b.jpg", "a.png", "c.jpg")

        valid, groups, errors = context.validator.validate_file_list(photos)

        assert valid == photos
        assert groups == {context.formats.get_format_group("JPG")}
        assert errors == []

    def test_mixed_selection_reports_every_group(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """One entry per format group present."""
        files = make_files(tmp_path, "a.jpg", "b.mp3", "c.mp4")

        valid, groups, errors = context.validator.validate_file_list(files)

        assert valid == files
        assert groups == {
            context.formats.get_format_group(name) for name in ("JPG", "MP3", "MP4")
        }
        assert len(groups) == 3

    def test_invalid_files_are_dropped_with_one_message_each(
        self, make_files: Callable[..., List[Path]], tmp_path: Path, context: AppContext
    ) -> None:
        """Valid files survive; the rest are explained."""
        good = make_files(tmp_path, "good.jpg")[0]
        missing = tmp_path / "missing.jpg"
        unsupported = make_files(tmp_path, "data.xyz")[0]

        valid, groups, errors = context.validator.validate_file_list(
            [missing, good, unsupported]
        )

        assert valid == [good]
        assert groups == {context.formats.get_format_group("JPG")}
        assert errors == [
            context.text.Validation.FILE_NOT_FOUND_MESSAGE.format(path=missing),
            context.text.Validation.UNSUPPORTED_FORMAT_ERROR_MESSAGE.format(
                extension="XYZ"
            ),
        ]

    def test_only_invalid_files_leave_no_group(
        self, tmp_path: Path, context: AppContext
    ) -> None:
        """Without a valid file no group is reported."""
        valid, groups, errors = context.validator.validate_file_list(
            [tmp_path / "a.jpg", tmp_path / "b.jpg"]
        )

        assert (valid, groups) == ([], set())
        assert len(errors) == 2

    def test_format_known_only_through_special_rules_gets_the_special_group(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        special_only_rule: None,
        context: AppContext,
    ) -> None:
        """Such files are kept and marked as ``SPECIAL``."""
        files = make_files(tmp_path, "thing.foo")

        valid, groups, errors = context.validator.validate_file_list(files)

        assert valid == files
        assert groups == {"SPECIAL"}
        assert errors == []

    def test_special_files_mix_with_regular_ones(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        special_only_rule: None,
        context: AppContext,
    ) -> None:
        """Both kinds are accepted in one selection."""
        files = make_files(tmp_path, "thing.foo", "photo.jpg")

        valid, groups, _ = context.validator.validate_file_list(files)

        assert valid == files
        assert groups == {"SPECIAL", context.formats.get_format_group("JPG")}

    @pytest.mark.parametrize("stem", AWKWARD_NAMES)
    def test_awkward_names_are_accepted(
        self,
        make_files: Callable[..., List[Path]],
        tmp_path: Path,
        stem: str,
        context: AppContext,
    ) -> None:
        """Special characters never cause a rejection."""
        files = make_files(tmp_path, f"{stem}.png")

        valid, _, errors = context.validator.validate_file_list(files)

        assert (valid, errors) == (files, [])


class TestFormatLookups:
    """Pass-through helpers for the format configuration."""

    def test_available_formats_match_the_configuration(
        self, context: AppContext
    ) -> None:
        """The validator offers what the configuration allows."""
        formats = context.validator.get_available_formats("JPG")

        assert formats == context.formats.get_available_formats("JPG")
        assert "PNG" in formats
        assert "JPG" not in formats

    def test_available_formats_ignore_case(self, context: AppContext) -> None:
        """Lower case source formats give the same answer."""
        assert context.validator.get_available_formats(
            "jpg"
        ) == context.validator.get_available_formats("JPG")

    @pytest.mark.parametrize("source_format", ["", "XYZ"])
    def test_unknown_source_has_no_targets(
        self, source_format: str, context: AppContext
    ) -> None:
        """Nothing is offered for an empty or unknown format."""
        assert context.validator.get_available_formats(source_format) == ()

    def test_default_format_is_one_of_the_available_targets(
        self, context: AppContext
    ) -> None:
        """The preselected target can actually be chosen."""
        default_format = context.validator.get_default_format("JPG")

        assert default_format in context.validator.get_available_formats("JPG")

    def test_unknown_source_has_no_default_format(self, context: AppContext) -> None:
        """No default without a known source."""
        assert not context.validator.get_default_format("XYZ")
