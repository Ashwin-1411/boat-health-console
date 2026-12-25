"""GET /audit: operators only."""

import json

from fastapi import APIRouter, Depends, Query

from . import auth, db
from .errors import ApiError

router = APIRouter()


@router.get("/audit")
async def get_audit(limit: int = Query(100, ge=1, le=500),
                    user: auth.User = Depends(auth.require_operator("audit_read"))):
    """Newest first."""
    try:
        pool = await db.get_pool()
        rows = await pool.fetch(
            "SELECT id, at, actor, action, target, outcome, details FROM audit_log ORDER BY id DESC LIMIT $1",
            limit, timeout=5)
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")
    return {"entries": [
        {"id": r["id"], "at": r["at"].isoformat(), "actor": r["actor"], "action": r["action"],
         "target": r["target"], "outcome": r["outcome"], "details": json.loads(r["details"])}
        for r in rows
    ]}
