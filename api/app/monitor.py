"""The live state of the boat: one SensorTrack per sensor, checked every 250 ms.

This is the thin, impure shell around health.py. It reads the clocks and
passes the time in; all the rules are in health.py.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

from . import health

log = logging.getLogger("monitor")

CHECK_EVERY_S = 0.25


class Monitor:
    def __init__(self):
        self.started_mono = time.monotonic()
        self.tracks = {sensor: health.SensorTrack(sensor) for sensor in health.SENSORS}
        self.verdicts = {}      # sensor -> latest Verdict
        self._last_state = {}   # sensor -> state at the previous check, to log changes

    def on_readings(self, readings, received_at: datetime, received_mono: float) -> None:
        """Called by /ingest with the readings that were newly stored.

        readings: (sensor, recorded_at, seq, values). Oldest first, so a batch
        sent in a odd order still builds the state in time order.
        """
        for sensor, recorded_at, _seq, values in sorted(readings, key=lambda r: r[1]):
            self.tracks[sensor].observe(recorded_at, values, received_at, received_mono)

    def check(self, now_mono: float | None = None, now_wall: datetime | None = None) -> dict:
        """Work out the state of every sensor. The clocks are read here and nowhere else."""
        if now_mono is None:
            now_mono = time.monotonic()
        if now_wall is None:
            now_wall = datetime.now(timezone.utc)

        for sensor, track in self.tracks.items():
            verdict = health.evaluate(track, now_mono, now_wall, self.started_mono)
            self.verdicts[sensor] = verdict
            if self._last_state.get(sensor) != verdict.state:
                log.info("%-7s %s -> %s: %s", sensor, self._last_state.get(sensor, "-"), verdict.state, verdict.reason)
                self._last_state[sensor] = verdict.state
        return self.verdicts

    async def run(self) -> None:
        """The check loop: every 250 ms, on a fixed schedule so it does not drift."""
        next_at = time.monotonic()
        while True:
            try:
                self.check()
            except Exception:
                log.exception("health check failed")
            next_at += CHECK_EVERY_S
            delay = next_at - time.monotonic()
            if delay < 0:  # a slow check: do not try to catch up
                next_at = time.monotonic()
                delay = 0
            await asyncio.sleep(delay)
