"""Alert rules and the Monitor's alert handling. A fake clock and an in-memory store, no database."""

import asyncio

from app import alerts, health
from app.alerts import STALE_BURST, AlertTracker, BurstDetector, conditions_from_states
from app.monitor import Monitor
from tests.simulation import T0, fifo_readings, wall

SILENT_GPS = ("silent", "gps")


# --- the pure rules ------------------------------------------------------

def test_conditions_from_states():
    active, hold = conditions_from_states(
        {"gps": health.SILENT, "battery": health.FROZEN, "imu": health.NO_DATA})
    assert active == {("silent", "gps"), ("frozen", "battery")}
    assert hold == {("silent", "imu"), ("frozen", "imu")}
    # BEHIND and LIVE open nothing by themselves
    assert conditions_from_states({"gps": health.BEHIND, "battery": health.LIVE, "imu": health.LIVE}) == (set(), set())


def test_tracker_asks_to_open_until_it_is_confirmed():
    tracker = AlertTracker()
    assert tracker.step(0.0, {SILENT_GPS}).opened == [SILENT_GPS]
    assert tracker.step(0.25, {SILENT_GPS}).opened == [SILENT_GPS]   # database write failed: ask again
    tracker.confirm_opened(SILENT_GPS, 5)
    assert tracker.step(0.5, {SILENT_GPS}).opened == []              # confirmed: asked only once


def test_alert_resolves_only_after_condition_is_gone_for_2s():
    tracker = AlertTracker()
    tracker.confirm_opened(SILENT_GPS, 5)
    assert tracker.step(10.0, set()).resolved == []     # just went away
    assert tracker.step(11.9, set()).resolved == []     # 1.9 s
    assert tracker.step(12.0, set()).resolved == [SILENT_GPS]


def test_a_flapping_condition_does_not_resolve():
    tracker = AlertTracker()
    tracker.confirm_opened(SILENT_GPS, 5)
    tracker.step(10.0, set())             # gone ...
    tracker.step(11.5, {SILENT_GPS})      # ... back after 1.5 s: the wait starts over
    assert tracker.step(12.5, set()).resolved == []
    assert tracker.step(13.4, set()).resolved == []
    assert tracker.step(14.5, set()).resolved == [SILENT_GPS]


def test_a_condition_on_hold_is_not_counted_as_gone():
    tracker = AlertTracker()
    tracker.confirm_opened(SILENT_GPS, 5)
    for t in (0.0, 5.0, 60.0):
        assert tracker.step(t, set(), hold={SILENT_GPS}).resolved == []


def test_alerts_loaded_after_a_restart_are_not_opened_again():
    tracker = AlertTracker()
    tracker.load({SILENT_GPS: 7})
    assert tracker.step(0.0, {SILENT_GPS}).opened == []


def burst_reading(detector, recorded_s, received_s):
    detector.observe(wall(int(recorded_s * 1000)), wall(int(received_s * 1000)), received_s)


def test_burst_needs_three_late_readings_within_5s():
    d = BurstDetector()
    burst_reading(d, 0, 10)
    burst_reading(d, 1, 10.1)
    assert d.update(10.2) is False          # two are not enough
    burst_reading(d, 2, 10.2)
    assert d.update(10.3) is True


def test_late_readings_spread_over_more_than_5s_do_not_open_a_burst():
    d = BurstDetector()
    for received in (10.0, 13.0, 16.0, 19.0):   # one every 3 s: never 3 within 5 s
        burst_reading(d, 0, received)
    assert d.update(19.1) is False


def test_readings_that_are_not_late_are_ignored():
    d = BurstDetector()
    for i in range(50):
        burst_reading(d, 10 + i * 0.01, 11.0 + i * 0.01)   # 1 s old: normal
    assert d.update(12.0) is False


def test_burst_tracks_count_and_span_and_ends_after_3s_quiet():
    d = BurstDetector()
    for i in range(10):
        burst_reading(d, 100 + i, 130)             # recorded 100..109, arriving at 130
    assert d.update(130.0) is True
    burst_reading(d, 110, 130.5)
    details = d.details()
    assert details["count"] == 11
    assert details["covers_from"] == wall(100_000).isoformat()
    assert details["covers_to"] == wall(110_000).isoformat()
    assert d.update(133.4) is True                 # 2.9 s since the last late reading
    assert d.update(133.5) is False                # 3.0 s: over


