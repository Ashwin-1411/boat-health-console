"""Boat health console API."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import db, routes_ingest, routes_simulator
from .errors import install_error_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await db.close_pool()


app = FastAPI(title="Boat health console", lifespan=lifespan)
install_error_handlers(app)
app.include_router(routes_ingest.router)
app.include_router(routes_simulator.router)


@app.get("/health")
async def health():
    """Public. 200 when the database answers, 503 when it does not."""
    if await db.check():
        return {"status": "ok", "database": "ok"}
    return JSONResponse(
        status_code=503, content={"status": "degraded", "database": "down"}
    )
