"""Health rules for the sensors.

Pure code: no database, no network, and no clock calls. The caller passes
the time in, so the rules can be tested with a fake clock.

Two kinds of time are passed in:
  * monotonic seconds (a float): for "how long since we last heard
    from this sensor". It cannot jump if someone changes the system clock.
  * wall-clock datetimes: for comparing with recorded_at, which is the
    sensor's own wall clock.

The state of a sensor is the first rule that matches, in this order:
  NO_DATA  nothing ever received (SILENT once the start-up grace is over)
  SILENT   we have not heard from it for longer than its silent limit
  BEHIND   data is arriving, but the newest value is older than 2 s
  FROZEN   fresh data is arriving, but the value has not changed for too long
  LIVE
"""

from dataclasses import dataclass
from datetime import datetime

NO_DATA = "NO_DATA"
SILENT = "SILENT"
BEHIND = "BEHIND"
FROZEN = "FROZEN"
LIVE = "LIVE"

SENSORS = ("gps", "battery", "imu")

STARTUP_GRACE_S = 10.0  # NO_DATA becomes SILENT after this long with nothing received
BEHIND_S = 2.0          # newest recorded_at older than this means BEHIND


@dataclass(frozen=True)
class Limits:
    silent_s: float    # over this long since the last reading arrived: SILENT
    silent_why: str
    frozen_s: float    # value unchanged for this long (in recorded_at time): FROZEN
    frozen_why: str


# One table, with the reason next to each value. Change a limit here only.
LIMITS = {
    "gps": Limits(
        silent_s=3.0,
        silent_why="It sends 1 reading a second, so 3 s is three missed readings",
        frozen_s=5.0,
        frozen_why="Receiver noise moves the last digits every second, even when the boat is still",
    ),
    "battery": Limits(
        silent_s=3.0,
        silent_why="It sends 1 reading a second, so 3 s is three missed readings",
        frozen_s=90.0,
        frozen_why="At 0.1 % resolution the reading normally stays the same for 23 to 43 s. "
                   "A steady battery is fine; 90 s is about twice the longest normal gap",
    ),
    "imu": Limits(
        silent_s=1.0,
        silent_why="It sends 20 readings a second, so 1 s is twenty missed readings",
        frozen_s=1.0,
        frozen_why="It always jitters. Twenty identical samples in a row do not happen by chance",
    ),
}

# Which fields are compared to decide "the value has not changed".
# Battery compares soc_pct only: voltage is derived from it.
COMPARE_FIELDS = {
    "gps": ("lat", "lon", "speed_mps", "heading_deg"),
    "battery": ("soc_pct",),
    "imu": ("ax", "ay", "az", "gx", "gy", "gz"),
}


def _compare_key(sensor: str, values: dict) -> tuple:
    return tuple(values[name] for name in COMPARE_FIELDS[sensor])


class SensorTrack:
    """What we know about one sensor. Changed only by observe()."""

    def __init__(self, sensor: str):
        self.sensor = sensor
        self.newest_recorded = None       # recorded_at of the newest reading seen
        self.newest_values = None         # the values of that reading
        self.received_at = None           # when that reading arrived (API wall clock, for display)
        self.last_received_mono = None    # monotonic seconds when it arrived (for the silent check)
        self.unchanged_since = None       # recorded_at of the first reading that had this value
        self._key = None                  # the compared fields of the newest reading

    def observe(self, recorded_at: datetime, values: dict, received_at: datetime, received_mono: float) -> bool:
        """Take one reading. Returns True if it was used, False if it was ignored.

        A reading that is not newer than the newest one seen is ignored
        completely. That covers duplicates, out-of-order readings and old
        bursts: none of them can replace a newer value, reset its age, end
        a silence or count towards frozen. (The caller still stores them.)
        """
        if self.newest_recorded is not None and recorded_at <= self.newest_recorded:
            return False

        key = _compare_key(self.sensor, values)
        if key != self._key:  # the value changed (or this is the first reading)
            self._key = key
            self.unchanged_since = recorded_at

        self.newest_recorded = recorded_at
        self.newest_values = dict(values)
        self.received_at = received_at
        self.last_received_mono = received_mono
        return True


@dataclass(frozen=True)
class Verdict:
    state: str
    reason: str                  # one line, in plain words
    age_s: float | None          # now minus newest recorded_at
    unchanged_for_s: float | None  # recorded_at span with the same value
    silent_for_s: float | None   # now minus last arrival, monotonic


def evaluate(track: SensorTrack, now_mono: float, now_wall: datetime, started_mono: float) -> Verdict:
    """The state of one sensor right now. First matching rule wins."""
    limits = LIMITS[track.sensor]

    # 1. NO_DATA: nothing ever received
    if track.newest_recorded is None:
        if now_mono - started_mono > STARTUP_GRACE_S:
            return Verdict(SILENT, f"Nothing received since start-up ({STARTUP_GRACE_S:g} s grace is over)",
                           None, None, None)
        return Verdict(NO_DATA, f"Nothing received yet (start-up grace {STARTUP_GRACE_S:g} s)",
                       None, None, None)

    silent_for = now_mono - track.last_received_mono
    age = max((now_wall - track.newest_recorded).total_seconds(), 0.0)
    unchanged_for = (track.newest_recorded - track.unchanged_since).total_seconds()

    # 2. SILENT: nothing has arrived for too long
    if silent_for > limits.silent_s:
        return Verdict(SILENT, f"No data for {silent_for:.1f} s (limit {limits.silent_s:g} s). {limits.silent_why}",
                       age, unchanged_for, silent_for)

    # 3. BEHIND: data arrives, but what arrives is old
    if age > BEHIND_S:
        return Verdict(BEHIND, f"Data is arriving but the newest value is {age:.1f} s old (limit {BEHIND_S:g} s)",
                       age, unchanged_for, silent_for)

    # 4. FROZEN: fresh data, but the value has not moved
    if unchanged_for >= limits.frozen_s:
        return Verdict(FROZEN, f"Same value for {unchanged_for:.1f} s (limit {limits.frozen_s:g} s). {limits.frozen_why}",
                       age, unchanged_for, silent_for)

    # 5. LIVE
    return Verdict(LIVE, f"Fresh data, newest value is {age:.1f} s old", age, unchanged_for, silent_for)
