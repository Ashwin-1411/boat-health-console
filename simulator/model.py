"""Seeded sensor signals.

Every value depends only on (seed, sensor, tick). It never depends on the
wall clock or on what was produced before, so the same seed always gives
the same values, and any tick can be computed on its own.

Tick n of a sensor happens n / rate seconds after the start.
"""

import math
import random
from functools import lru_cache

# Readings per second
RATES_HZ = {"gps": 1, "battery": 1, "imu": 20}

# Fields of each sensor, in the order they are sent
FIELDS = {
    "gps": ("lat", "lon", "speed_mps", "heading_deg"),
    "battery": ("soc_pct", "voltage"),
    "imu": ("ax", "ay", "az", "gx", "gy", "gz"),
}

# --- GPS ---------------------------------------------------------------
# The boat circles slowly: radius about 150 m, 0.01 rad/s, so about 1.5 m/s.
# The radius drifts a little, which makes the turns gentle rather than perfect.
START_LAT = 13.05
START_LON = 80.28
METRES_PER_DEG_LAT = 111_320.0
CIRCLE_RADIUS_M = 150.0
CIRCLE_RATE_RAD_S = 0.01
RADIUS_DRIFT_M = 20.0
RADIUS_DRIFT_RATE_RAD_S = 0.003
GPS_NOISE_M = 0.8  # sigma, on each axis

# --- Battery -----------------------------------------------------------
# Drains 0.2 % per minute times a load factor that wanders between 0.7 and 1.3.
DRAIN_PCT_PER_S = 0.2 / 60
LOAD_SWING = 0.3
LOAD_RATE_RAD_S = 2 * math.pi / 1800  # one wander every 30 minutes
SWAP_AT_PCT = 20.0  # at this level the battery is swapped and soc restarts at 100
VOLTS_EMPTY = 10.8
VOLTS_FULL = 12.6

# --- IMU ---------------------------------------------------------------
IMU_NOISE = 0.02  # sigma, same number for g and deg/s


def _true_position(t: float) -> tuple[float, float]:
    """True (east, north) in metres, relative to the circle centre."""
    radius = CIRCLE_RADIUS_M + RADIUS_DRIFT_M * math.sin(RADIUS_DRIFT_RATE_RAD_S * t)
    angle = CIRCLE_RATE_RAD_S * t
    return radius * math.cos(angle), radius * math.sin(angle)


def _gps(seed: int, tick: int) -> dict:
    t = float(tick)
    east, north = _true_position(t)
    east0, north0 = _true_position(0.0)
    # Velocity from the true track, one second centred on t
    e1, n1 = _true_position(t + 0.5)
    e0, n0 = _true_position(t - 0.5)
    v_east, v_north = e1 - e0, n1 - n0

    rng = random.Random(f"{seed}:gps:{tick}")
    east_m = east - east0 + rng.gauss(0, GPS_NOISE_M)
    north_m = north - north0 + rng.gauss(0, GPS_NOISE_M)
    speed = math.hypot(v_east, v_north) + rng.gauss(0, 0.05)
    heading = math.degrees(math.atan2(v_east, v_north)) + rng.gauss(0, 1.0)

    lat = START_LAT + north_m / METRES_PER_DEG_LAT
    lon = START_LON + east_m / (METRES_PER_DEG_LAT * math.cos(math.radians(START_LAT)))
    return {
        "lat": round(lat, 7),
        "lon": round(lon, 7),
        "speed_mps": round(max(speed, 0.0), 2),
        "heading_deg": round(heading % 360.0, 1),
    }


@lru_cache(maxsize=None)
def _load_phase(seed: int) -> float:
    return random.Random(f"{seed}:battery:phase").uniform(0, 2 * math.pi)


def _battery_drop_pct(seed: int, tick: int) -> float:
    """Total percent drained since the start, ignoring swaps.

    The load factor is 1 + LOAD_SWING * sin(w*t + phase). Its integral is
    written out so any tick can be computed without stepping through the others.
    """
    t = float(tick)
    phase = _load_phase(seed)
    w = LOAD_RATE_RAD_S
    load_integral = t + LOAD_SWING * (math.cos(phase) - math.cos(w * t + phase)) / w
    return DRAIN_PCT_PER_S * load_integral


def battery_cycle(seed: int, tick: int) -> int:
    """0 for the first battery, 1 after the first simulated swap, and so on."""
    return int(_battery_drop_pct(seed, tick) // (100.0 - SWAP_AT_PCT))


def _battery(seed: int, tick: int) -> dict:
    drop = _battery_drop_pct(seed, tick)
    cycle = int(drop // (100.0 - SWAP_AT_PCT))
    soc = round(100.0 - (drop - cycle * (100.0 - SWAP_AT_PCT)), 1)
    # voltage is derived from the rounded soc, so a steady soc means a steady voltage
    volts = VOLTS_EMPTY + (VOLTS_FULL - VOLTS_EMPTY) * soc / 100.0
    return {"soc_pct": soc, "voltage": round(volts, 3)}


@lru_cache(maxsize=None)
def _imu_phases(seed: int) -> tuple[float, ...]:
    rng = random.Random(f"{seed}:imu:phases")
    return tuple(rng.uniform(0, 2 * math.pi) for _ in range(6))


def _imu(seed: int, tick: int) -> dict:
    t = tick / RATES_HZ["imu"]
    p = _imu_phases(seed)
    two_pi = 2 * math.pi
    rng = random.Random(f"{seed}:imu:{tick}")
    # slow wave motion (like a boat on gentle swell) plus noise
    ax = 0.05 * math.sin(two_pi * t / 6 + p[0])
    ay = 0.04 * math.sin(two_pi * t / 8 + p[1])
    az = 1.0 + 0.03 * math.sin(two_pi * t / 5 + p[2])
    gx = 3.0 * math.sin(two_pi * t / 7 + p[3])
    gy = 2.0 * math.sin(two_pi * t / 9 + p[4])
    gz = 1.0 * math.sin(two_pi * t / 11 + p[5])
    return {
        "ax": round(ax + rng.gauss(0, IMU_NOISE), 3),
        "ay": round(ay + rng.gauss(0, IMU_NOISE), 3),
        "az": round(az + rng.gauss(0, IMU_NOISE), 3),
        "gx": round(gx + rng.gauss(0, IMU_NOISE), 3),
        "gy": round(gy + rng.gauss(0, IMU_NOISE), 3),
        "gz": round(gz + rng.gauss(0, IMU_NOISE), 3),
    }


_MAKERS = {"gps": _gps, "battery": _battery, "imu": _imu}


def values(seed: int, sensor: str, tick: int) -> dict:
    """The values of one reading. Pure: same inputs, same output."""
    return _MAKERS[sensor](seed, tick)
