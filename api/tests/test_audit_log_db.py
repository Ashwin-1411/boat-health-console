"""Test 13: the audit log cannot be changed, even by someone with database access."""

import asyncpg
import pytest

from live_server import sql


def test_13_audit_log_rejects_update_delete_and_truncate(database_url):
    sql(database_url, "INSERT INTO audit_log (actor, action, outcome) VALUES ('test', 'probe', 'ok')")
    for statement in (
        "UPDATE audit_log SET outcome = 'changed'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ):
        with pytest.raises(asyncpg.PostgresError) as caught:
            sql(database_url, statement)
        assert "append-only" in str(caught.value), statement
    rows = sql(database_url, "SELECT count(*) AS n FROM audit_log WHERE outcome = 'changed'")
    assert rows[0]["n"] == 0
