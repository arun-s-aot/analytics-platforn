"""Isolation tests for the MongoDB connector's forced tenant filter.

We don't need a live Mongo to prove the guard: we exercise the filter-building
and rejection logic directly.
"""
import pytest

from app.connectors.mongo import MongoConnector, MongoQueryRejected, _reject_forbidden


def _connector():
    return MongoConnector(
        config={"uri": "mongodb://x", "dbname": "app"},
        tenant_column_map={"submissions": "tenantKey"},
        shared_tables=set(),
    )


@pytest.mark.parametrize("bad", [
    {"$where": "this.tenantKey != 'tenant-a'"},
    {"a": {"$function": {"body": "...", "args": [], "lang": "js"}}},
    [{"$out": "stolen"}],
    [{"$merge": {"into": "stolen"}}],
])
def test_forbidden_operators_rejected(bad):
    with pytest.raises(MongoQueryRejected):
        _reject_forbidden(bad)


def test_unmapped_collection_refused():
    conn = _connector()
    with pytest.raises(MongoQueryRejected):
        conn.run({"collection": "other", "op": "find"},
                 ctx=_Ctx(), max_rows=10)


class _Ctx:
    tenant_key = "tenant-a"
    user_id = "u1"


def test_find_filter_is_anded_with_tenant(monkeypatch):
    """A user filter that tries to widen scope is AND-ed, never replaced."""
    captured = {}

    class FakeCursor(list):
        def limit(self, n):
            return self

    class FakeColl:
        def find(self, flt, projection=None, max_time_ms=None):
            captured["filter"] = flt
            return FakeCursor()

    class FakeDB(dict):
        def __getitem__(self, k):
            return FakeColl()

    class FakeClient:
        def __getitem__(self, k):
            return FakeDB()
        def close(self):
            pass

    conn = _connector()
    monkeypatch.setattr(conn, "_client", lambda: FakeClient())

    # Malicious user filter attempting to see another tenant.
    conn.run({"collection": "submissions", "op": "find",
              "filter": {"tenantKey": "tenant-b"}}, ctx=_Ctx(), max_rows=10)

    flt = captured["filter"]
    assert "$and" in flt
    # The tenant guard is present and comes first; the user's clause cannot
    # remove it — Mongo evaluates the AND, so tenant-a AND tenant-b => no rows.
    assert flt["$and"][0] == {"tenantKey": "tenant-a"}
