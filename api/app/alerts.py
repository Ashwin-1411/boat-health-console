"""Alert rules. Pure: no database, no clock calls. The time is passed in.

An alert is identified by a key: (kind, sensor). stale_burst belongs to
the whole boat, so its sensor is None.

  silent       opens while a sensor is SILENT
  frozen       opens while a sensor is FROZEN
  stale_burst  opens when 3 or more late readings arrive within 5 s

The database writes are done by monitor.py. This file only decides what
should open and what should resolve.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from . import health

Key = tuple  # (kind, sensor or None)

# A silent or frozen alert resolves only after its condition has been gone
# this long, so a sensor that flickers does not make alerts flap.
# stale_burst has its own 3 s quiet time inside BurstDetector.
CLEAR_AFTER_S = {"silent": 2.0, "frozen": 2.0, "stale_burst": 0.0}

LATE_S = 2.0           # a reading is "late" when received_at - recorded_at is over this
BURST_MIN_COUNT = 3    # this many late readings ...
BURST_WINDOW_S = 5.0   # ... within this many seconds open a stale_burst alert
BURST_QUIET_S = 3.0    # it resolves when no late reading has arrived for this long

STALE_BURST = ("stale_burst", None)


def conditions_from_states(states: dict) -> tuple[set, set]:
    """From {sensor: state} work out (active, hold).

    active: alert keys whose condition is true right now.
    hold:   alert keys whose condition is unknown (the sensor is still NO_DATA
            after a start). An open alert is neither resolved nor counted
            as gone while it is on hold.
    """
    active, hold = set(), set()
    for sensor, state in states.items():
        if state == health.SILENT:
            active.add(("silent", sensor))
        elif state == health.FROZEN:
            active.add(("frozen", sensor))
        elif state == health.NO_DATA:
            hold.add(("silent", sensor))
            hold.add(("frozen", sensor))
    return active, hold


@dataclass
class Changes:
    opened: list = field(default_factory=list)    # keys to open
    resolved: list = field(default_factory=list)  # keys to resolve


class AlertTracker:
    """Which alerts are open, and when they should open or resolve.

    step() only says what to do. The caller does it in the database and
    then confirms. Until it is confirmed the same change is asked for
    again, so a failed database write is retried on the next check.
    """

    def __init__(self):
        self.open = {}            # key -> alert id, as confirmed in the database
        self._absent_since = {}   # key -> monotonic time its condition was first seen gone

    def load(self, open_alerts: dict) -> None:
        """After a restart: take the alerts that are still open in the database."""
        self.open = dict(open_alerts)
        self._absent_since = {}

    def step(self, now_mono: float, active: set, hold: set = frozenset()) -> Changes:
        changes = Changes()
        changes.opened = sorted((k for k in active if k not in self.open), key=_sort_key)
        for key in sorted(self.open, key=_sort_key):
            if key in active or key in hold:
                self._absent_since.pop(key, None)  # still true (or unknown): start the wait again
                continue
            since = self._absent_since.setdefault(key, now_mono)
            if now_mono - since >= CLEAR_AFTER_S[key[0]]:
                changes.resolved.append(key)
        return changes

    def confirm_opened(self, key, alert_id: int) -> None:
        self.open[key] = alert_id

    def confirm_resolved(self, key) -> None:
        self.open.pop(key, None)
        self._absent_since.pop(key, None)


def _sort_key(key):
    return (key[0], key[1] or "")


class BurstDetector:
    """Watches for a burst of late readings, for the stale_burst alert."""

    def __init__(self):
        self._recent = deque()   # (received_mono, recorded_at) of late readings, before it opens
        self._active = False
        self._last_late_mono = None
        self.count = 0
        self.first_recorded = None
        self.last_recorded = None

    def observe(self, recorded_at: datetime, received_at: datetime, received_mono: float) -> None:
        """Take one newly stored reading. Readings that are not late are ignored."""
        if (received_at - recorded_at).total_seconds() <= LATE_S:
            return
        self._last_late_mono = received_mono

        if self._active:  # already open: keep the count and the time span up to date
            self.count += 1
            self.first_recorded = min(self.first_recorded, recorded_at)
            self.last_recorded = max(self.last_recorded, recorded_at)
            return

        self._recent.append((received_mono, recorded_at))
        while self._recent and received_mono - self._recent[0][0] > BURST_WINDOW_S:
            self._recent.popleft()
        if len(self._recent) >= BURST_MIN_COUNT:
            times = [recorded for _, recorded in self._recent]
            self._active = True
            self.count = len(times)
            self.first_recorded = min(times)
            self.last_recorded = max(times)
            self._recent.clear()

    def update(self, now_mono: float) -> bool:
        """Is a burst going on right now? It ends when no late reading came for 3 s."""
        if self._active and now_mono - self._last_late_mono >= BURST_QUIET_S:
            self._active = False
        return self._active

    def details(self) -> dict:
        """For the alert: for example 660 old readings covering 14:02:10 to 14:02:40."""
        return {
            "count": self.count,
            "covers_from": self.first_recorded.isoformat() if self.first_recorded else None,
            "covers_to": self.last_recorded.isoformat() if self.last_recorded else None,
            "late_over_s": LATE_S,
        }
