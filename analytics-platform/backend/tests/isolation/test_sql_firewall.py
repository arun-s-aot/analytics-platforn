"""Cross-tenant isolation tests for the SQL firewall (Layer 2).

These prove that hand-written SQL cannot escape the guardrail. The primary
defense is Postgres RLS (see test_rls_integration.py), but the firewall must
independently reject or neutralise dangerous input.
"""
import pytest

from app.query.firewall import QueryRejected, enforce

TENANT = "tenant-a"
COL_MAP = {"submissions": "tenant_key", "forms": "tenant_key"}
SHARED = {"country_codes"}


def _run(sql):
    return enforce(sql, tenant_key=TENANT, tenant_column_map=COL_MAP,
                   shared_tables=SHARED, max_rows=1000)


def test_plain_select_allowed_and_limited():
    res = _run("SELECT id, status FROM submissions WHERE status = 'open'")
    assert "submissions" in res.referenced_tables
    assert "LIMIT 1000" in res.sql.upper()


@pytest.mark.parametrize("sql", [
    "UPDATE submissions SET status = 'x'",
    "DELETE FROM submissions",
    "INSERT INTO submissions (id) VALUES (1)",
    "DROP TABLE submissions",
    "ALTER TABLE submissions ADD COLUMN x int",
    "SELECT 1; DROP TABLE submissions",             # multi-statement
    "GRANT ALL ON submissions TO public",
])
def test_non_readonly_rejected(sql):
    with pytest.raises(QueryRejected):
        _run(sql)


@pytest.mark.parametrize("sql", [
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT current_setting('app.current_tenant')",
    "SELECT set_config('app.current_tenant', 'tenant-b', true)",
    "SELECT dblink('...', 'SELECT * FROM submissions')",
])
def test_dangerous_functions_rejected(sql):
    with pytest.raises(QueryRejected):
        _run(sql)


def test_unmapped_table_refused():
    # A table with no tenant column configured and not marked shared -> refuse.
    with pytest.raises(QueryRejected):
        _run("SELECT * FROM secret_other_table")


def test_shared_table_allowed():
    res = _run("SELECT code FROM country_codes")
    assert "country_codes" in res.referenced_tables


def test_subquery_table_also_validated():
    # A table referenced only inside a subquery must still be checked.
    with pytest.raises(QueryRejected):
        _run("SELECT * FROM forms WHERE id IN (SELECT form_id FROM secret_other_table)")


def test_union_reaching_unmapped_table_refused():
    with pytest.raises(QueryRejected):
        _run("SELECT id FROM forms UNION SELECT id FROM secret_other_table")
