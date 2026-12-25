"""Test setup.

Test 6 needs the real simulator model. In the repo it lives next to api/,
so add that folder to the import path. Run the tests with the whole repo
available (see the README), not from inside the api image alone.
"""

import sys
from pathlib import Path

SIMULATOR_DIR = Path(__file__).resolve().parents[2] / "simulator"
if SIMULATOR_DIR.is_dir():
    sys.path.append(str(SIMULATOR_DIR))


# ---- Tests against the real API and PostgreSQL (tests 7 to 13) ----

import pytest  # noqa: E402

import live_server  # noqa: E402  (tests/ is on the import path through pytest's rootdir)


@pytest.fixture(scope="session")
def database_url():
    url = live_server.test_database_url()
    if url is None:
        pytest.skip("TEST_DATABASE_URL is not set. Run: docker compose --profile test run --rm tests")
    return url


@pytest.fixture(scope="session")
def api(database_url):
    process = live_server.start_api(database_url)
    yield live_server
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture(scope="session")
def operator_token(api):
    return api.login("operator", "operator123")


@pytest.fixture(scope="session")
def viewer_token(api):
    return api.login("viewer", "viewer123")


@pytest.fixture()
def db(api, database_url):
    """db(query, *args) -> rows, on the test database."""
    return lambda query, *args: api.sql(database_url, query, *args)


@pytest.fixture()
def open_alert(db):
    """A fresh real (not demo) open alert, so each test acknowledges its own.

    frozen+battery: the API under test has no readings, so it only ever opens silent alerts,
    and only one open alert per (kind, sensor) is allowed.
    """
    rows = db(
        "INSERT INTO alerts (kind, sensor_id, opened_at, details) "
        "VALUES ('frozen', 'battery', now(), '{}') RETURNING id"
    )
    alert_id = rows[0]["id"]
    yield alert_id
    db("UPDATE alerts SET resolved_at = now() WHERE id = $1 AND resolved_at IS NULL", alert_id)
