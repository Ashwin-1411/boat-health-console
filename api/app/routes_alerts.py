"""GET /alerts."""

import json
from typing import Literal

from fastapi import APIRouter, Query

from . import db
from .errors import ApiError

router = APIRouter()

MAX_ALERTS = 200

_WHERE = {
    "open": "WHERE resolved_at IS NULL",
    "past": "WHERE resolved_at IS NOT NULL",
    "all": "",
}


@router.get("/alerts")
async def get_alerts(status: Literal["open", "past", "all"] = Query("all")):
    """Newest first. Alerts marked is_demo are seed data, never real events."""
    # TODO(phase 4): require a login (any role) here.
    try:
        pool = await db.get_pool()
        rows = await pool.fetch(
            "SELECT id, kind, sensor_id, opened_at, resolved_at, acknowledged_at, "
            f"acknowledged_by, details, is_demo FROM alerts {_WHERE[status]} "
            "ORDER BY opened_at DESC, id DESC LIMIT $1",
            MAX_ALERTS, timeout=5,
        )
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")

    return {"alerts": [_alert(row) for row in rows]}


def _alert(row) -> dict:
    def when(value):
        return value.isoformat() if value else None

    return {
        "id": row["id"],
        "kind": row["kind"],
        "sensor": row["sensor_id"],            # null for stale_burst, which is about the whole boat
        "status": "open" if row["resolved_at"] is None else "resolved",
        "opened_at": when(row["opened_at"]),
        "resolved_at": when(row["resolved_at"]),
        "acknowledged_at": when(row["acknowledged_at"]),
        "acknowledged_by": row["acknowledged_by"],
        "details": json.loads(row["details"]),
        "is_demo": row["is_demo"],
    }
