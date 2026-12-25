"""The live state of the boat: one SensorTrack per sensor, checked every 250 ms.

This is the thin, impure shell around health.py and alerts.py. It reads
the clocks and passes the time in, and it writes alerts through a store.
All the rules are in health.py and alerts.py.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

from . import alerts, health
from .alert_store import PgAlertStore

log = logging.getLogger("monitor")

CHECK_EVERY_S = 0.25

# What each field is measured in, for the sensor cards
UNITS = {
    "gps": {"lat": "deg", "lon": "deg", "speed_mps": "m/s", "heading_deg": "deg"},
    "battery": {"soc_pct": "%", "voltage": "V"},
    "imu": {"ax": "g", "ay": "g", "az": "g", "gx": "deg/s", "gy": "deg/s", "gz": "deg/s"},
}


def _round(value):
    return None if value is None else round(value, 3)


class Monitor:
    def __init__(self, store=None):
        self.store = store or PgAlertStore()
        self.started_mono = time.monotonic()
        self.tracks = {sensor: health.SensorTrack(sensor) for sensor in health.SENSORS}
        self.verdicts = {}      # sensor -> latest Verdict
        self.alerts = alerts.AlertTracker()
        self.burst = alerts.BurstDetector()
        self._last_state = {}   # sensor -> state at the previous check, to log changes
        self._loaded = False    # have the open alerts been read from the database yet?
        self._burst_written = None  # the burst details last saved, to save only on change
        self._store_failing = False
        self._wanted_since = {}  # ("open"|"resolve", key) -> when the change was first needed
        self._wanted_details = {}  # key -> details as they were when the alert was first needed
        self._lapsed = {}          # key -> (began, details): needed, never written, already over

    def on_readings(self, readings, received_at: datetime, received_mono: float) -> None:
        """Called by /ingest with the readings that were newly stored.

        readings: (sensor, recorded_at, seq, values). Oldest first, so a batch
        sent in an odd order still builds the state in time order.
        """
        for sensor, recorded_at, _seq, values in sorted(readings, key=lambda r: r[1]):
            self.tracks[sensor].observe(recorded_at, values, received_at, received_mono)
            self.burst.observe(recorded_at, received_at, received_mono)

    def check(self, now_mono: float, now_wall: datetime) -> dict:
        """Work out the state of every sensor."""
        for sensor, track in self.tracks.items():
            verdict = health.evaluate(track, now_mono, now_wall, self.started_mono)
            self.verdicts[sensor] = verdict
            if self._last_state.get(sensor) != verdict.state:
                log.info("%-7s %s -> %s: %s", sensor, self._last_state.get(sensor, "-"), verdict.state, verdict.reason)
                self._last_state[sensor] = verdict.state
        return self.verdicts

    def sensor_snapshot(self, now_mono: float, now_wall: datetime) -> list:
        """One dict per sensor, worked out for this exact moment. Used by GET /sensors."""
        out = []
        for sensor, track in self.tracks.items():
            verdict = health.evaluate(track, now_mono, now_wall, self.started_mono)
            limits = health.LIMITS[sensor]
            out.append({
                "id": sensor,
                "state": verdict.state,
                "reason": verdict.reason,
                "values": track.newest_values,
                "units": UNITS[sensor],
                "recorded_at": track.newest_recorded.isoformat() if track.newest_recorded else None,
                "received_at": track.received_at.isoformat() if track.received_at else None,
                "age_s": _round(verdict.age_s),
                "unchanged_for_s": _round(verdict.unchanged_for_s),
                "limits": {
                    "silent_s": limits.silent_s,
                    "behind_s": health.BEHIND_S,
                    "frozen_s": limits.frozen_s,
                    "silent_why": limits.silent_why,
                    "frozen_why": limits.frozen_why,
                },
            })
        return out

    async def sync_alerts(self, now_mono: float, now_wall: datetime) -> None:
        """Open and resolve alerts so they match the current states. Raises if the store fails."""
        if not self._loaded:
            self.alerts.load(await self.store.load_open())  # after a restart, pick up open alerts
            self._loaded = True
            if self.alerts.open:
                log.info("reloaded %d open alert(s) from the database", len(self.alerts.open))

        active, hold = alerts.conditions_from_states({s: v.state for s, v in self.verdicts.items()})
        if self.burst.update(now_mono):
            active.add(alerts.STALE_BURST)
        changes = self.alerts.step(now_mono, active, hold)

        # A change that cannot be written yet (database down) keeps the time it was first needed,
        # so the alert says when the problem began, not when the database came back.
        wanted = {("open", k) for k in changes.opened} | {("resolve", k) for k in changes.resolved}
        for w, since in self._wanted_since.items():
            if w[0] == "open" and w not in wanted:
                # Wanted, never written (database down), and the problem has gone again. It still
                # happened, so it is written below as an alert that is already over.
                self._lapsed[w[1]] = (since, self._wanted_details.pop(w[1]))
        self._wanted_since = {w: t for w, t in self._wanted_since.items() if w in wanted}
        for w in wanted:
            if w not in self._wanted_since:
                self._wanted_since[w] = now_wall
                if w[0] == "open":
                    self._wanted_details[w[1]] = self._details_for(w[1])

        for key, (since, details) in list(self._lapsed.items()):
            alert_id = await self.store.open(key, since, details)
            await self.store.resolve(alert_id, now_wall, None)
            del self._lapsed[key]
            log.info("ALERT RECORDED LATE %s %s (it began %s and was over before it could be written)",
                     key[0], key[1] or "boat", since.strftime("%H:%M:%S"))

        for key in changes.opened:
            alert_id = await self.store.open(key, self._wanted_since[("open", key)], self._details_for(key))
            self.alerts.confirm_opened(key, alert_id)
            self._wanted_since.pop(("open", key), None)
            self._wanted_details.pop(key, None)
            if key == alerts.STALE_BURST:
                self._burst_written = self.burst.details()
            log.info("ALERT OPENED   %s %s (id %s)", key[0], key[1] or "boat", alert_id)

        for key in changes.resolved:
            final = self.burst.details() if key == alerts.STALE_BURST else None
            await self.store.resolve(self.alerts.open[key], self._wanted_since[("resolve", key)], final)
            self.alerts.confirm_resolved(key)
            self._wanted_since.pop(("resolve", key), None)
            log.info("ALERT RESOLVED %s %s", key[0], key[1] or "boat")

        # While a burst is open, keep its count and time span up to date
        if alerts.STALE_BURST in self.alerts.open and self.burst.details() != self._burst_written:
            await self.store.update_details(self.alerts.open[alerts.STALE_BURST], self.burst.details())
            self._burst_written = self.burst.details()

    def _details_for(self, key) -> dict:
        kind, sensor = key
        if kind == "stale_burst":
            return self.burst.details()
        details = {"reason": self.verdicts[sensor].reason}
        if kind == "frozen":
            details["value"] = self.tracks[sensor].newest_values
        return details

    async def step(self, now_mono: float | None = None, now_wall: datetime | None = None) -> None:
        """One 250 ms cycle. The clocks are read here and nowhere else."""
        if now_mono is None:
            now_mono = time.monotonic()
        if now_wall is None:
            now_wall = datetime.now(timezone.utc)
        self.check(now_mono, now_wall)
        try:
            await self.sync_alerts(now_mono, now_wall)
            if self._store_failing:
                self._store_failing = False
                log.info("alert database is back")
        except Exception as exc:
            # Health checking carries on. The change is asked for again at the next cycle.
            if not self._store_failing:
                self._store_failing = True
                log.warning("cannot write alerts, will retry: %s", type(exc).__name__)

    async def run(self) -> None:
        """The check loop: every 250 ms, on a fixed schedule so it does not drift."""
        next_at = time.monotonic()
        while True:
            try:
                await self.step()
            except Exception:
                log.exception("health check failed")
            next_at += CHECK_EVERY_S
            delay = next_at - time.monotonic()
            if delay < 0:  # a slow check: do not try to catch up
                next_at = time.monotonic()
                delay = 0
            await asyncio.sleep(delay)
