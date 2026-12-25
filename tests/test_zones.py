"""Tests for merging polled and pushed zone occupancy."""

from __future__ import annotations

import pytest

from custom_components.yunkan.zones import ZoneTracker

T0 = "2026-12-24T10:00:00"
T1 = "2026-12-24T10:05:00.250000"


def _row(occupied: bool | None, changed: str | None = T0, **extra) -> dict:
    return {
        "camera_id": "cam_1",
        "zone_id": 3,
        "zone_name": "Sofa",
        "occupied": occupied,
        "last_changed_at": changed,
        **extra,
    }


def _push(occupied: bool, changed: str = f"{T1}+08:00", zone_id: int = 3) -> dict:
    return {
        "camera_id": "cam_1",
        "zone_id": zone_id,
        "occupied": occupied,
        "changed_at": changed,
    }


@pytest.fixture
def tracker() -> ZoneTracker:
    """A tracker that has polled one empty zone."""
    tracker = ZoneTracker()
    tracker.apply_poll([_row(False)], started=100.0)
    return tracker


def test_poll_reports_three_states() -> None:
    """Occupied, clear and unknown all survive the trip."""
    for value in (True, False, None):
        tracker = ZoneTracker()
        tracker.apply_poll([_row(value)], started=1.0)
        assert tracker.zones[3].occupied is value


def test_malformed_rows_are_skipped() -> None:
    """One bad row must not lose the others."""
    tracker = ZoneTracker()
    tracker.apply_poll([None, {"zone_id": "x"}, {"zone_id": 9}, _row(True)], 1.0)
    assert list(tracker.zones) == [3]


def test_push_flips_the_state(tracker: ZoneTracker) -> None:
    """A push takes effect without waiting for a poll."""
    assert tracker.apply_push(_push(True), now=110.0) is True
    assert tracker.zones[3].occupied is True


def test_push_for_an_unknown_zone_is_reported(tracker: ZoneTracker) -> None:
    """The caller learns it has to fetch the list."""
    assert tracker.apply_push(_push(True, zone_id=99), now=110.0) is False


def test_poll_in_flight_during_a_push_does_not_undo_it(tracker: ZoneTracker) -> None:
    """The answer to a request sent before the push describes the past."""
    tracker.apply_push(_push(True), now=110.0)
    tracker.apply_poll([_row(False, T1)], started=109.5)
    assert tracker.zones[3].occupied is True


def test_server_that_never_records_the_flip_does_not_undo_it(
    tracker: ZoneTracker,
) -> None:
    """With the automation engine off the status endpoint stays at its old value."""
    tracker.apply_push(_push(True), now=110.0)
    tracker.apply_poll([_row(False, T0)], started=500.0)
    assert tracker.zones[3].occupied is True
    # Still true on the next poll, and with no recorded state at all.
    tracker.apply_poll([_row(None, None)], started=530.0)
    assert tracker.zones[3].occupied is True


def test_server_withdrawing_a_state_wins(tracker: ZoneTracker) -> None:
    """Detection stopped: same flip time, but the server now says unknown."""
    tracker.apply_push(_push(True), now=110.0)
    tracker.apply_poll([_row(None, T1)], started=500.0)
    assert tracker.zones[3].occupied is None


@pytest.mark.parametrize("recorded", ["2026-12-24T10:05:00", "2026-12-24T10:09:00"])
def test_poll_heals_a_missed_push(tracker: ZoneTracker, recorded: str) -> None:
    """A flip lost with the connection arrives with the next poll.

    The first case is a database that keeps whole seconds only.
    """
    tracker.apply_push(_push(True), now=110.0)
    tracker.apply_poll([_row(False, recorded)], started=500.0)
    assert tracker.zones[3].occupied is False


def test_poll_follows_renames_and_deletions(tracker: ZoneTracker) -> None:
    """The list is authoritative for which zones exist, even after a push."""
    tracker.apply_push(_push(True), now=110.0)
    tracker.apply_poll([_row(True, T1, zone_name="Couch")], started=111.0)
    assert tracker.zones[3].name == "Couch"
    tracker.apply_poll([], started=112.0)
    assert tracker.zones == {}


def test_a_hiccup_is_ridden_out_but_not_forever(tracker: ZoneTracker) -> None:
    """One failed poll keeps the state; a run of them makes it unknown."""
    tracker.poll_failed()
    tracker.poll_failed()
    assert tracker.zones[3].occupied is False
    tracker.poll_failed()
    assert tracker.zones[3].occupied is None
    assert list(tracker.zones) == [3]


def test_refusal_forgets_states_and_ignores_pushes(tracker: ZoneTracker) -> None:
    """After losing access nothing may flip the sensor back and forth."""
    tracker.poll_refused()
    assert tracker.zones[3].occupied is None
    tracker.apply_push(_push(True), now=110.0)
    assert tracker.zones[3].occupied is None


def test_nothing_is_known_before_the_first_successful_poll() -> None:
    """A refused or failed first poll is not an empty zone list."""
    tracker = ZoneTracker()
    tracker.poll_refused()
    tracker.poll_failed()
    assert tracker.known is False
