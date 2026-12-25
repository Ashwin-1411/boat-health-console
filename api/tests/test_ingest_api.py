"""Tests 10 and 11: retries are safe, and every sample gives its documented result."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from live_server import DEVICE_KEY, request

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
KEY = {"X-Device-Key": DEVICE_KEY}


def now_iso(offset_s=0.0):
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_s)).isoformat()


def test_10_the_same_batch_sent_twice_stores_one_copy(api, db):
    at = now_iso(-100)
    batch = {"readings": [{"sensor": "gps", "recorded_at": at, "seq": 1,
                           "values": {"lat": 12.9, "lon": 80.2, "speed_mps": 1.0, "heading_deg": 90.0}}]}
    first = request("POST", "/ingest", batch, KEY)
    second = request("POST", "/ingest", batch, KEY)
    assert first[0] == second[0] == 200
    assert (first[1]["stored"], first[1]["duplicates"]) == (1, 0)
    assert (second[1]["stored"], second[1]["duplicates"]) == (0, 1)
    rows = db("SELECT count(*) AS n FROM readings WHERE sensor_id = 'gps' AND recorded_at = $1", datetime.fromisoformat(at))
    assert rows[0]["n"] == 1


def test_ingest_without_the_device_key_or_with_a_wrong_one_is_401_and_stores_nothing(api, db, operator_token):
    before = db("SELECT count(*) AS n FROM readings")[0]["n"]
    batch = {"readings": [{"sensor": "battery", "recorded_at": now_iso(-50), "seq": 1,
                           "values": {"soc_pct": 50.0, "voltage": 12.0}}]}
    assert request("POST", "/ingest", batch)[0] == 401
    assert request("POST", "/ingest", batch, {"X-Device-Key": "wrong"})[0] == 401
    assert request("POST", "/ingest", batch, {"X-Device-Key": ""})[0] == 401
    # a logged-in operator is not a device
    assert request("POST", "/ingest", batch, {"Authorization": f"Bearer {operator_token}"})[0] == 401
    assert db("SELECT count(*) AS n FROM readings")[0]["n"] == before


def sample_files():
    return sorted(SAMPLES.glob("*.json"))


def test_there_are_samples():
    assert len(sample_files()) >= 5


@pytest.mark.parametrize("path", sample_files(), ids=lambda p: p.stem)
def test_11_sample_gives_the_documented_result(api, path):
    sample = json.loads(path.read_text())
    shift = datetime.now(timezone.utc) - datetime.fromisoformat(sample["anchor"].replace("Z", "+00:00"))
    readings = []
    for reading in sample["readings"]:
        moved = dict(reading)
        moved["recorded_at"] = (datetime.fromisoformat(reading["recorded_at"].replace("Z", "+00:00")) + shift).isoformat()
        readings.append(moved)

    status, body, _ = request("POST", "/ingest", {"readings": readings}, KEY)

    expect = sample["expect"]
    assert status == expect["status"], (path.name, body)
    for field in ("stored", "received", "duplicates"):
        if field in expect:
            assert body[field] == expect[field], (path.name, field, body)
    if "code" in expect:
        assert body["error"]["code"] == expect["code"]
        # the first problem names the reading and the field
        first = body["error"]["details"][0]
        assert first["index"] == expect["index"] and first["field"] == expect["field"], (path.name, first)


def test_deeply_nested_json_is_a_400_not_a_500(api):
    nested = "[" * 100_000
    for path, headers in (("/ingest", KEY), ("/auth/login", {})):
        status, body, _ = request("POST", path, raw=nested.encode(), headers=headers)
        assert status == 400, path
        assert body["error"]["code"] in ("invalid_json", "bad_request")


def test_a_huge_body_is_refused_before_it_is_read(api):
    """The api used to read any size. nginx stops 1 MB on port 8080, but port 8000 is open too.

    The server answers 413 without reading the rest, so a client that is still uploading may see
    the connection reset instead of the 413 text. Both mean "refused, not read"."""
    import http.client
    import urllib.error

    from live_server import PORT
    padding = b'{"readings": [], "pad": "' + b"x" * 2_000_000 + b'"}'

    def refused(send):
        try:
            status, body, _ = send()
        except (urllib.error.URLError, ConnectionError):
            return True
        assert status == 413 and body["error"]["code"] == "payload_too_large"
        return True

    assert refused(lambda: request("POST", "/ingest", raw=padding, headers=KEY))
    assert refused(lambda: request("POST", "/auth/login", raw=padding))

    # no Content-Length: sent in chunks, so the size is only known by counting
    def chunked():
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        try:
            conn.request("POST", "/ingest", body=(padding[i:i + 65536] for i in range(0, len(padding), 65536)),
                         headers={"X-Device-Key": DEVICE_KEY, "Content-Type": "application/json"}, encode_chunked=True)
            response = conn.getresponse()
            return response.status, json.loads(response.read()), None
        finally:
            conn.close()
    assert refused(chunked)

    # and the server is fine afterwards
    assert request("GET", "/health")[0] == 200


def test_a_full_batch_of_500_readings_still_goes_through(api):
    readings = [{"sensor": "battery", "recorded_at": now_iso(-7200 - i * 0.01), "seq": i,
                 "values": {"soc_pct": 50.123456789, "voltage": 12.123456789}} for i in range(500)]
    status, body, _ = request("POST", "/ingest", {"readings": readings}, KEY)
    assert status == 200 and body["stored"] == 500


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_built_in_docs_pages_are_off_because_they_load_scripts_from_a_cdn(api, path):
    status, body, _ = request("GET", path)
    assert status == 404
    assert set(body["error"]) >= {"code", "message"}
