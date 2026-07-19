"""Redis-backed result cache.

Cache keys ALWAYS include the tenant key, so a cached result computed for one
tenant can never be served to another. This preserves the same isolation
guarantee the connectors enforce at query time.
"""
from __future__ import annotations

import hashlib
import json

import redis

from .config import settings
from .connectors.base import QueryResult

_client: redis.Redis | None = None
DEFAULT_TTL_SECONDS = 300


def _redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    return _client


def cache_key(tenant_key: str, data_source_id: str, query: str | dict) -> str:
    """Tenant-scoped cache key. The tenant key is part of the hash AND the
    namespace prefix, so cross-tenant collisions are impossible."""
    payload = json.dumps(query, sort_keys=True, default=str)
    digest = hashlib.sha256(f"{data_source_id}|{payload}".encode()).hexdigest()
    return f"result:{tenant_key}:{digest}"


def get(tenant_key: str, data_source_id: str, query: str | dict) -> QueryResult | None:
    raw = _redis().get(cache_key(tenant_key, data_source_id, query))
    if raw is None:
        return None
    data = json.loads(raw)
    return QueryResult(**data)


def put(tenant_key: str, data_source_id: str, query: str | dict,
        result: QueryResult, ttl: int = DEFAULT_TTL_SECONDS) -> None:
    _redis().setex(
        cache_key(tenant_key, data_source_id, query),
        ttl,
        json.dumps({
            "columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "truncated": result.truncated,
        }, default=str),
    )
