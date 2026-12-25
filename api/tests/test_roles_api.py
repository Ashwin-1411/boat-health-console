"""Test 7, and the other server-side role checks. Real API, real PostgreSQL."""

from live_server import bearer, request


def audit_rows(db, after_id):
    return db("SELECT id, actor, action, target, outcome, details FROM audit_log WHERE id > $1 ORDER BY id", after_id)


def last_audit_id(db):
    rows = db("SELECT COALESCE(max(id), 0) AS m FROM audit_log")
    return rows[0]["m"]


def test_7_viewer_acknowledge_gives_403_alert_unchanged_and_refusal_in_the_audit_log(api, db, viewer_token, open_alert):
    before = last_audit_id(db)

    status, body, _ = request("POST", f"/alerts/{open_alert}/acknowledge", {}, bearer(viewer_token))

    assert status == 403
    assert body["error"]["code"] == "forbidden"
    row = db("SELECT acknowledged_at, acknowledged_by FROM alerts WHERE id = $1", open_alert)[0]
    assert row["acknowledged_at"] is None and row["acknowledged_by"] is None
    rows = audit_rows(db, before)
    assert len(rows) == 1
    assert (rows[0]["actor"], rows[0]["action"], rows[0]["target"], rows[0]["outcome"]) == (
        "viewer", "acknowledge", str(open_alert), "refused")


def test_viewer_cannot_start_a_fault_and_it_is_audited(api, db, viewer_token):
    before = last_audit_id(db)
    body = {"fault": "silent", "action": "start", "sensor": "gps"}
    status, payload, _ = request("POST", "/simulator/faults", body, bearer(viewer_token))
    assert status == 403 and payload["error"]["code"] == "forbidden"
    rows = audit_rows(db, before)
    assert [(r["actor"], r["action"], r["outcome"]) for r in rows] == [("viewer", "fault", "refused")]


def test_viewer_cannot_read_the_audit_log_and_it_is_audited(api, db, viewer_token):
    before = last_audit_id(db)
    status, _, _ = request("GET", "/audit", None, bearer(viewer_token))
    assert status == 403
    rows = audit_rows(db, before)
    assert [(r["actor"], r["action"], r["outcome"]) for r in rows] == [("viewer", "audit_read", "refused")]


def test_viewer_can_read_what_viewers_may_read(api, viewer_token):
    for path in ("/sensors", "/sensors/gps/history", "/alerts", "/simulator/faults"):
        status, _, _ = request("GET", path, None, bearer(viewer_token))
        # /simulator/faults is 503 here because the test setup has no simulator. It is not 401 or 403.
        assert status in (200, 503), (path, status)
    assert request("GET", "/sensors", None, bearer(viewer_token))[0] == 200


def test_operator_reads_the_audit_log_newest_first(api, db, operator_token, viewer_token):
    request("POST", "/alerts/1/acknowledge", {}, bearer(viewer_token))   # makes a refusal row
    status, body, _ = request("GET", "/audit?limit=5", None, bearer(operator_token))
    assert status == 200
    ids = [e["id"] for e in body["entries"]]
    assert ids == sorted(ids, reverse=True) and len(ids) <= 5
    assert {"id", "at", "actor", "action", "target", "outcome", "details"} <= set(body["entries"][0])


def test_operator_fault_request_reaches_the_simulator_and_is_audited(api, db, operator_token):
    before = last_audit_id(db)
    body = {"fault": "silent", "action": "start", "sensor": "gps"}
    status, payload, _ = request("POST", "/simulator/faults", body, bearer(operator_token))
    # The test setup has no simulator, so the API says so. The operator was allowed to try.
    assert status == 503 and payload["error"]["code"] == "simulator_unavailable"
    rows = audit_rows(db, before)
    assert [(r["actor"], r["action"], r["target"], r["outcome"]) for r in rows] == [
        ("operator", "fault_start", "silent:gps", "failed")]


def test_login_and_failed_login_are_audited(api, db):
    before = last_audit_id(db)
    request("POST", "/auth/login", {"username": "viewer", "password": "viewer123"})
    request("POST", "/auth/login", {"username": "viewer", "password": "wrong-password-xyz"})
    request("POST", "/auth/login", {"username": "nobody", "password": "wrong"})
    status, _, _ = request("POST", "/auth/login", {"username": "x" * 500, "password": "wrong"})
    assert status == 422                          # a huge made-up name is refused before it reaches the log
    rows = audit_rows(db, before)
    assert [(r["actor"], r["action"], r["outcome"]) for r in rows] == [
        ("viewer", "login", "ok"), ("viewer", "login", "failed"), ("nobody", "login", "failed")]
    assert "wrong-password-xyz" not in str([dict(r) for r in rows])   # never log a password
