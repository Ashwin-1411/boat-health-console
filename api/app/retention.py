"""Retention: delete readings that were received more than RETENTION_HOURS ago."""

import asyncio
import logging

from . import config, db

log = logging.getLogger("retention")

EVERY_SECONDS = 600  # every 10 minutes


async def delete_old(pool, hours: int) -> int:
    """Delete readings with received_at older than `hours`. Returns how many went."""
    answer = await pool.execute(
        "DELETE FROM readings WHERE received_at < now() - make_interval(hours => $1)", hours)
    return int(answer.split()[-1])          # asyncpg answers "DELETE 42"


async def run(every_seconds: float = EVERY_SECONDS, get_pool=db.get_pool, hours: int | None = None):
    """Forever: delete, wait, repeat. An error is logged and tried again next time, never fatal.
    (Cancelling the task still stops it: CancelledError is not an Exception.)"""
    while True:
        try:
            deleted = await delete_old(await get_pool(), config.RETENTION_HOURS if hours is None else hours)
            if deleted:
                log.info("retention: deleted %d readings older than %s h", deleted,
                         config.RETENTION_HOURS if hours is None else hours)
        except Exception:
            log.exception("retention: could not delete old readings, will try again in %s s", every_seconds)
        await asyncio.sleep(every_seconds)
