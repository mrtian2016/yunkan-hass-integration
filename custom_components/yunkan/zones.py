"""Occupancy of the alert zones drawn on a camera.

Two sources describe the same thing and neither is enough alone:

* the event stream pushes a ``zone_state_change`` frame the moment a zone fills
  or empties, but says nothing about zones that were added, renamed or deleted,
  nor about a state that went stale because detection stopped;
* ``GET /api/automations/zones/status`` lists every alert zone with its last
  known state, but is only polled, and its state can lag the push (the server
  records it a moment later, and not at all while its automation engine is off).

:class:`ZoneTracker` merges the two. It holds no Home Assistant objects, so the
merge rules can be tested directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Event type of an occupancy flip on the general event stream. It is a state
# notification rather than a detection: it has no event id and no snapshot.
ZONE_STATE_EVENT = "zone_state_change"

# A push this recent beats a poll outright: the server writes the state behind
# the status endpoint slightly after it has pushed the flip.
_PUSH_GRACE = 5.0
# Older MySQL columns drop fractional seconds, so equal times may differ by 1 s.
_CLOCK_SLACK = timedelta(seconds=1)
# Consecutive failed polls after which a remembered state is no longer trusted.
_MAX_POLL_FAILURES = 3


@dataclass
class ZoneState:
    """One alert zone and whether something is in it (``None`` = unknown)."""

    zone_id: int
    camera_id: str
    name: str
    occupied: bool | None = None
    # Server wall-clock time of the last flip, without a timezone.
    changed_at: datetime | None = None
    # Monotonic time of the last push applied, 0 when only ever polled.
    pushed_at: float = 0.0


def _wall_time(value: Any) -> datetime | None:
    """Parse a server timestamp to naive server wall-clock time.

    The status endpoint sends naive local times and the stream sends the same
    clock with an offset attached; dropping the offset makes them comparable
    without knowing the server's timezone.
    """
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def _parse_row(row: Any) -> ZoneState | None:
    """Build a zone from a status row, or ``None`` when it is malformed."""
    if not isinstance(row, dict):
        return None
    zone_id = row.get("zone_id")
    camera_id = row.get("camera_id")
    if not isinstance(zone_id, int) or not camera_id:
        return None
    occupied = row.get("occupied")
    return ZoneState(
        zone_id=zone_id,
        camera_id=str(camera_id),
        name=str(row.get("zone_name") or f"#{zone_id}"),
        occupied=occupied if isinstance(occupied, bool) else None,
        changed_at=_wall_time(row.get("last_changed_at")),
    )


class ZoneTracker:
    """The known zones of a server and their current occupancy."""

    def __init__(self) -> None:
        """Start with no zones and no successful read."""
        self.zones: dict[int, ZoneState] = {}
        # True once the zone list was read. Until then "no zones" means "don't
        # know", and nothing may be removed on the strength of it.
        self.known = False
        # False while the server refuses the list (not an admin / not Pro).
        self.readable = True
        self._failures = 0

    def apply_poll(self, rows: list[Any], started: float) -> None:
        """Replace the zone list, keeping any state newer than the poll.

        ``started`` is the monotonic time at which the request was sent.
        """
        zones: dict[int, ZoneState] = {}
        for row in rows:
            zone = _parse_row(row)
            if zone is None:
                continue
            old = self.zones.get(zone.zone_id)
            if old is not None and self._push_is_newer(old, zone, started):
                zone.occupied = old.occupied
                zone.changed_at = old.changed_at
                zone.pushed_at = old.pushed_at
            zones[zone.zone_id] = zone
        self.zones = zones
        self.known = True
        self.readable = True
        self._failures = 0

    @staticmethod
    def _push_is_newer(old: ZoneState, polled: ZoneState, started: float) -> bool:
        """Return whether a pushed state outranks the one just polled."""
        if not old.pushed_at:
            return False
        if old.pushed_at > started - _PUSH_GRACE:
            return True
        # The server never recorded the flip we were told about, so its state
        # predates ours. When it did record it and still answers "unknown", it
        # has since withdrawn that state (detection stopped) and is right.
        if old.changed_at is None:
            return False
        return polled.changed_at is None or (
            polled.changed_at < old.changed_at - _CLOCK_SLACK
        )

    def poll_refused(self) -> None:
        """The server will not tell us: forget the states, keep the zones."""
        self.readable = False
        self._forget_states()

    def poll_failed(self) -> None:
        """Ride out a hiccup, but do not vouch for an old state forever."""
        self._failures += 1
        if self._failures >= _MAX_POLL_FAILURES:
            self._forget_states()

    def _forget_states(self) -> None:
        for zone in self.zones.values():
            zone.occupied = None

    def apply_push(self, event: dict[str, Any], now: float) -> bool:
        """Apply a pushed flip; return ``False`` if the zone is not known yet."""
        zone = self.zones.get(event.get("zone_id"))  # type: ignore[arg-type]
        if zone is None:
            return False
        if self.readable:
            occupied = event.get("occupied")
            zone.occupied = occupied if isinstance(occupied, bool) else None
            zone.changed_at = _wall_time(event.get("changed_at"))
            zone.pushed_at = now
        return True
