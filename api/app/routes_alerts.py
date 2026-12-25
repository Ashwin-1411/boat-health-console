"""GET /alerts and POST /alerts/{id}/acknowledge."""

import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query

from . import audit, auth, db
from .errors import ApiError

router = APIRouter()

MAX_ALERTS = 200
MAX_ID = 2**63 - 1      # a bigint. A bigger number would be a database error, not a 404

_COLUMNS = ("id, kind, sensor_id, opened_at, resolved_at, acknowledged_at, "
            "acknowledged_by, details, is_demo")

_WHERE = {
    "open": "WHERE resolved_at IS NULL",
    "past": "WHERE resolved_at IS NOT NULL",
    "all": "",
}


async def fetch_alerts(status: str) -> list[dict]:
    """Newest first. Also used by WS /live. Raises on a database problem."""
    pool = await db.get_pool()
    rows = await pool.fetch(
        f"SELECT {_COLUMNS} FROM alerts {_WHERE[status]} ORDER BY opened_at DESC, id DESC LIMIT $1",
        MAX_ALERTS, timeout=5,
    )
    return [alert_json(row) for row in rows]


@router.get("/alerts")
async def get_alerts(status: Literal["open", "past", "all"] = Query("all"),
                     user: auth.User = Depends(auth.current_user)):
    """Newest first. Alerts marked is_demo are seed data, never real events."""
    try:
        return {"alerts": await fetch_alerts(status)}
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge(alert_id: int = Path(ge=1, le=MAX_ID),
                      user: auth.User = Depends(auth.require_operator("acknowledge"))):
    """Operators only. The alert update and its audit row are ONE transaction:
    both happen or neither does. The name comes from the login, never from the request."""
    when = datetime.now(timezone.utc)
    try:
        pool = await db.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            # "AND acknowledged_at IS NULL" is what makes two clicks at once safe: the second
            # UPDATE waits for the first, then finds nothing to change.
            row = await conn.fetchrow(
                f"UPDATE alerts SET acknowledged_at = $2, acknowledged_by = $3 "
                f"WHERE id = $1 AND acknowledged_at IS NULL RETURNING {_COLUMNS}",
                alert_id, when, user.username)
            if row is None:
                existing = await conn.fetchrow(
                    "SELECT acknowledged_by, acknowledged_at FROM alerts WHERE id = $1", alert_id)
                if existing is None:
                    raise ApiError(404, "unknown_alert", f"There is no alert with id {alert_id}.")
                raise ApiError(
                    409, "already_acknowledged",
                    f"Already acknowledged by {existing['acknowledged_by']} "
                    f"at {existing['acknowledged_at'].isoformat()}.")
            await audit.record(user.username, "acknowledge", str(alert_id), "ok", {"kind": row["kind"]}, conn=conn)
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")
    return {"alert": alert_json(row)}


def alert_json(row) -> dict:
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
