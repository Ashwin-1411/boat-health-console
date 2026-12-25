"""GET and POST /simulator/faults. These pass straight through to the
simulator's control server, which checks the request and answers.

Reading needs a login. Changing needs the operator role, and every change
(and every refusal, see auth.require_operator) goes in the audit log.
The simulator is reached over the internal network only.
"""

import asyncio
import json
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from . import audit, auth, config
from .errors import ApiError

router = APIRouter()


def _call_simulator(method: str, body: bytes | None, timeout: float = 3) -> tuple[int, bytes]:
    """Blocking call, run in a thread. Plain urllib, so the API needs no extra package."""
    request = urllib.request.Request(
        f"{config.SIMULATOR_URL}/faults",
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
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


async def fetch_faults(timeout: float = 0.5) -> dict | None:
    """Which faults are on, for WS /live. None means "cannot tell", never "none"."""
    try:
        status, raw = await asyncio.to_thread(_call_simulator, "GET", None, timeout)
        return json.loads(raw) if status == 200 else None
    except (OSError, ValueError):
        return None


def _describe(body: bytes) -> tuple[str, str | None]:
    """(audit action, audit target) for a fault request, without trusting its shape."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return "fault", None
    if not isinstance(data, dict):
        return "fault", None
    fault, action, sensor = data.get("fault"), data.get("action"), data.get("sensor")
    name = f"fault_{action}" if action in ("start", "stop") else "fault"
    target = fault if isinstance(fault, str) else None
    if target and isinstance(sensor, str):
        target = f"{target}:{sensor}"
    return name, target


@router.get("/simulator/faults")
async def get_faults(user: auth.User = Depends(auth.current_user)):
    return await _pass_through("GET", None)


@router.post("/simulator/faults")
async def post_faults(request: Request, user: auth.User = Depends(auth.require_operator("fault"))):
    body = await request.body()
    action, target = _describe(body)
    try:
        response = await _pass_through("POST", body)
    except ApiError as err:
        await audit.record(user.username, action, target, "failed", {"error": err.code})
        raise
    outcome = "ok" if response.status_code < 300 else "rejected"
    await audit.record(user.username, action, target, outcome, {"status": response.status_code})
    return response
