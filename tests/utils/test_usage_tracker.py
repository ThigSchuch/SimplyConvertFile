"""Tests for the conversion usage tracker."""

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from simplyconvertfile.context import AppContext
from simplyconvertfile.utils.usage_tracker import UsageTracker

TrackerFactory = Callable[[], UsageTracker]


@pytest.fixture(autouse=True)
def _private_home(isolated_home: Path) -> None:
    """Give every test an empty home so no history leaks between tests.

    Args:
        isolated_home: Empty per-test home directory.
    """


@pytest.fixture
def usage_file(isolated_home: Path) -> Path:
    """Return where the tracker keeps its data inside the isolated home.

    Args:
        isolated_home: Empty per-test home directory.

    Returns:
        Path: Location of ``usage_stats.json``; neither file nor folder exist yet.
    """
    return isolated_home / ".config" / "simplyconvertfile" / "usage_stats.json"


@pytest.fixture
def write_usage(usage_file: Path) -> Callable[[Any], Path]:
    """Return a function that writes a usage file with the given content.

    Args:
        usage_file: Location of the usage file.

    Returns:
        Callable[[Any], Path]: Function taking a JSON-serialisable value, or raw
            bytes, and returning the file path.
    """

    def write(content: Any) -> Path:
        """Create the folder and write ``content`` as JSON or raw bytes."""
        usage_file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            usage_file.write_bytes(content)
        else:
            usage_file.write_text(json.dumps(content), encoding="utf-8")
        return usage_file

    return write


class TestInitialisation:
    """Loading the history when the tracker is created."""

    def test_missing_file_is_created_empty(
        self, usage_file: Path, context: AppContext
    ) -> None:
        """A first run leaves an empty history on disk."""
        tracker = UsageTracker(context.logger)

        assert json.loads(usage_file.read_text(encoding="utf-8")) == {}
        assert tracker.get_most_used_format("JPG") is None

    def test_existing_history_is_loaded(
        self, write_usage: Callable[[Any], Path], context: AppContext
    ) -> None:
        """Counts saved earlier are available at once."""
        write_usage({"JPG": {"PNG": 3, "WEBP": 1}})

        tracker = UsageTracker(context.logger)

        assert tracker.get_usage_count("JPG", "PNG") == 3
        assert tracker.get_most_used_format("JPG") == "PNG"

    @pytest.mark.parametrize(
        "content",
        [b"", b"{not json", b'{"JPG": {"PNG": 1}', b"\xff\xfe\x00 garbage"],
        ids=["empty", "syntax-error", "truncated", "invalid-utf8"],
    )
    def test_unreadable_history_starts_empty(
        self, write_usage: Callable[[Any], Path], content: bytes, context: AppContext
    ) -> None:
        """A damaged file must not stop the application from starting."""
        write_usage(content)

        tracker = UsageTracker(context.logger)

        assert tracker.get_most_used_format("JPG") is None

    @pytest.mark.parametrize(
        "content",
        [[], [1, 2], 5, "text", None, True],
        ids=["list", "list-of-numbers", "number", "string", "null", "boolean"],
    )
    def test_history_that_is_not_an_object_starts_empty(
        self, write_usage: Callable[[Any], Path], content: Any, context: AppContext
    ) -> None:
        """Valid JSON of the wrong type is as good as no history."""
        write_usage(content)

        tracker = UsageTracker(context.logger)

        assert tracker.get_most_used_format("JPG") is None
        assert tracker.get_usage_count("JPG", "PNG") == 0

    @pytest.mark.parametrize(
        "content",
        [
            {"JPG": 5},
            {"JPG": ["PNG"]},
            {"JPG": None},
            {"JPG": {"PNG": "many"}},
            {"JPG": {"PNG": None}},
        ],
        ids=["number", "list", "null", "text-count", "null-count"],
    )
    def test_wrongly_shaped_entries_do_not_break_the_tracker(
        self, write_usage: Callable[[Any], Path], content: Any, context: AppContext
    ) -> None:
        """Hand-edited data may be odd; queries and recording keep working."""
        write_usage(content)
        tracker = UsageTracker(context.logger)

        tracker.get_most_used_format("JPG")
        tracker.get_usage_count("JPG", "PNG")
        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("JPG", "PNG") >= 1

    def test_unreadable_file_starts_empty(
        self, write_usage: Callable[[Any], Path], context: AppContext
    ) -> None:
        """A file the user cannot read is treated as empty."""
        path = write_usage({"JPG": {"PNG": 1}})
        path.chmod(0o000)

        try:
            tracker = UsageTracker(context.logger)
        finally:
            path.chmod(0o600)

        assert tracker.get_most_used_format("JPG") is None

    def test_config_folder_that_is_a_file_does_not_raise(
        self, isolated_home: Path, context: AppContext
    ) -> None:
        """Nothing can be stored, but nothing crashes either."""
        (isolated_home / ".config").write_text("not a folder")

        tracker = UsageTracker(context.logger)

        assert tracker.get_most_used_format("JPG") is None


