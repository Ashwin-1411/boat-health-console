"""The Monitor wiring, with explicit times (no real clock, no database)."""

from app.health import BEHIND, LIVE, NO_DATA, SILENT
from app.monitor import Monitor
from tests.simulation import T0, wall

GPS = {"lat": 13.05, "lon": 80.28, "speed_mps": 1.5, "heading_deg": 90.0}


def reading(sensor, ms, values):
    return (sensor, wall(ms), 0, values)


def test_readings_reach_the_right_sensor():
    monitor = Monitor()
    monitor.started_mono = 0.0
    monitor.on_readings([reading("gps", 1000, GPS)], wall(1050), 1.05)
    states = {s: v.state for s, v in monitor.check(1.1, wall(1100)).items()}
    assert states == {"gps": LIVE, "battery": NO_DATA, "imu": NO_DATA}


def test_a_batch_in_odd_order_still_ends_with_the_newest_value():
    monitor = Monitor()
    monitor.started_mono = 0.0
    older = dict(GPS, lat=13.0)
    newer = dict(GPS, lat=14.0)
    monitor.on_readings([reading("gps", 2000, newer), reading("gps", 1000, older)], wall(2050), 2.05)
    assert monitor.tracks["gps"].newest_values["lat"] == 14.0


def test_sensor_snapshot_has_what_the_page_needs():
    monitor = Monitor()
    monitor.started_mono = 0.0
    monitor.on_readings([reading("gps", 1000, GPS)], wall(1050), 1.05)
    by_id = {s["id"]: s for s in monitor.sensor_snapshot(1.5, wall(1500))}
    gps = by_id["gps"]
    assert gps["state"] == LIVE and gps["values"] == GPS
    assert gps["age_s"] == 0.5 and gps["unchanged_for_s"] == 0.0
    assert gps["recorded_at"] == wall(1000).isoformat() and gps["received_at"] == wall(1050).isoformat()
    assert gps["limits"]["silent_s"] == 3.0 and gps["limits"]["frozen_s"] == 5.0 and gps["limits"]["behind_s"] == 2.0
    assert gps["units"]["speed_mps"] == "m/s"
    # a sensor that never reported has no values, and says so
    assert by_id["imu"]["state"] == NO_DATA and by_id["imu"]["values"] is None and by_id["imu"]["age_s"] is None


def test_state_follows_the_clock_that_is_passed_in():
    monitor = Monitor()
    monitor.started_mono = 0.0
    monitor.on_readings([reading("gps", 1000, GPS)], wall(1050), 1.05)
    assert monitor.check(2.0, wall(2000))["gps"].state == LIVE
    assert monitor.check(3.6, wall(3600))["gps"].state == BEHIND
    assert monitor.check(4.2, wall(4200))["gps"].state == SILENT


def test_an_alert_is_stamped_when_it_was_noticed_not_when_the_database_came_back():
    """Found by stopping the database: sensors went silent, the alert could not be written for
    30 s, and its opened_at was the moment the write finally worked."""
    import asyncio

    from tests.simulation import T0
    from tests.test_alerts import MemoryStore

    store = MemoryStore()
    monitor = Monitor(store=store)
    monitor.started_mono = 0.0
    values = {"gps": GPS, "battery": {"soc_pct": 50.0, "voltage": 12.0},
              "imu": {"ax": 0.0, "ay": 0.0, "az": 1.0, "gx": 0.0, "gy": 0.0, "gz": 0.0}}
    monitor.on_readings([reading(s, 1000, v) for s, v in values.items()], wall(1050), 1.05)

    async def run():
        store.fail = True
        t = 1.25
        while t < 8.0:                    # the database is down from 1.25 s to 8 s
            await monitor.step(t, wall(int(t * 1000)))
            t += 0.25
        store.fail = False
        while t < 9.0:
            await monitor.step(t, wall(int(t * 1000)))
            t += 0.25
    asyncio.run(run())

    opened = {key: seconds for kind, key, seconds in store.events if kind == "open"}
    imu_silent_at = opened[("silent", "imu")]
    assert 2.0 <= imu_silent_at <= 2.6, imu_silent_at      # imu is silent 1 s after its last reading
