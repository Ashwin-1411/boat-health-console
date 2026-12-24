"""GET /sensors and GET /sensors/{id}/history."""

import json
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query, Request

from . import alerts, db, health
from .errors import ApiError

router = APIRouter()

MAX_HISTORY_S = 600
IMU_BUCKETS = 300  # the imu chart gets at most this many min/max buckets


@router.get("/sensors")
async def get_sensors(request: Request):
    # TODO(phase 4): require a login (any role) here.
    now_wall = datetime.now(timezone.utc)
    sensors = request.app.state.monitor.sensor_snapshot(time.monotonic(), now_wall)
    return {"server_time": now_wall.isoformat(), "sensors": sensors}


@router.get("/sensors/{sensor_id}/history")
async def get_history(sensor_id: str, seconds: int = Query(60, ge=1, le=MAX_HISTORY_S)):
    """The last `seconds` of one sensor, by recorded_at. Each point says whether it arrived late.

    gps and battery: every reading. imu (20 a second): min and max per bucket.
    A gap in the data is a gap in the list: the chart must not join across it.
    """
    # TODO(phase 4): require a login (any role) here.
    if sensor_id not in health.SENSORS:
        raise ApiError(404, "unknown_sensor", f"There is no sensor called {sensor_id!r}. Use one of: {', '.join(health.SENSORS)}.")

    now = datetime.now(timezone.utc)
    start = now - timedelta(seconds=seconds)
    late = timedelta(seconds=alerts.LATE_S)
    try:
        pool = await db.get_pool()
        if sensor_id == "imu":
            bucket_s = seconds / IMU_BUCKETS
            points = await _imu_buckets(pool, start, bucket_s, late)
        else:
            bucket_s = None
            points = await _raw_points(pool, sensor_id, start, late)
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")

    return {
        "sensor": sensor_id,
        "seconds": seconds,
        "from": start.isoformat(),
        "to": now.isoformat(),
        "late_over_s": alerts.LATE_S,
        "bucket_s": bucket_s,
        "points": points,
    }


async def _raw_points(pool, sensor_id, start, late):
    rows = await pool.fetch(
        'SELECT recorded_at, received_at, "values" FROM readings '
        "WHERE sensor_id = $1 AND recorded_at >= $2 ORDER BY recorded_at",
        sensor_id, start, timeout=5,
    )
    return [
        {
            "t": row["recorded_at"].isoformat(),
            "values": json.loads(row["values"]),
            "late": row["received_at"] - row["recorded_at"] > late,
        }
        for row in rows
    ]


async def _imu_buckets(pool, start, bucket_s, late):
    fields = health.COMPARE_FIELDS["imu"]  # fixed names from our own table, never from the client
    columns = ", ".join(
        f"min((\"values\"->>'{f}')::float8) AS {f}_min, max((\"values\"->>'{f}')::float8) AS {f}_max"
        for f in fields
    )
    rows = await pool.fetch(
        f"""
        SELECT floor(extract(epoch FROM (recorded_at - $1))::float8 / $2::float8)::int AS bucket,
               min(recorded_at) AS t, count(*) AS n,
               bool_or(received_at - recorded_at > $3) AS late,
               {columns}
        FROM readings
        WHERE sensor_id = 'imu' AND recorded_at >= $1
        GROUP BY bucket ORDER BY bucket
        """,
        start, bucket_s, late, timeout=5,
    )
    return [
        {
            "t": row["t"].isoformat(),
            "n": row["n"],
            "late": row["late"],
            "min": {f: row[f"{f}_min"] for f in fields},
            "max": {f: row[f"{f}_max"] for f in fields},
        }
        for row in rows
    ]
