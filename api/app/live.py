"""WS /live: the whole state of the boat, four times a second.

One task (the Hub) builds ONE snapshot every 250 ms and hands it to every
connected client. Each client has a one-slot buffer: the newest snapshot
overwrites the one before. A slow client therefore skips snapshots; it never
builds a queue, and it never slows the others or the health checks.

A snapshot is sent even when nothing changed, so a page that stops getting
them knows the connection is broken ("silence means broken").
Raw IMU readings are never sent: only the latest value per sensor.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket

from . import auth, db, routes_alerts, routes_simulator
from .auth import origin_allowed          # noqa: F401  (also the rule used here)
from .errors import ApiError

log = logging.getLogger("live")
router = APIRouter()

SNAPSHOT_EVERY_S = 0.25      # four a second
SESSION_RECHECK_S = 1.0      # how soon after logout the socket is closed
SIDE_QUERY_TIMEOUT_S = 0.2   # alerts and faults must never hold up a snapshot
MAX_CLIENTS = 20

CLOSE_POLICY = 1008          # not allowed
CLOSE_TRY_LATER = 1013


class OneSlot:
    """Holds at most one message. put() replaces what is there."""

    def __init__(self):
        self._value = None
        self._ready = asyncio.Event()
        self.skipped = 0      # snapshots that were replaced before this client took them

    def put(self, value) -> None:
        if self._value is not None:
            self.skipped += 1
        self._value = value
        self._ready.set()

    def take(self):
        value, self._value = self._value, None
        return value

    async def wait(self) -> None:
        await self._ready.wait()
        self._ready.clear()


class Hub:
    def __init__(self, monitor):
        self.monitor = monitor
        self.slots: set[OneSlot] = set()

    async def _open_alerts(self):
        """The open alerts, or None if they cannot be read (the page then says so)."""
        try:
            return await asyncio.wait_for(routes_alerts.fetch_alerts("open"), SIDE_QUERY_TIMEOUT_S)
        except (asyncio.TimeoutError, *db.DB_DOWN):
            return None

    async def build(self) -> str:
        now_wall = datetime.now(timezone.utc)
        alerts, faults = await asyncio.gather(
            self._open_alerts(), routes_simulator.fetch_faults(SIDE_QUERY_TIMEOUT_S))
        return json.dumps({
            "server_time": now_wall.isoformat(),
            "sensors": self.monitor.sensor_snapshot(time.monotonic(), now_wall),
            "alerts": alerts,        # open alerts; null = could not be read
            "faults": faults,        # null = the simulator could not be asked
        })

    async def run(self) -> None:
        """Fixed rate, like the check loop, so it does not drift."""
        next_at = time.monotonic()
        while True:
            try:
                if self.slots:
                    snapshot = await self.build()
                    for slot in self.slots:
                        slot.put(snapshot)
            except Exception:
                log.exception("could not build a snapshot")
            next_at += SNAPSHOT_EVERY_S
            delay = next_at - time.monotonic()
            if delay < 0:
                next_at, delay = time.monotonic(), 0
            await asyncio.sleep(delay)


@router.websocket("/live")
async def live(ws: WebSocket):
    hub: Hub = ws.app.state.hub

    # Checked before accepting, so a refused client gets a plain HTTP 403.
    if not origin_allowed(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=CLOSE_POLICY)
        return
    try:
        user = await auth.authenticate(ws.headers, ws.cookies)
    except ApiError:                       # database down
        await ws.close(code=CLOSE_TRY_LATER)
        return
    if user is None:
        await ws.close(code=CLOSE_POLICY)
        return
    if len(hub.slots) >= MAX_CLIENTS:
        await ws.close(code=CLOSE_TRY_LATER)
        return

    await ws.accept()
    slot = OneSlot()
    hub.slots.add(slot)
    try:
        slot.put(await hub.build())        # the first snapshot at once, not after 250 ms
        sender = asyncio.create_task(_send_loop(ws, slot, user))
        receiver = asyncio.create_task(_ignore_incoming(ws))
        done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        hub.slots.discard(slot)
        try:
            await ws.close()
        except RuntimeError:               # already closed
            pass


async def _send_loop(ws: WebSocket, slot: OneSlot, user: auth.User) -> None:
    last_check = time.monotonic()
    while True:
        await slot.wait()
        await ws.send_text(slot.take())
        if user.token_hash and time.monotonic() - last_check >= SESSION_RECHECK_S:
            last_check = time.monotonic()
            if not await auth.session_is_alive(user.token_hash):
                await ws.close(code=CLOSE_POLICY, reason="session ended")
                return


async def _ignore_incoming(ws: WebSocket) -> None:
    """The page never needs to send anything. Read and drop, so a disconnect is noticed."""
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
