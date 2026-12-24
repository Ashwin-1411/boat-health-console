"""POST /ingest: the boat sends batches of readings here."""

import asyncio
import hmac
import json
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
    received_at = datetime.now(timezone.utc)  # the API clock, set on arrival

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
        stored = await ingest.store(pool, readings, received_at)
    except _DB_DOWN:
        # 503 tells the simulator to keep its queue and try again
        raise ApiError(503, "database_unavailable", "The database is not available. Keep the readings and retry.")

    return {"received": len(readings), "stored": stored, "duplicates": len(readings) - stored}
