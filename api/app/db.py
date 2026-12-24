"""Database connection pool. Plain asyncpg, no ORM."""

import asyncpg

from . import config

import asyncio

# Errors that mean "the database is not reachable", as opposed to "the data is wrong".
DB_DOWN = (
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    OSError,
    asyncio.TimeoutError,
)

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    """Return the pool, creating it on first use.

    The pool is created lazily so the API can start, and report the
    problem on /health, even when the database is not reachable yet.
    """
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            config.DATABASE_URL, min_size=1, max_size=5, timeout=2
        )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def check() -> bool:
    """True if the database answers a trivial query."""
    try:
        pool = await get_pool()
        await pool.fetchval("SELECT 1", timeout=2)
        return True
    except Exception:
        return False
