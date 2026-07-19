"""Integration test for Layer 1 (Postgres RLS).

Skipped unless TEST_PG_DSN points at a database bootstrapped with
db/bootstrap/01_rls.sql + 02_seed.sql, connected as the `analytics_reader` role.

Proves that even a query with NO tenant predicate (or a malicious one) returns
only the current tenant's rows, because RLS filters at the engine.
"""
import os

import pytest

psycopg = pytest.importorskip("psycopg")

DSN = os.environ.get("TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_PG_DSN not set")


def _rows_for(tenant, sql):
    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_tenant', %s, true)", (tenant,))
        cur.execute(sql)
        return cur.fetchall()


def test_no_predicate_still_scoped():
    # No WHERE clause at all -> RLS still limits to tenant-a.
    rows = _rows_for("tenant-a", "SELECT tenant_key FROM submissions")
    assert rows and all(r[0] == "tenant-a" for r in rows)


def test_malicious_predicate_cannot_widen():
    # Attempt to read tenant-b explicitly -> RLS returns nothing.
    rows = _rows_for("tenant-a", "SELECT * FROM submissions WHERE tenant_key = 'tenant-b'")
    assert rows == []


def test_or_true_cannot_leak():
    rows = _rows_for("tenant-a", "SELECT tenant_key FROM submissions WHERE 1=1 OR tenant_key <> 'tenant-a'")
    assert all(r[0] == "tenant-a" for r in rows)
