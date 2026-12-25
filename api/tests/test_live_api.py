"""Test 12: WS /live, plus the one-slot buffer and the Origin rule."""

import json
import time

import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from app import live
from live_server import PORT, basic, bearer, login, request

URL = f"ws://127.0.0.1:{PORT}/live"


def refused_status(**kwargs) -> int:
    with pytest.raises(InvalidStatus) as caught:
        connect(URL, open_timeout=5, **kwargs)
    return caught.value.response.status_code


def test_12_websocket_refuses_missing_login(api):
    assert refused_status() == 403
    assert refused_status(additional_headers={"Authorization": "Bearer garbage"}) == 403
    assert refused_status(additional_headers={"Cookie": "session=garbage"}) == 403


def test_12_websocket_refuses_a_foreign_origin_even_with_a_valid_login(api, viewer_token):
    headers = {"Cookie": f"session={viewer_token}"}
    for origin in ("http://evil.example", "http://127.0.0.1:1", "null", "http://localhost:8765.evil.example"):
        assert refused_status(additional_headers=headers, origin=origin) == 403, origin


def test_12_websocket_accepts_login_with_a_matching_or_missing_origin(api, viewer_token):
    headers = {"Cookie": f"session={viewer_token}"}
    for origin in (None, f"http://127.0.0.1:{PORT}"):
        with connect(URL, additional_headers=headers, origin=origin, open_timeout=5) as ws:
            snapshot = json.loads(ws.recv(timeout=3))
            assert {"server_time", "sensors", "alerts", "faults"} <= set(snapshot)


def test_snapshots_come_about_four_times_a_second_and_never_include_raw_imu(api, viewer_token):
    with connect(URL, additional_headers=bearer(viewer_token), open_timeout=5) as ws:
        ws.recv(timeout=3)
        start = time.monotonic()
        messages = [json.loads(ws.recv(timeout=3)) for _ in range(8)]
        elapsed = time.monotonic() - start
    assert 1.4 < elapsed < 2.6           # 8 snapshots at 4 a second is about 2 s
    sensors = {s["id"]: s for s in messages[0]["sensors"]}
    assert set(sensors) == {"gps", "battery", "imu"}
    assert "readings" not in messages[0] and "history" not in messages[0]


def test_logout_closes_the_socket(api):
    token = login("viewer", "viewer123")
    with connect(URL, additional_headers=bearer(token), open_timeout=5) as ws:
        ws.recv(timeout=3)
        request("POST", "/auth/logout", {}, bearer(token))
        deadline = time.time() + 4
        closed = False
        while time.time() < deadline:
            try:
                ws.recv(timeout=1)
            except Exception:
                closed = True
                break
        assert closed, "the socket was still open 4 s after logout"


def test_basic_auth_is_accepted_for_the_socket_too(api):
    with connect(URL, additional_headers=basic("viewer", "viewer123"), open_timeout=5) as ws:
        assert "sensors" in json.loads(ws.recv(timeout=3))


# ---- the pure parts ----

def test_origin_rule():
    ok = live.origin_allowed
    assert ok(None, "localhost:8080")                                   # not a browser
    assert ok("http://localhost:8080", "localhost:8080")
    assert ok("https://localhost:8080", "localhost:8080")
    assert not ok("http://localhost:8081", "localhost:8080")
    assert not ok("http://localhost:8080.evil.example", "localhost:8080")
    assert not ok("http://evil.example", "localhost:8080")
    assert not ok("null", "localhost:8080")
    assert not ok("", "localhost:8080")
    assert not ok("http://localhost:8080", None)                       # no Host to compare with


def test_one_slot_buffer_keeps_only_the_newest():
    slot = live.OneSlot()
    assert slot.take() is None
    slot.put("a"); slot.put("b"); slot.put("c")                         # a slow client misses a and b
    assert slot.take() == "c"
    assert slot.take() is None
    assert slot.skipped == 2
