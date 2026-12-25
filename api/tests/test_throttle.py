"""Too many wrong passwords for one username locks that username for a while.

Found by attacking the running system: 200 guesses at "operator" in 6 s were all answered.
"""

from app.auth import LoginThrottle
from live_server import basic, request


def test_five_failures_in_a_minute_lock_the_name_until_the_oldest_ages_out():
    t = LoginThrottle(max_failures=5, window_s=60.0)
    for i in range(4):
        t.record_failure("operator", now=float(i))
    assert t.retry_after("operator", now=4.0) == 0          # four failures: still allowed
    t.record_failure("operator", now=4.0)
    assert t.retry_after("operator", now=5.0) == 55.0       # fifth: locked until the first (t=0) is 60 s old
    assert t.retry_after("operator", now=59.9) > 0
    assert t.retry_after("operator", now=60.0) == 0         # the oldest has aged out
    assert t.retry_after("viewer", now=5.0) == 0            # other names are not affected


def test_a_good_login_clears_the_count():
    t = LoginThrottle(max_failures=3, window_s=60.0)
    t.record_failure("a", 0.0); t.record_failure("a", 1.0)
    t.clear("a")
    t.record_failure("a", 2.0)
    assert t.retry_after("a", 3.0) == 0


def test_memory_stays_bounded_when_an_attacker_makes_up_names():
    t = LoginThrottle(max_failures=5, window_s=60.0, max_names=100)
    for i in range(1000):
        t.record_failure(f"name{i}", float(i) / 100)
    assert len(t.failures) <= 100


def test_api_locks_a_name_after_repeated_wrong_passwords_even_for_the_right_one(api):
    name = "lockme"
    codes = [request("POST", "/auth/login", {"username": name, "password": "wrong"})[0] for _ in range(7)]
    assert codes[:5] == [401] * 5
    assert codes[5:] == [429, 429]
    status, body, _ = request("POST", "/auth/login", {"username": name, "password": "wrong"})
    assert body["error"]["code"] == "too_many_attempts" and "second" in body["error"]["message"]
    # Basic auth goes through the same lock
    assert request("GET", "/auth/me", None, basic(name, "wrong"))[0] == 429


def test_parallel_guesses_cannot_get_past_the_limit(api):
    """The first version checked the lock, then verified, then counted. 40 guesses sent at
    once all passed the check together: 44 of 200 got an answer instead of 5."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(30) as pool:
        codes = list(pool.map(
            lambda _: request("POST", "/auth/login", {"username": "racer", "password": "wrong"})[0], range(30)))
    assert codes.count(401) == 5
    assert codes.count(429) == 25


def test_a_database_outage_does_not_count_as_wrong_passwords(monkeypatch):
    """Found by stopping the database: the attempt was counted before the check, and a
    database error left it counted. A few requests during an outage locked the operator
    out for a minute after the database came back."""
    import asyncio

    from app import auth, db
    from app.auth import LoginThrottle

    fresh = LoginThrottle(max_failures=5, window_s=60.0)
    monkeypatch.setattr(auth, "login_throttle", fresh)

    async def database_is_down():
        raise OSError("connection refused")
    monkeypatch.setattr(db, "get_pool", database_is_down)

    async def ten_attempts_during_the_outage():
        for _ in range(10):
            try:
                await auth.check_credentials("operator", "operator123")
            except OSError:
                pass
    asyncio.run(ten_attempts_during_the_outage())

    assert fresh.retry_after("operator", now=__import__("time").monotonic()) == 0
