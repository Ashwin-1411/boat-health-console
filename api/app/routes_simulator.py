"""GET and POST /simulator/faults. These pass straight through to the
simulator's control server, which checks the request and answers.

The simulator is reached over the internal network only.
"""

import asyncio
import json
import urllib.error
import urllib.request

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import config
from .errors import ApiError

router = APIRouter()


def _call_simulator(method: str, body: bytes | None) -> tuple[int, bytes]:
    """Blocking call, run in a thread. Plain urllib, so the API needs no extra package."""
    request = urllib.request.Request(
        f"{config.SIMULATOR_URL}/faults",
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as err:  # 4xx and 5xx from the simulator
        return err.code, err.read()


async def _pass_through(method: str, body: bytes | None) -> JSONResponse:
    try:
        status, raw = await asyncio.to_thread(_call_simulator, method, body)
    except OSError:  # connection refused, timeout, DNS
        raise ApiError(503, "simulator_unavailable", "The simulator cannot be reached right now.")
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if payload is None or status >= 500:
        raise ApiError(502, "simulator_error", "The simulator gave an unexpected answer.")
    return JSONResponse(status_code=status, content=payload)


@router.get("/simulator/faults")
async def get_faults():
    # TODO(phase 4): require a login (any role) here.
    return await _pass_through("GET", None)


@router.post("/simulator/faults")
async def post_faults(request: Request):
    # TODO(phase 4): require the operator role here (viewer gets 403, no login gets 401),
    # and write fault start/stop and refused attempts to the audit log.
    # Until then ANYONE who can reach this port can start a fault.
    return await _pass_through("POST", await request.body())
