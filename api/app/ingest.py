"""Checking and storing incoming readings.

validate_batch is pure: no database, no clock. The time is passed in.
"""

import json
import math
from datetime import datetime, timedelta, timezone

MAX_BATCH = 500
MAX_FUTURE = timedelta(seconds=5)  # a sensor clock may be a little ahead, not more
MAX_REPORTED_PROBLEMS = 20

# Allowed fields and (min, max) for each sensor. Anything else is rejected.
LIMITS = {
    "gps": {
        "lat": (-90, 90),
        "lon": (-180, 180),
        "speed_mps": (0, 100),
        "heading_deg": (0, 360),
    },
    "battery": {
        "soc_pct": (0, 100),
        "voltage": (0, 30),
    },
    "imu": {
        "ax": (-16, 16), "ay": (-16, 16), "az": (-16, 16),          # g
        "gx": (-2000, 2000), "gy": (-2000, 2000), "gz": (-2000, 2000),  # deg/s
    },
}

READING_KEYS = {"sensor", "recorded_at", "seq", "values"}


def _problem(index, field, message):
    return {"index": index, "field": field, "message": message}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_values(index, sensor, values, problems):
    limits = LIMITS[sensor]
    if not isinstance(values, dict):
        problems.append(_problem(index, "values", "must be an object"))
        return
    for name in limits:
        if name not in values:
            problems.append(_problem(index, f"values.{name}", "is missing"))
    for name, value in values.items():
        field = f"values.{name}"
        if name not in limits:
            problems.append(_problem(index, field, f"is not a field of {sensor}"))
        elif not _is_number(value):
            problems.append(_problem(index, field, "must be a number"))
        elif not math.isfinite(value):
            problems.append(_problem(index, field, "must be a finite number (no NaN or Infinity)"))
        else:
            low, high = limits[name]
            if not low <= value <= high:
                problems.append(_problem(index, field, f"must be between {low} and {high}"))


def _parse_time(index, text, now, problems):
    if not isinstance(text, str):
        problems.append(_problem(index, "recorded_at", "must be a string like 2026-12-25T10:00:00.250Z"))
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        problems.append(_problem(index, "recorded_at", "is not a valid ISO 8601 time"))
        return None
    if when.tzinfo is None or when.utcoffset() is None:
        problems.append(_problem(index, "recorded_at", "must include a time zone, for example Z or +00:00"))
        return None
    when = when.astimezone(timezone.utc)
    if when > now + MAX_FUTURE:
        problems.append(_problem(index, "recorded_at", "is more than 5 seconds in the future"))
        return None
    return when


def validate_batch(body, now: datetime):
    """Return (readings, problems). Any problem means the whole batch is rejected.

    readings is a list of (sensor, recorded_at, seq, values).
    """
    problems = []

    if not isinstance(body, dict) or set(body) != {"readings"}:
        return [], [_problem(None, "body", 'must be an object with one key, "readings"')]
    items = body["readings"]
    if not isinstance(items, list):
        return [], [_problem(None, "readings", "must be a list")]
    if not 1 <= len(items) <= MAX_BATCH:
        return [], [_problem(None, "readings", f"must hold 1 to {MAX_BATCH} readings, got {len(items)}")]

    readings = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            problems.append(_problem(index, "reading", "must be an object"))
            continue
        for key in sorted(READING_KEYS - set(item)):
            problems.append(_problem(index, key, "is missing"))
        for key in sorted(set(item) - READING_KEYS):
            problems.append(_problem(index, key, "is not allowed"))

        sensor = item.get("sensor")
        if "sensor" in item and sensor not in LIMITS:
            problems.append(_problem(index, "sensor", f"must be one of {', '.join(LIMITS)}"))
            sensor = None

        seq = item.get("seq")
        if "seq" in item and (not isinstance(seq, int) or isinstance(seq, bool) or seq < 0):
            problems.append(_problem(index, "seq", "must be a whole number, 0 or more"))

        recorded_at = None
        if "recorded_at" in item:
            recorded_at = _parse_time(index, item["recorded_at"], now, problems)

        if "values" in item and sensor is not None:
            _check_values(index, sensor, item["values"], problems)

        if not problems:
            readings.append((sensor, recorded_at, seq, item["values"]))

    return ([], problems) if problems else (readings, [])


async def store(pool, readings, received_at: datetime) -> set:
    """Insert the readings. Returns the (sensor, recorded_at) of the ones that were new.

    ON CONFLICT DO NOTHING makes a retried batch safe: the same
    (sensor, recorded_at) is never stored twice.
    """
    sensors = [r[0] for r in readings]
    times = [r[1] for r in readings]
    seqs = [r[2] for r in readings]
    values = [json.dumps(r[3]) for r in readings]
    rows = await pool.fetch(
        """
        INSERT INTO readings (sensor_id, recorded_at, received_at, seq, "values")
        SELECT t.sensor, t.recorded_at, $5, t.seq, t.vals::jsonb
        FROM unnest($1::text[], $2::timestamptz[], $3::bigint[], $4::text[])
             AS t(sensor, recorded_at, seq, vals)
        ON CONFLICT (sensor_id, recorded_at) DO NOTHING
        RETURNING sensor_id, recorded_at
        """,
        sensors, times, seqs, values, received_at,
        timeout=5,
    )
    return {(row["sensor_id"], row["recorded_at"]) for row in rows}
