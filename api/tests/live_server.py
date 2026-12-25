"""Helpers for the tests that run against the real API and a real PostgreSQL.

The API is started as a separate uvicorn process, exactly as in the image,
and the tests talk to it over HTTP and WebSocket. The database is the
throwaway test database (TEST_DATABASE_URL), never the demo one.
"""

import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import asyncpg

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
DEVICE_KEY = "test-device-key"


def test_database_url() -> str | None:
    """The test database, or None when it is not configured.

    Refuses anything whose name does not end in _test, so these tests
    can never run against the demo database.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if url is None:
        return None
    name = urlparse(url).path.lstrip("/")
    if not name.endswith("_test"):
        raise RuntimeError(f"Refusing to run tests on database {name!r}: the name must end in _test")
    return url


def start_api(database_url: str) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({
        "DATABASE_URL": database_url,
        "DEVICE_KEY": DEVICE_KEY,
        "SIMULATOR_URL": "http://127.0.0.1:9",   # nothing listens: the simulator is "down"
    })
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(PORT), "--workers", "1", "--ws-max-size", "4096", "--log-level", "warning"],
        env=env,
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            if request("GET", "/health")[0] == 200:
                return process
        except OSError:
            pass
        if process.poll() is not None:
            raise RuntimeError("the API exited while starting")
        time.sleep(0.2)
    process.kill()
    raise RuntimeError("the API did not become healthy in 30 s")


def request(method: str, path: str, body=None, headers=None, raw: bytes | None = None):
    """Returns (status, json_or_None, response_headers). 4xx and 5xx are returned, not raised."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    all_headers = {"Content-Type": "application/json"}
    all_headers.update(headers or {})
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=all_headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            status, payload, resp_headers = response.status, response.read(), response.headers
    except urllib.error.HTTPError as err:
        status, payload, resp_headers = err.code, err.read(), err.headers
    try:
        parsed = json.loads(payload) if payload else None
    except ValueError:
        parsed = None
    return status, parsed, resp_headers


def basic(username: str, password: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()}


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(username: str, password: str) -> str:
    status, body, _ = request("POST", "/auth/login", {"username": username, "password": password})
    assert status == 200, (status, body)
    return body["token"]


def sql(database_url: str, query: str, *args):
    """Run one statement on the test database. Returns the rows."""
    async def run():
        conn = await asyncpg.connect(database_url)
        try:
            return await conn.fetch(query, *args)
        finally:
            await conn.close()
    return asyncio.run(run())
