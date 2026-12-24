"""Health rule tests 1 to 6 from CLAUDE.md. A fake clock, no database.

Rules, first match wins: NO_DATA, SILENT, BEHIND, FROZEN, LIVE.
"""

import pytest

from app.health import BEHIND, FROZEN, LIVE, NO_DATA, SILENT, SensorTrack
from tests.simulation import feed, run_normal, verdict

BATTERY = {"soc_pct": 87.3, "voltage": 12.37}
IMU = {"ax": 0.01, "ay": -0.02, "az": 1.0, "gx": 0.5, "gy": 0.1, "gz": -0.3}


def gps_at(second: int) -> dict:
    """A gps value that is different every second."""
    return {"lat": 13.05 + second * 1e-5, "lon": 80.28, "speed_mps": 1.5, "heading_deg": 90.0}


def imu_at(n: int) -> dict:
    """An imu value that is different every sample."""
    return {"ax": 0.001 * n, "ay": 0.0, "az": 1.0, "gx": 0.0, "gy": 0.0, "gz": 0.0}


# --- Test 1: battery -----------------------------------------------------

def test_1_steady_battery_stays_live_for_60s_and_becomes_frozen_at_90s():
    track = SensorTrack("battery")
    for second in range(0, 96):  # one reading per second, the same soc every time
        feed(track, second * 1000, BATTERY)
        state = verdict(track, second * 1000 + 100).state
        assert state == (LIVE if second < 90 else FROZEN), f"at {second} s the state was {state}"


def test_1_battery_frozen_check_looks_at_soc_only():
    # voltage is derived from soc, so a wobbling voltage must not hide a frozen soc
    track = SensorTrack("battery")
    for second in range(0, 95):
        feed(track, second * 1000, {"soc_pct": 87.3, "voltage": 12.37 + (second % 2) * 0.001})
    assert verdict(track, 94_100).state == FROZEN


