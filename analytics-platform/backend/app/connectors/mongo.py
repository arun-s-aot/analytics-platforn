"""MongoDB connector.

MongoDB has no RLS, so isolation is enforced entirely in the connector:
  * Only a constrained find/aggregate spec is accepted (no raw JS).
  * $where, $function, mapReduce, $merge, $out, $accumulator are forbidden.
  * An unremovable tenant filter is ALWAYS merged in as the first stage /
    top-level AND, so a user filter can never widen the result set.
  * Use a read-only Mongo user scoped to the analytics DB.
"""
from __future__ import annotations

from pymongo import MongoClient

from .base import Connector, QueryResult, TenantContext

FORBIDDEN_OPERATORS = {"$where", "$function", "$accumulator", "$merge", "$out"}
FORBIDDEN_STAGES = {"$merge", "$out", "$function"}


class MongoQueryRejected(Exception):
    pass


def _reject_forbidden(obj) -> None:
    """Recursively scan a query/pipeline for forbidden operators."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_OPERATORS:
                raise MongoQueryRejected(f"Operator '{k}' is not permitted.")
            _reject_forbidden(v)
    elif isinstance(obj, list):
        for item in obj:
            _reject_forbidden(item)


class MongoConnector(Connector):
    def _client(self) -> MongoClient:
        return MongoClient(self.config["uri"], serverSelectionTimeoutMS=5000)

    def _tenant_field(self, collection: str) -> str:
        return self.tenant_column_map.get(collection, "tenantKey")

    def test_connection(self) -> bool:
        client = self._client()
        try:
            client.admin.command("ping")
            return True
        finally:
            client.close()

    def run(self, query: dict, ctx: TenantContext, *,
            bind_values: dict | None = None,
            max_rows: int = 10_000, timeout_ms: int = 30_000) -> QueryResult:
        """`query` is a spec: {collection, op: find|aggregate, filter|pipeline, projection?}.

        Parameter values are already substituted into the spec (structured data)
        by app.query.params.build_mongo before this call, so `bind_values` is
        accepted for signature parity but not used here.
        """
        collection = query["collection"]
        if collection not in self.tenant_column_map and collection not in self.shared_tables:
            raise MongoQueryRejected(
                f"Collection '{collection}' has no configured tenant field and is "
                f"not marked as shared. Refusing to run."
            )
        tenant_field = self._tenant_field(collection)
        op = query.get("op", "find")

        client = self._client()
        try:
            db = client[self.config["dbname"]]
            coll = db[collection]

            if op == "find":
                user_filter = query.get("filter", {}) or {}
                _reject_forbidden(user_filter)
                # Unremovable tenant guard: AND the tenant filter with the user's.
                scoped = {"$and": [{tenant_field: ctx.tenant_key}, user_filter]}
                cursor = coll.find(
                    scoped, query.get("projection"),
                    max_time_ms=timeout_ms,
                ).limit(max_rows + 1)
                docs = list(cursor)

            elif op == "aggregate":
                pipeline = query.get("pipeline", []) or []
                _reject_forbidden(pipeline)
                for stage in pipeline:
                    for stage_op in stage:
                        if stage_op in FORBIDDEN_STAGES:
                            raise MongoQueryRejected(
                                f"Aggregation stage '{stage_op}' is not permitted."
                            )
                # Force the tenant $match as the FIRST stage.
                scoped_pipeline = [{"$match": {tenant_field: ctx.tenant_key}}, *pipeline]
                scoped_pipeline.append({"$limit": max_rows + 1})
                docs = list(coll.aggregate(scoped_pipeline, maxTimeMS=timeout_ms))
            else:
                raise MongoQueryRejected(f"Unsupported op '{op}'.")
        finally:
            client.close()

        truncated = len(docs) > max_rows
        docs = docs[:max_rows]
        columns = sorted({k for d in docs for k in d.keys()})
        rows = [[d.get(c) for c in columns] for d in docs]
        return QueryResult(columns=columns, rows=rows, row_count=len(rows),
                           truncated=truncated)
