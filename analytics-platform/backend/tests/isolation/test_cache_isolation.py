"""Cache-isolation tests.

The result cache must never let one tenant read another tenant's cached rows.
We assert this at the key level (no live Redis needed): identical query text for
two different tenants produces disjoint keys, and the tenant key namespaces the
entry.
"""
from app.cache import cache_key


def test_same_query_different_tenant_yields_different_keys():
    q = "SELECT * FROM submissions"
    ka = cache_key("tenant-a", "ds1", q)
    kb = cache_key("tenant-b", "ds1", q)
    assert ka != kb


def test_key_is_namespaced_by_tenant():
    key = cache_key("tenant-a", "ds1", "SELECT 1")
    # The tenant key is the first path segment after the prefix, so a scan/flush
    # per tenant is possible and cross-tenant reads require the wrong prefix.
    assert key.startswith("result:tenant-a:")


def test_different_source_same_query_different_key():
    assert cache_key("tenant-a", "ds1", "SELECT 1") != cache_key("tenant-a", "ds2", "SELECT 1")


def test_mongo_spec_key_is_stable_and_tenant_scoped():
    spec = {"collection": "submissions", "op": "find", "filter": {"status": "open"}}
    ka = cache_key("tenant-a", "ds1", spec)
    kb = cache_key("tenant-b", "ds1", spec)
    assert ka.startswith("result:tenant-a:") and kb.startswith("result:tenant-b:")
    assert ka != kb
    # Stable across equal specs.
    assert ka == cache_key("tenant-a", "ds1", dict(spec))
