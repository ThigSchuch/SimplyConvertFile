"""Tests for the cancellation tracking helper."""

from unittest.mock import MagicMock

from simplyconvertfile.converters.helpers.progress_tracker import ProgressTracker


def test_new_tracker_is_not_cancelled() -> None:
    """Without any cancel request the check reports False."""
    tracker = ProgressTracker()

    assert tracker.create_cancel_check()() is False


def test_cancel_marks_the_tracker_as_cancelled() -> None:
    """``cancel`` flips the internal flag seen by the check."""
    tracker = ProgressTracker()

    tracker.cancel()

    assert tracker.create_cancel_check()() is True


def test_reset_clears_a_previous_cancel() -> None:
    """``reset`` lets the next operation start clean."""
    tracker = ProgressTracker()
    tracker.cancel()

    tracker.reset()

    assert tracker.create_cancel_check()() is False


def test_reset_on_a_fresh_tracker_is_harmless() -> None:
    """Resetting without a prior cancel keeps the tracker usable."""
    tracker = ProgressTracker()

    tracker.reset()

    assert tracker.create_cancel_check()() is False


def test_cancelling_twice_stays_cancelled() -> None:
    """The flag is idempotent."""
    tracker = ProgressTracker()

    tracker.cancel()
    tracker.cancel()

    assert tracker.create_cancel_check()() is True


def test_external_check_returning_true_cancels() -> None:
    """The external callback alone can cancel the operation."""
    tracker = ProgressTracker(lambda: True)

    assert tracker.create_cancel_check()() is True


def test_external_check_returning_false_does_not_cancel() -> None:
    """A quiet external callback leaves the operation running."""
    tracker = ProgressTracker(lambda: False)

    assert tracker.create_cancel_check()() is False


def test_external_check_is_consulted_on_every_call() -> None:
    """The check re-reads external state each time instead of caching it."""
    external_check = MagicMock(side_effect=[False, False, True])
    cancel_check = ProgressTracker(external_check).create_cancel_check()

    results = [cancel_check(), cancel_check(), cancel_check()]

    assert results == [False, False, True]
    assert external_check.call_count == 3


def test_internal_cancel_skips_the_external_check() -> None:
    """The external callback is not needed once the flag is set."""
    external_check = MagicMock(return_value=False)
    tracker = ProgressTracker(external_check)
    tracker.cancel()

    assert tracker.create_cancel_check()() is True
    external_check.assert_not_called()


def test_internal_flag_and_external_check_combine_with_or() -> None:
    """Either source of cancellation is enough."""
    external_flag = {"cancelled": False}
    tracker = ProgressTracker(lambda: external_flag["cancelled"])
    cancel_check = tracker.create_cancel_check()

    assert cancel_check() is False
    external_flag["cancelled"] = True
    assert cancel_check() is True
    external_flag["cancelled"] = False
    tracker.cancel()
    assert cancel_check() is True


def test_cancel_check_reflects_state_changed_after_creation() -> None:
    """A check created early still sees later cancels and resets."""
    tracker = ProgressTracker()
    cancel_check = tracker.create_cancel_check()

    tracker.cancel()
    assert cancel_check() is True
    tracker.reset()
    assert cancel_check() is False


def test_cancel_callback_cancels_the_tracker() -> None:
    """The callback is a drop-in for a UI button handler."""
    tracker = ProgressTracker()
    cancel_callback = tracker.create_cancel_callback()

    assert cancel_callback() is None

    assert tracker.create_cancel_check()() is True


def test_cancel_callback_is_visible_to_checks_created_earlier() -> None:
    """Callbacks and checks share one cancellation state."""
    tracker = ProgressTracker()
    cancel_check = tracker.create_cancel_check()
    cancel_callback = tracker.create_cancel_callback()

    cancel_callback()

    assert cancel_check() is True


def test_trackers_do_not_share_state() -> None:
    """Cancelling one tracker leaves another untouched."""
    first_tracker = ProgressTracker()
    second_tracker = ProgressTracker()

    first_tracker.cancel()

    assert second_tracker.create_cancel_check()() is False


def test_reset_does_not_touch_the_external_check() -> None:
    """Only the internal flag is cleared by ``reset``."""
    tracker = ProgressTracker(lambda: True)
    tracker.cancel()

    tracker.reset()

    assert tracker.create_cancel_check()() is True


def test_external_check_returning_truthy_value_cancels() -> None:
    """Truthy but non-bool results from the callback still cancel."""
    tracker = ProgressTracker(lambda: "yes")

    assert tracker.create_cancel_check()() is True
