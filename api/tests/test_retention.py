"""Retention: old readings go, new ones stay, and an error never stops the loop."""

import asyncio
import logging

import asyncpg
import pytest

from app import retention


def test_old_readings_are_deleted_and_new_ones_stay(database_url):
    async def go():
        conn = await asyncpg.connect(database_url)
        try:
            await conn.execute("DELETE FROM readings WHERE seq BETWEEN 9001 AND 9004")
            await conn.execute(
                "INSERT INTO readings (sensor_id, recorded_at, received_at, seq, \"values\") VALUES "
                "('battery', now() - interval '30 hours', now() - interval '30 hours', 9001, '{}'),"
                "('battery', now() - interval '25 hours', now() - interval '25 hours', 9002, '{}'),"
                "('battery', now() - interval '23 hours', now() - interval '23 hours', 9003, '{}'),"
                "('battery', now() - interval '1 minute', now() - interval '1 minute', 9004, '{}')")
            deleted = await retention.delete_old(conn, 24)
            left = [r["seq"] for r in await conn.fetch("SELECT seq FROM readings WHERE seq BETWEEN 9001 AND 9004 ORDER BY seq")]
            await conn.execute("DELETE FROM readings WHERE seq BETWEEN 9001 AND 9004")
            return deleted, left
        finally:
            await conn.close()

    deleted, left = asyncio.run(go())
    assert deleted == 2
    assert left == [9003, 9004]


def test_it_goes_by_received_at_not_recorded_at(database_url):
    """A late burst has an old recorded_at but was only just received. It must stay."""
    async def go():
        conn = await asyncpg.connect(database_url)
        try:
            await conn.execute("DELETE FROM readings WHERE seq BETWEEN 9001 AND 9004")
            await conn.execute(
                "INSERT INTO readings (sensor_id, recorded_at, received_at, seq, \"values\") VALUES "
                "('battery', now() - interval '40 hours', now(), 9001, '{}')")
            deleted = await retention.delete_old(conn, 24)
            await conn.execute("DELETE FROM readings WHERE seq BETWEEN 9001 AND 9004")
            return deleted
        finally:
            await conn.close()

    assert asyncio.run(go()) == 0


def test_an_error_is_logged_and_retried_and_the_loop_keeps_going(monkeypatch, caplog):
    calls = []

    async def flaky(pool, hours):
        calls.append(hours)
        if len(calls) < 3:
            raise ConnectionError("database down")
        return 0

    async def pool():
        return object()

    monkeypatch.setattr(retention, "delete_old", flaky)

    async def go():
        task = asyncio.create_task(retention.run(every_seconds=0.01, get_pool=pool, hours=24))
        await asyncio.sleep(0.2)
        assert not task.done(), "the loop stopped"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.ERROR, logger="retention"):
        asyncio.run(go())
    assert len(calls) >= 3            # it failed twice and carried on
    assert sum("could not delete" in r.getMessage() for r in caplog.records) == 2


def test_a_pool_that_cannot_be_made_is_also_just_retried(monkeypatch):
    attempts = []

    async def no_pool():
        attempts.append(1)
        raise OSError("db unreachable")

    async def go():
        task = asyncio.create_task(retention.run(every_seconds=0.01, get_pool=no_pool, hours=24))
        await asyncio.sleep(0.1)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert len(attempts) >= 3
