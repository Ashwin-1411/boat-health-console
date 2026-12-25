"""Test 9, and the other acknowledge rules."""

from concurrent.futures import ThreadPoolExecutor

from live_server import bearer, request


def test_9_two_acknowledgements_at_once_give_one_200_and_one_409_with_one_audit_row(api, db, operator_token, open_alert):
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(
            lambda _: request("POST", f"/alerts/{open_alert}/acknowledge", {}, bearer(operator_token)),
            range(2)))

    statuses = sorted(r[0] for r in results)
    assert statuses == [200, 409]
    conflict = next(r[1] for r in results if r[0] == 409)
    assert conflict["error"]["code"] == "already_acknowledged"
    assert "operator" in conflict["error"]["message"]          # names who
    rows = db("SELECT outcome FROM audit_log WHERE action = 'acknowledge' AND target = $1", str(open_alert))
    assert [r["outcome"] for r in rows] == ["ok"]


def test_acknowledge_sets_who_and_when_and_does_not_resolve(api, db, operator_token, open_alert):
    status, body, _ = request("POST", f"/alerts/{open_alert}/acknowledge", {}, bearer(operator_token))
    assert status == 200
    assert body["alert"]["acknowledged_by"] == "operator"
    assert body["alert"]["acknowledged_at"] is not None
    assert body["alert"]["status"] == "open"                     # acknowledging does not resolve
    row = db("SELECT acknowledged_by, resolved_at FROM alerts WHERE id = $1", open_alert)[0]
    assert row["acknowledged_by"] == "operator" and row["resolved_at"] is None


def test_a_resolved_alert_can_still_be_acknowledged(api, db, operator_token, open_alert):
    db("UPDATE alerts SET resolved_at = now() WHERE id = $1", open_alert)
    assert request("POST", f"/alerts/{open_alert}/acknowledge", {}, bearer(operator_token))[0] == 200


def test_unknown_id_is_404_and_a_bad_id_is_422(api, operator_token):
    assert request("POST", "/alerts/999999/acknowledge", {}, bearer(operator_token))[0] == 404
    for bad in ("abc", "0", "-3", "99999999999999999999"):
        status, body, _ = request("POST", f"/alerts/{bad}/acknowledge", {}, bearer(operator_token))
        assert status in (404, 422), bad   # never 500
        assert body["error"]["code"] in ("validation_error", "not_found")


def test_if_the_audit_row_cannot_be_written_the_acknowledge_is_undone(api, db, operator_token, open_alert):
    # One transaction: break the audit insert and the alert update must roll back with it.
    db("ALTER TABLE audit_log ADD CONSTRAINT tmp_block CHECK (action <> 'acknowledge') NOT VALID")
    try:
        status, _, _ = request("POST", f"/alerts/{open_alert}/acknowledge", {}, bearer(operator_token))
    finally:
        db("ALTER TABLE audit_log DROP CONSTRAINT tmp_block")
    assert status == 500
    row = db("SELECT acknowledged_at FROM alerts WHERE id = $1", open_alert)[0]
    assert row["acknowledged_at"] is None
