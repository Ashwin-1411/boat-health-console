"""Boat health console API. Phase 1: only GET /health."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import db


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await db.close_pool()


app = FastAPI(title="Boat health console", lifespan=lifespan)


@app.get("/health")
async def health():
    """Public. 200 when the database answers, 503 when it does not."""
    if await db.check():
        return {"status": "ok", "database": "ok"}
    return JSONResponse(
        status_code=503, content={"status": "degraded", "database": "down"}
    )