# --- the Monitor, with a fake clock and an in-memory store --------------

class MemoryStore:
    """Same methods as PgAlertStore."""

    def __init__(self, already_open=None):
        self.already_open = already_open or {}
        self.rows = {}        # id -> dict
        self.events = []      # (kind of event, key, seconds since T0)
        self.fail = False
        self._next_id = 100

    def _seconds(self, when):
        return (when - T0).total_seconds()

    async def load_open(self):
        return dict(self.already_open)

    async def open(self, key, opened_at, details):
        if self.fail:
            raise ConnectionError("database down")
        self._next_id += 1
        self.rows[self._next_id] = {"key": key, "opened_at": opened_at, "resolved_at": None, "details": details}
        self.events.append(("open", key, self._seconds(opened_at)))
        return self._next_id

    async def update_details(self, alert_id, details):
        self.rows[alert_id]["details"] = details

    async def resolve(self, alert_id, resolved_at, details=None):
        if self.fail:
            raise ConnectionError("database down")
        row = self.rows.setdefault(alert_id, {"key": None, "details": {}})
        row["resolved_at"] = resolved_at
        if details is not None:
            row["details"] = details
        self.events.append(("resolve", row["key"] or ("loaded", alert_id), self._seconds(resolved_at)))

    def opened(self):
        return [(key, t) for kind, key, t in self.events if kind == "open"]

    def resolved(self):
        return [(key, t) for kind, key, t in self.events if kind == "resolve"]


def drive(monitor, readings, total_ms, step_ms=250, on_step=None):
    """Feed readings and run the 250 ms cycle, on a fake clock."""
    monitor.started_mono = 0.0

    async def go():
        i = 0
        for now_ms in range(0, total_ms, step_ms):
            while i < len(readings) and readings[i][0] <= now_ms:
                received_ms, recorded_ms, sensor, values = readings[i]
                monitor.on_readings([(sensor, wall(recorded_ms), 0, values)], wall(received_ms), received_ms / 1000)
                i += 1
            if on_step:
                on_step(now_ms)
            await monitor.step(now_ms / 1000, wall(now_ms))

    asyncio.run(go())


def test_ten_minutes_of_normal_data_opens_no_alerts():
    store = MemoryStore()
    drive(Monitor(store), fifo_readings(600), 600_000)
    assert store.events == []


def test_silent_gps_opens_one_alert_after_about_3s_and_resolves_after_it_returns():
    store = MemoryStore()
    readings = [r for r in fifo_readings(60) if not (r[2] == "gps" and 20_000 <= r[1] < 30_000)]
    drive(Monitor(store), readings, 60_000)
    ((key, opened),) = store.opened()
    assert key == SILENT_GPS
    assert 22.0 < opened < 22.6        # last gps arrived at 19.12 s; over 3 s later is the 22.25 s check
    ((key, resolved),) = store.resolved()
    assert 32.0 < resolved < 33.5      # data is back at 30.1 s, then 2 s of waiting


def test_frozen_imu_opens_one_alert_after_about_1s():
    store = MemoryStore()
    held = {}
    readings = []
    for received_ms, recorded_ms, sensor, values in fifo_readings(60):
        if sensor == "imu" and 20_000 <= recorded_ms < 30_000:
            values = held.setdefault("v", values)      # the first value of the fault repeats, fresh timestamps
        readings.append((received_ms, recorded_ms, sensor, values))
    drive(Monitor(store), readings, 60_000)
    ((key, opened),) = store.opened()
    assert key == ("frozen", "imu")
    assert 20.9 < opened < 21.5
    ((key, resolved),) = store.resolved()
    assert 32.0 < resolved < 32.6


