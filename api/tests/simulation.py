"""A fake clock and a replay of normal simulator data, for the health tests.

All times are whole milliseconds, so there is no floating point drift.
The fake clock has two faces, like the real one:
  wall(ms)  a datetime, for recorded_at / received_at / "now"
  ms / 1000 a monotonic number of seconds, for elapsed time
"""

from datetime import datetime, timedelta, timezone

import model  # the real simulator model, see conftest.py

from app.health import SENSORS, SensorTrack, evaluate

T0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
SEED = 42


def wall(ms: int) -> datetime:
    return T0 + timedelta(milliseconds=ms)


def feed(track: SensorTrack, recorded_ms: int, values: dict, received_ms: int | None = None) -> bool:
    """Deliver one reading. By default it arrives 50 ms after it was recorded."""
    if received_ms is None:
        received_ms = recorded_ms + 50
    return track.observe(wall(recorded_ms), values, wall(received_ms), received_ms / 1000)


def verdict(track: SensorTrack, now_ms: int, started_ms: int = 0):
    return evaluate(track, now_ms / 1000, wall(now_ms), started_ms / 1000)


def normal_readings(minutes: float):
    """Every reading the real model makes for `minutes`, as (received_ms, recorded_ms, sensor, values).

    The sender sends every 100 ms, so a reading waits for the next 100 ms
    boundary, plus 20 ms to cross the network. Sorted by arrival.
    """
    out = []
    for base in range(int(minutes * 60 * 20)):
        recorded_ms = base * 50
        received_ms = (recorded_ms // 100 + 1) * 100 + 20
        out.append((received_ms, recorded_ms, "imu", model.values(SEED, "imu", base)))
        if base % 20 == 0:
            second = base // 20
            out.append((received_ms, recorded_ms, "gps", model.values(SEED, "gps", second)))
            out.append((received_ms, recorded_ms, "battery", model.values(SEED, "battery", second)))
    out.sort(key=lambda r: r[0])
    return out


def fifo_readings(seconds: int, drop_from_ms: int | None = None, drop_to_ms: int | None = None):
    """Replay the real model through the real sender rules.

    One queue, oldest first. Every 100 ms the sender sends up to 20 readings
    (arriving 20 ms later). While the link is down (drop_from_ms to drop_to_ms)
    nothing is sent and the queue grows. Returns (received_ms, recorded_ms, sensor, values).
    """
    from collections import deque

    produced = []
    for base in range(seconds * 20):
        produced.append((base * 50, "imu", model.values(SEED, "imu", base)))
        if base % 20 == 0:
            produced.append((base * 50, "gps", model.values(SEED, "gps", base // 20)))
            produced.append((base * 50, "battery", model.values(SEED, "battery", base // 20)))

    out, queue, i = [], deque(), 0
    for tick_ms in range(100, seconds * 1000 + 30_000, 100):
        while i < len(produced) and produced[i][0] < tick_ms:
            queue.append(produced[i])
            i += 1
        link_down = drop_from_ms is not None and drop_from_ms <= tick_ms < drop_to_ms
        if not link_down:
            for _ in range(min(20, len(queue))):
                recorded_ms, sensor, values = queue.popleft()
                out.append((tick_ms + 20, recorded_ms, sensor, values))
    return out


def run_normal(minutes: float, check_every_ms: int = 250):
    """Replay normal data and check health every 250 ms, like the real loop.

    Yields (now_ms, {sensor: verdict}) at each check.
    """
    tracks = {s: SensorTrack(s) for s in SENSORS}
    readings = normal_readings(minutes)
    next_reading = 0
    for now_ms in range(0, int(minutes * 60 * 1000), check_every_ms):
        while next_reading < len(readings) and readings[next_reading][0] <= now_ms:
            received_ms, recorded_ms, sensor, values = readings[next_reading]
            feed(tracks[sensor], recorded_ms, values, received_ms)
            next_reading += 1
        yield now_ms, {s: verdict(tracks[s], now_ms) for s in SENSORS}, tracks
