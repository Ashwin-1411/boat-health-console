"""POST /ingest: the boat sends batches of readings here."""

import asyncio
import hmac
import json
import time
from datetime import datetime, timezone

import asyncpg
from fastapi import APIRouter, Header, Request

from . import config, db, ingest
from .errors import ApiError

router = APIRouter()

# Errors that mean "the database is not reachable", not "the data is wrong".
_DB_DOWN = (
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    OSError,
    asyncio.TimeoutError,
)


def _check_device_key(sent: str | None) -> None:
    ok = sent is not None and hmac.compare_digest(
        sent.encode("utf-8"), config.DEVICE_KEY.encode("utf-8")
    )
    if not ok:
        raise ApiError(401, "invalid_device_key", "Send the device key in the X-Device-Key header.")


@router.post("/ingest")
async def post_ingest(request: Request, x_device_key: str | None = Header(default=None)):
    _check_device_key(x_device_key)
    # The API clock, set on arrival. Both faces of it: wall time for received_at,
    # and monotonic time for measuring how long since we last heard from a sensor.
    received_at = datetime.now(timezone.utc)
    received_mono = time.monotonic()

    try:
        body = json.loads(await request.body())
    except ValueError:
        raise ApiError(400, "invalid_json", "The request body is not valid JSON.")

    readings, problems = ingest.validate_batch(body, received_at)
    if problems:
        shown = problems[: ingest.MAX_REPORTED_PROBLEMS]
        raise ApiError(
            422,
            "validation_error",
            f"Batch rejected, nothing was stored. Found {len(problems)} problem(s).",
            shown,
        )

    try:
        pool = await db.get_pool()
        new_keys = await ingest.store(pool, readings, received_at)
    except _DB_DOWN:
        # 503 tells the simulator to keep its queue and try again
        raise ApiError(503, "database_unavailable", "The database is not available. Keep the readings and retry.")

    # Only readings that were really new reach the health state. A duplicate
    # delivery changes nothing there.
    new_readings = [r for r in readings if (r[0], r[1]) in new_keys]
    request.app.state.monitor.on_readings(new_readings, received_at, received_mono)

    return {"received": len(readings), "stored": len(new_keys), "duplicates": len(readings) - len(new_keys)}
