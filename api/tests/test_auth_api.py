"""Test 8, plus login, logout and the three accepted ways to prove who you are."""

from live_server import basic, bearer, request


def test_8_no_login_gives_401_on_every_protected_route(api):
    for method, path in [
        ("GET", "/sensors"), ("GET", "/sensors/gps/history"), ("GET", "/alerts"),
        ("GET", "/simulator/faults"), ("GET", "/audit"), ("GET", "/auth/me"),
        ("POST", "/alerts/1/acknowledge"), ("POST", "/simulator/faults"),
    ]:
        status, body, headers = request(method, path, {} if method == "POST" else None)
        assert status == 401, (method, path, status)
        assert body["error"]["code"] == "unauthorized"
        assert "login" in body["error"]["message"].lower()
        # A Basic challenge would make the browser open a password pop-up
        assert "www-authenticate" not in {k.lower() for k in headers.keys()}


def test_8_a_role_sent_by_the_client_changes_nothing(api, viewer_token, open_alert):
    attempts = [
        {"X-Role": "operator"},
        {"X-User-Role": "operator"},
        {"X-Forwarded-User": "operator"},
        {"Cookie": f"session={viewer_token}; role=operator"},
    ]
    for extra in attempts:
        headers = {"Authorization": f"Bearer {viewer_token}"} if "Cookie" not in extra else {}
        headers.update(extra)
        status, body, _ = request("POST", f"/alerts/{open_alert}/acknowledge", {}, headers)
        assert status == 403, extra
    # a role in the query string or the body is ignored too
    status, _, _ = request("POST", f"/alerts/{open_alert}/acknowledge?role=operator",
                           {"role": "operator", "username": "operator"}, {"Authorization": f"Bearer {viewer_token}"})
    assert status == 403
    # and /auth/me still reports the real role
    status, body, _ = request("GET", "/auth/me?role=operator", None, {**bearer(viewer_token), "X-Role": "operator"})
    assert (status, body["role"]) == (200, "viewer")


def test_login_returns_a_token_and_sets_a_safe_cookie(api):
    status, body, headers = request("POST", "/auth/login", {"username": "viewer", "password": "viewer123"})
    assert status == 200
    assert body["user"] == {"username": "viewer", "role": "viewer"}
    assert len(body["token"]) >= 40
    cookie = headers["Set-Cookie"]
    assert cookie.startswith(f"session={body['token']}")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")


def test_the_three_methods_all_work(api, viewer_token):
    for headers in (
        bearer(viewer_token),
        {"Cookie": f"session={viewer_token}"},
        basic("viewer", "viewer123"),
    ):
        status, body, _ = request("GET", "/auth/me", None, headers)
        assert (status, body["username"], body["role"]) == (200, "viewer", "viewer"), headers


def test_wrong_password_and_unknown_user_look_the_same(api):
    a = request("POST", "/auth/login", {"username": "viewer", "password": "nope"})
    b = request("POST", "/auth/login", {"username": "nobody", "password": "nope"})
    assert a[0] == b[0] == 401
    assert a[1] == b[1]
    assert request("GET", "/auth/me", None, basic("viewer", "wrong"))[0] == 401


def test_a_bad_credential_is_not_rescued_by_a_good_one(api, viewer_token):
    # A bad Bearer token plus a valid cookie must not be treated as logged in
    status, _, _ = request("GET", "/auth/me", None, {"Authorization": "Bearer garbage", "Cookie": f"session={viewer_token}"})
    assert status == 401


def test_logout_kills_the_token_everywhere(api):
    token = api.login("viewer", "viewer123")
    assert request("GET", "/auth/me", None, bearer(token))[0] == 200
    status, _, headers = request("POST", "/auth/logout", {}, bearer(token))
    assert status == 200
    assert "Max-Age=0" in headers["Set-Cookie"]
    # the old token, sent any way at all, is dead
    assert request("GET", "/auth/me", None, bearer(token))[0] == 401
    assert request("GET", "/auth/me", None, {"Cookie": f"session={token}"})[0] == 401
    assert request("GET", "/sensors", None, bearer(token))[0] == 401


def test_only_a_hash_of_the_token_is_stored(api, db):
    token = api.login("viewer", "viewer123")
    rows = db("SELECT token_hash FROM sessions")
    assert token not in {r["token_hash"] for r in rows}
    assert len(rows) >= 1


def test_login_body_problems_use_the_standard_error_shape(api):
    for body in ({}, {"username": "viewer"}, {"username": 5, "password": "x"}):
        status, payload, _ = request("POST", "/auth/login", body)
        assert status == 422 and payload["error"]["code"] == "validation_error"
    assert request("POST", "/auth/login", raw=b"not json")[0] == 422