class TestRecordConversion:
    """Counting and saving conversions."""

    def test_first_conversion_is_counted_and_saved(
        self, usage_file: Path, context: AppContext
    ) -> None:
        """The count is kept in memory and written to disk."""
        tracker = UsageTracker(context.logger)

        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("JPG", "PNG") == 1
        assert json.loads(usage_file.read_text(encoding="utf-8")) == {"JPG": {"PNG": 1}}

    def test_repeated_conversions_accumulate(
        self, usage_file: Path, context: AppContext
    ) -> None:
        """Every call adds one."""
        tracker = UsageTracker(context.logger)

        for _ in range(3):
            tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("JPG", "PNG") == 3
        assert json.loads(usage_file.read_text(encoding="utf-8")) == {"JPG": {"PNG": 3}}

    def test_case_does_not_matter(self, context: AppContext) -> None:
        """``jpg``/``png`` and ``JPG``/``PNG`` are the same pair."""
        tracker = UsageTracker(context.logger)

        tracker.record_conversion("jpg", "png")
        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("Jpg", "pNg") == 2

    def test_pairs_are_counted_separately(
        self, usage_file: Path, context: AppContext
    ) -> None:
        """Different targets and sources do not share a counter."""
        tracker = UsageTracker(context.logger)

        tracker.record_conversion("JPG", "PNG")
        tracker.record_conversion("JPG", "WEBP")
        tracker.record_conversion("PNG", "JPG")

        assert json.loads(usage_file.read_text(encoding="utf-8")) == {
            "JPG": {"PNG": 1, "WEBP": 1},
            "PNG": {"JPG": 1},
        }

    def test_history_survives_a_restart(self, context: AppContext) -> None:
        """A new tracker reads what the previous one saved."""
        UsageTracker(context.logger).record_conversion("JPG", "PNG")

        assert UsageTracker(context.logger).get_usage_count("JPG", "PNG") == 1

    def test_unwritable_location_does_not_raise(
        self, isolated_home: Path, context: AppContext
    ) -> None:
        """The conversion that was just done must not fail because of statistics."""
        (isolated_home / ".config").write_text("not a folder")
        tracker = UsageTracker(context.logger)

        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("JPG", "PNG") == 1

    def test_recording_replaces_a_damaged_file(
        self, write_usage: Callable[[Any], Path], usage_file: Path, context: AppContext
    ) -> None:
        """The next conversion repairs the file."""
        write_usage(b"{broken")
        tracker = UsageTracker(context.logger)

        tracker.record_conversion("JPG", "PNG")

        assert json.loads(usage_file.read_text(encoding="utf-8")) == {"JPG": {"PNG": 1}}


class TestGetMostUsedFormat:
    """Choosing the preselected target."""

    def test_unknown_source_has_no_favourite(self, context: AppContext) -> None:
        """Nothing is suggested without history."""
        assert UsageTracker(context.logger).get_most_used_format("JPG") is None

    def test_source_without_targets_has_no_favourite(
        self, write_usage: Callable[[Any], Path], context: AppContext
    ) -> None:
        """An empty entry counts as no history."""
        write_usage({"JPG": {}})

        assert UsageTracker(context.logger).get_most_used_format("JPG") is None

    def test_highest_count_wins(self, context: AppContext) -> None:
        """The most frequent target is suggested."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")
        tracker.record_conversion("JPG", "WEBP")
        tracker.record_conversion("JPG", "WEBP")

        assert tracker.get_most_used_format("JPG") == "WEBP"

    def test_favourite_changes_when_habits_change(self, context: AppContext) -> None:
        """A target that overtakes the old favourite replaces it."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")
        assert tracker.get_most_used_format("JPG") == "PNG"

        tracker.record_conversion("JPG", "WEBP")
        tracker.record_conversion("JPG", "WEBP")

        assert tracker.get_most_used_format("JPG") == "WEBP"

    def test_lookup_ignores_case(self, context: AppContext) -> None:
        """Lower case source formats find the history."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_most_used_format("jpg") == "PNG"

    def test_tie_returns_one_of_the_tied_formats(self, context: AppContext) -> None:
        """Equal counts still give an answer."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")
        tracker.record_conversion("JPG", "WEBP")

        assert tracker.get_most_used_format("JPG") in {"PNG", "WEBP"}

    def test_other_sources_are_not_mixed_in(self, context: AppContext) -> None:
        """A busy source does not affect another one."""
        tracker = UsageTracker(context.logger)
        for _ in range(5):
            tracker.record_conversion("PNG", "JPG")

        assert tracker.get_most_used_format("JPG") is None


class TestGetUsageCount:
    """Reading counters."""

    def test_unknown_pair_is_zero(self, context: AppContext) -> None:
        """Never used means zero."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("JPG", "WEBP") == 0
        assert tracker.get_usage_count("GIF", "PNG") == 0

    def test_lookup_ignores_case(self, context: AppContext) -> None:
        """Counts are found whatever the case of the query."""
        tracker = UsageTracker(context.logger)
        tracker.record_conversion("JPG", "PNG")

        assert tracker.get_usage_count("jpg", "png") == 1
