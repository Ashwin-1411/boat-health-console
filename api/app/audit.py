"""Writing to the append-only audit log.

The table itself rejects UPDATE, DELETE and TRUNCATE (see 001_schema.sql),
so a bug here, or in any other code, cannot rewrite history.
"""

import json

from . import db

MAX_FIELD = 64   # actor and target come partly from the client, so keep them short


def _clip(text: str | None) -> str | None:
    return None if text is None else text[:MAX_FIELD]


async def record(actor: str, action: str, target: str | None, outcome: str,
                 details: dict | None = None, conn=None) -> None:
    """Add one row. Pass conn to write inside the caller's transaction."""
    args = (_clip(actor), action, _clip(target), outcome, json.dumps(details or {}))
    sql = "INSERT INTO audit_log (actor, action, target, outcome, details) VALUES ($1, $2, $3, $4, $5::jsonb)"
    if conn is not None:
        await conn.execute(sql, *args)
    else:
        pool = await db.get_pool()
        await pool.execute(sql, *args, timeout=5)
