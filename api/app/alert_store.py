"""Alert rows in PostgreSQL. The Monitor talks to this; tests use a fake with the same methods."""

import json
from datetime import datetime

import asyncpg

from . import db


class PgAlertStore:
    async def load_open(self) -> dict:
        """Alerts still open in the database, as {(kind, sensor): id}. Used after a restart."""
        pool = await db.get_pool()
        rows = await pool.fetch("SELECT id, kind, sensor_id FROM alerts WHERE resolved_at IS NULL")
        return {(row["kind"], row["sensor_id"]): row["id"] for row in rows}

    async def open(self, key, opened_at: datetime, details: dict) -> int:
        kind, sensor = key
        pool = await db.get_pool()
        try:
            return await pool.fetchval(
                "INSERT INTO alerts (kind, sensor_id, opened_at, details) "
                "VALUES ($1, $2, $3, $4::jsonb) RETURNING id",
                kind, sensor, opened_at, json.dumps(details),
            )
        except asyncpg.UniqueViolationError:
            # The database allows one open alert per (kind, sensor) and it already has one
            # (for example the API lost track of it). Use that one.
            return await pool.fetchval(
                "SELECT id FROM alerts WHERE kind = $1 AND sensor_id IS NOT DISTINCT FROM $2 "
                "AND resolved_at IS NULL",
                kind, sensor,
            )

    async def update_details(self, alert_id: int, details: dict) -> None:
        pool = await db.get_pool()
        await pool.execute("UPDATE alerts SET details = $2::jsonb WHERE id = $1", alert_id, json.dumps(details))

    async def resolve(self, alert_id: int, resolved_at: datetime, details: dict | None = None) -> None:
        pool = await db.get_pool()
        await pool.execute(
            "UPDATE alerts SET resolved_at = $2, details = COALESCE($3::jsonb, details) "
            "WHERE id = $1 AND resolved_at IS NULL",
            alert_id, resolved_at, json.dumps(details) if details is not None else None,
        )
