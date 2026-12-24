import hashlib
import os
import subprocess
import sys
from pathlib import Path

import model

SIM_DIR = Path(__file__).resolve().parent.parent
SENSORS = ("gps", "battery", "imu")


def snapshot(seed: int, ticks: int = 1500) -> list:
    return [(s, t, model.values(seed, s, t)) for s in SENSORS for t in range(ticks)]


def test_same_seed_gives_identical_values():
    assert snapshot(42) == snapshot(42)


def test_same_seed_gives_identical_values_in_separate_processes():
    # Two fresh Python processes with different hash randomisation must agree.
    code = (
        "import hashlib, model;"
        "d = [(s, t, model.values(42, s, t)) for s in ('gps','battery','imu') for t in range(1500)];"
        "print(hashlib.sha256(repr(d).encode()).hexdigest())"
    )
    digests = []
    for hash_seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=SIM_DIR, env=env,
            capture_output=True, text=True, check=True,
        )
        digests.append(out.stdout.strip())
    here = hashlib.sha256(repr(snapshot(42)).encode()).hexdigest()
    assert digests[0] == digests[1] == here


def test_different_seed_gives_different_values():
    assert snapshot(42, 50) != snapshot(43, 50)


def test_a_tick_does_not_depend_on_what_was_computed_before():
    alone = model.values(42, "gps", 700)
    for t in range(0, 900, 7):
        model.values(42, "gps", t)
    assert model.values(42, "gps", 700) == alone


def test_fields_match_the_spec():
    for sensor in SENSORS:
        assert tuple(model.values(42, sensor, 5)) == model.FIELDS[sensor]


def test_resolutions():
    for t in range(300):
        gps = model.values(42, "gps", t)
        assert round(gps["lat"], 7) == gps["lat"] and round(gps["lon"], 7) == gps["lon"]
        assert round(model.values(42, "battery", t)["soc_pct"], 1) == model.values(42, "battery", t)["soc_pct"]
        imu = model.values(42, "imu", t)
        assert all(round(v, 3) == v for v in imu.values())


def test_gps_moves_at_about_1_5_m_per_s():
    speeds = [model.values(42, "gps", t)["speed_mps"] for t in range(600)]
    assert 1.3 < sum(speeds) / len(speeds) < 1.7


def test_battery_drain_is_about_0_2_pct_per_minute():
    drop_per_hour = model.values(42, "battery", 0)["soc_pct"] - model.values(42, "battery", 3600)["soc_pct"]
    assert 0.7 * 12 < drop_per_hour < 1.3 * 12


def test_battery_reading_normally_stays_the_same_for_23_to_43_seconds():
    soc = [model.values(42, "battery", t)["soc_pct"] for t in range(0, 7200)]
    runs, length = [], 1
    for a, b in zip(soc, soc[1:]):
        if a == b:
            length += 1
        else:
            runs.append(length)
            length = 1
    runs = runs[1:]  # the first run starts part-way through an interval
    assert 20 <= min(runs) and max(runs) <= 46


def test_battery_swap_restarts_at_100():
    swap_tick = next(t for t in range(20000, 30000) if model.battery_cycle(42, t) == 1)
    before = model.values(42, "battery", swap_tick - 1)["soc_pct"]
    after = model.values(42, "battery", swap_tick)["soc_pct"]
    assert 20 <= before < 21 and 99 < after <= 100


def test_imu_never_repeats_twenty_samples_in_a_row():
    rows = [tuple(model.values(42, "imu", t).values()) for t in range(2000)]
    assert all(rows[i] != rows[i + 1] for i in range(len(rows) - 1))