def test_1_battery_that_changes_every_30s_is_never_frozen():
    track = SensorTrack("battery")
    for second in range(0, 300):
        feed(track, second * 1000, {"soc_pct": 90.0 - (second // 30) * 0.1, "voltage": 12.0})
        assert verdict(track, second * 1000 + 100).state == LIVE


def test_1_frozen_span_is_measured_in_recorded_time_up_to_the_newest_reading():
    # gps value unchanged from 0 s to 4 s (recorded). At 5.5 s the newest reading is 1.5 s
    # old: not behind, not silent. The span is 4 s, below the 5 s limit, so LIVE.
    # (Measuring up to "now" would wrongly give 5.5 s and FROZEN.)
    track = SensorTrack("gps")
    for second in range(0, 5):
        feed(track, second * 1000, {"lat": 13.05, "lon": 80.28, "speed_mps": 1.5, "heading_deg": 90.0})
    state = verdict(track, 5_500)
    assert state.state == LIVE
    assert state.unchanged_for_s == pytest.approx(4.0)


# --- Test 2: imu ---------------------------------------------------------

def test_2_steady_imu_becomes_frozen_after_1s():
    track = SensorTrack("imu")
    for n in range(0, 41):  # 20 readings per second for 2 s, all identical
        ms = n * 50
        feed(track, ms, IMU)
        state = verdict(track, ms + 10).state
        assert state == (LIVE if ms < 1000 else FROZEN), f"at {ms} ms the state was {state}"


def test_2_imu_with_normal_jitter_stays_live():
    track = SensorTrack("imu")
    for n in range(0, 400):
        feed(track, n * 50, imu_at(n))
        assert verdict(track, n * 50 + 10).state == LIVE


# --- Test 3: silent ------------------------------------------------------

@pytest.mark.parametrize("sensor, limit_ms", [("gps", 3000), ("battery", 3000), ("imu", 1000)])
def test_3_sensor_is_silent_once_the_limit_is_passed(sensor, limit_ms):
    track = SensorTrack(sensor)
    values = {"gps": gps_at(1), "battery": BATTERY, "imu": IMU}[sensor]
    feed(track, 20_000, values, received_ms=20_050)
    last_received = 20_050
    assert verdict(track, last_received + limit_ms).state != SILENT       # exactly at the limit: not over it
    assert verdict(track, last_received + limit_ms + 1).state == SILENT   # just over
    assert verdict(track, last_received + 60_000).state == SILENT         # and it stays silent


def test_3_nothing_ever_received_is_no_data_then_silent_after_10s_grace():
    track = SensorTrack("gps")
    assert verdict(track, 100, started_ms=0).state == NO_DATA
    assert verdict(track, 10_000, started_ms=0).state == NO_DATA
    assert verdict(track, 10_001, started_ms=0).state == SILENT


def test_3_a_sensor_that_stops_is_behind_before_it_is_silent():
    # gps: silent limit 3 s, behind limit 2 s, so there is a window where it is BEHIND
    track = SensorTrack("gps")
    feed(track, 20_000, gps_at(1), received_ms=20_050)
    assert verdict(track, 21_000).state == LIVE
    assert verdict(track, 22_500).state == BEHIND
    assert verdict(track, 23_100).state == SILENT


# --- Test 4: old bursts --------------------------------------------------

def test_4_old_readings_never_replace_a_newer_value_or_reset_its_age():
    track = SensorTrack("gps")
    for second in range(0, 101):
        feed(track, second * 1000, gps_at(second))
    assert verdict(track, 106_000).state == SILENT
    newest = dict(track.newest_values)

    for second in range(80, 91):  # a burst of old readings arrives at 106 s
        assert feed(track, second * 1000, gps_at(second), received_ms=106_000) is False

    after = verdict(track, 106_100)
    assert after.state == SILENT                    # not LIVE, and the burst did not end the silence
    assert track.newest_values == newest            # the newer value is still the latest
    assert after.age_s == pytest.approx(6.1)        # still 6.1 s old, the age was not reset


def test_4_a_burst_of_old_readings_after_a_gap_is_behind_not_live():
    track = SensorTrack("gps")
    for second in range(0, 101):
        feed(track, second * 1000, gps_at(second))
    # the link was down; at 120 s the oldest queued readings arrive first
    for second in range(101, 111):
        feed(track, second * 1000, gps_at(second), received_ms=120_000)
    state = verdict(track, 120_050)
    assert state.state == BEHIND
    assert state.age_s == pytest.approx(10.05)
    # only when the newest reading is recent again may it be LIVE
    feed(track, 119_900, gps_at(119), received_ms=120_000)
    assert verdict(track, 120_100).state == LIVE


# --- Test 5: duplicates and order ---------------------------------------

def test_5_duplicate_deliveries_do_not_count_towards_frozen():
    track = SensorTrack("imu")
    for n in range(0, 200):  # 10 s, every reading delivered three times
        accepted = feed(track, n * 50, imu_at(n))
        assert accepted is True
        assert feed(track, n * 50, imu_at(n), received_ms=n * 50 + 100) is False
        assert feed(track, n * 50, imu_at(n), received_ms=n * 50 + 150) is False
        assert verdict(track, n * 50 + 160).state == LIVE


def test_5_duplicates_do_not_keep_a_silent_sensor_alive():
    track = SensorTrack("gps")
    for second in range(0, 11):
        feed(track, second * 1000, gps_at(second))
    for ms in range(11_000, 20_000, 500):  # the last reading keeps being delivered again
        assert feed(track, 10_000, gps_at(10), received_ms=ms) is False
    assert verdict(track, 20_000).state == SILENT


def test_5_out_of_order_readings_do_not_cause_frozen():
    track = SensorTrack("imu")
    for group in range(0, 100):
        order = [4, 3, 2, 1, 0]  # five readings arrive newest first
        for i in order:
            n = group * 5 + i
            feed(track, n * 50, imu_at(n), received_ms=group * 250 + 300)
        assert verdict(track, group * 250 + 310).state == LIVE


# --- Test 6: ten simulated minutes --------------------------------------

def test_6_ten_minutes_of_normal_simulator_data_never_leaves_live():
    checks = 0
    for now_ms, states, tracks in run_normal(minutes=10):
        for sensor, v in states.items():
            if tracks[sensor].newest_recorded is None:
                continue  # before the first reading, only the start-up grace applies
            checks += 1
            assert v.state == LIVE, f"{sensor} was {v.state} at {now_ms} ms: {v.reason}"
    assert checks > 7000  # the loop really ran
