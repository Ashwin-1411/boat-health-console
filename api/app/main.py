"""Boat health console API."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import db, limits, live, retention, routes_alerts, routes_audit, routes_auth, routes_ingest, routes_sensors, routes_simulator
from .errors import install_error_handlers
from .monitor import Monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")


@asynccontextmanager
async def lifespan(app: FastAPI):
    monitor = Monitor()
    app.state.monitor = monitor
    app.state.hub = live.Hub(monitor)
    tasks = [asyncio.create_task(monitor.run()), asyncio.create_task(app.state.hub.run()),
             asyncio.create_task(retention.run())]
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await db.close_pool()


# The built-in /docs and /redoc pages load their scripts from a CDN, which would break the
# "nothing is loaded from outside" rule. They are switched off, with the schema they read.
app = FastAPI(title="Boat health console", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
install_error_handlers(app)
app.add_middleware(limits.BodyLimit)
app.include_router(routes_auth.router)
app.include_router(routes_audit.router)
app.include_router(routes_ingest.router)
app.include_router(routes_simulator.router)
app.include_router(routes_sensors.router)
app.include_router(routes_alerts.router)
app.include_router(live.router)


@app.get("/health")
async def health():
    """Public. 200 when the database answers, 503 when it does not."""
    if await db.check():
        return {"status": "ok", "database": "ok"}
    return JSONResponse(
        status_code=503, content={"status": "degraded", "database": "down"}
    )