def test_link_drop_gives_three_silent_alerts_then_one_stale_burst():
    store = MemoryStore()
    monitor = Monitor(store)
    drive(monitor, fifo_readings(90, drop_from_ms=20_000, drop_to_ms=35_000), 90_000)

    opened = store.opened()
    assert [key for key, _ in opened].count(STALE_BURST) == 1
    assert sorted(key for key, _ in opened if key != STALE_BURST) == [("silent", "battery"), ("silent", "gps"), ("silent", "imu")]
    assert len(opened) == 4                                       # nothing else, nothing twice
    times = dict(opened)
    assert times[("silent", "imu")] < times[("silent", "gps")]    # imu has the 1 s limit
    assert times[STALE_BURST] > 35.0                              # opens on recovery, after the drop
    assert all(t < 35.0 for key, t in opened if key != STALE_BURST)
    assert len(store.resolved()) == 4 and not monitor.alerts.open  # all closed again

    burst = next(row for row in store.rows.values() if row["key"] == STALE_BURST)
    assert 250 < burst["details"]["count"] < 400                  # about 22 readings a second for 15 s
    assert burst["details"]["covers_from"] < wall(22_000).isoformat()


def test_alerts_open_after_a_restart_are_picked_up_and_not_duplicated():
    store = MemoryStore(already_open={SILENT_GPS: 7})
    # no data at all for 20 s: gps stays silent, so alert 7 simply carries on
    monitor = Monitor(store)
    drive(monitor, [], 20_000)
    assert [key for key, _ in store.opened() if key == SILENT_GPS] == []
    assert monitor.alerts.open[SILENT_GPS] == 7


def test_an_alert_from_before_a_restart_resolves_when_the_sensor_is_back():
    store = MemoryStore(already_open={SILENT_GPS: 7})
    monitor = Monitor(store)
    drive(monitor, fifo_readings(30), 30_000)
    ((key, resolved),) = store.resolved()
    assert key == ("loaded", 7)
    assert not monitor.alerts.open
    assert 2.0 <= resolved < 3.5     # held during start-up, then 2 s after the first data


def test_start_up_grace_then_silent_alerts_if_nothing_ever_arrives():
    store = MemoryStore()
    drive(Monitor(store), [], 15_000)
    assert sorted(key for key, _ in store.opened()) == [("silent", "battery"), ("silent", "gps"), ("silent", "imu")]
    assert all(10.0 < t < 10.6 for _, t in store.opened())


def test_a_database_failure_does_not_stop_checking_and_the_alert_keeps_its_real_start_time():
    store = MemoryStore()
    monitor = Monitor(store)
    readings = [r for r in fifo_readings(40) if not (r[2] == "gps" and r[1] >= 20_000)]

    def on_step(now_ms):
        store.fail = 21_000 <= now_ms < 27_000     # down when the alert first tries to open (22.25 s)

    drive(monitor, readings, 40_000, on_step=on_step)
    ((key, opened),) = store.opened()
    # Written once the database answered (after 27 s), but stamped with when the sensor went silent
    assert key == SILENT_GPS and 22.0 < opened < 22.6
    assert monitor.verdicts["gps"].state == health.SILENT   # health kept being checked all along


def test_a_silence_that_ends_while_the_database_is_down_is_still_recorded():
    """Found by stopping the database for 30 s: the sensors were silent, but by the time the alerts
    could be written the data was back, the conditions had cleared, and no alert was ever written."""
    store = MemoryStore()
    monitor = Monitor(store)
    # link down 20 s to 26 s, so every sensor is silent for a while, then catches up
    readings = fifo_readings(60, drop_from_ms=20_000, drop_to_ms=26_000)

    def on_step(now_ms):
        store.fail = 20_000 <= now_ms < 40_000     # the database is down for the whole silence and 14 s more

    drive(monitor, readings, 60_000, on_step=on_step)

    opened = {key: t for key, t in store.opened()}
    resolved = {key for key, _ in store.resolved()}
    for sensor in ("gps", "battery", "imu"):
        key = ("silent", sensor)
        assert key in opened, f"no silent alert for {sensor} was ever written"
        assert 20.5 < opened[key] < 24.0, (sensor, opened[key])   # when it went silent, not when the database came back (40 s)
        assert key in resolved
