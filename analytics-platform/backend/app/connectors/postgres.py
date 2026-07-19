"""PostgreSQL connector.

Two-layer tenant isolation:
  Layer 1 (primary): connect as a read-only, non-superuser, non-BYPASSRLS role
    and `SET LOCAL app.current_tenant = <tenant_key>` inside the transaction so
    RLS policies (db/bootstrap/01_rls.sql) filter every multitenant table at the
    database itself. The query text cannot escape RLS.
  Layer 2: run the SQL through the firewall (query/firewall.py) first, which
    rejects non-SELECT / dangerous statements before they ever reach the DB.
"""
from __future__ import annotations

import psycopg
from psycopg.rows import tuple_row

from ..query.firewall import enforce
from .base import Connector, QueryResult, TenantContext


class PostgresConnector(Connector):
    def _connect(self) -> psycopg.Connection:
        # `config` must point at a role that CANNOT bypass RLS.
        return psycopg.connect(
            host=self.config["host"],
            port=self.config.get("port", 5432),
            dbname=self.config["dbname"],
            user=self.config["user"],
            password=self.config["password"],
            autocommit=False,
            row_factory=tuple_row,
        )

    def test_connection(self) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() is not None

    def run(self, query: str, ctx: TenantContext, *,
            bind_values: dict | None = None,
            max_rows: int = 10_000, timeout_ms: int = 30_000) -> QueryResult:
        # Layer 2: firewall the SQL before it reaches the database. Bind
        # placeholders (%(name)s) survive parsing untouched.
        result = enforce(
            query,
            dialect="postgres",
            tenant_key=ctx.tenant_key,
            tenant_column_map=self.tenant_column_map,
            shared_tables=self.shared_tables,
            max_rows=max_rows,
        )

        with self._connect() as conn:
            with conn.cursor() as cur:
                # Layer 1: bound the query and pin the tenant GUC for RLS. Both
                # are LOCAL so they only live for this transaction.
                cur.execute("SET LOCAL statement_timeout = %s", (timeout_ms,))
                # set_config with is_local=true; parameterized so the tenant key
                # can never break out into SQL.
                cur.execute(
                    "SELECT set_config('app.current_tenant', %s, true)",
                    (ctx.tenant_key,),
                )
                # Parameter values are BOUND, never interpolated -> no injection.
                cur.execute(result.sql, bind_values or {})
                columns = [d.name for d in cur.description] if cur.description else []
                rows = cur.fetchmany(max_rows + 1)
                truncated = len(rows) > max_rows
                rows = rows[:max_rows]
            # Read-only: never commit writes. Roll back to be explicit.
            conn.rollback()

        return QueryResult(
            columns=columns,
            rows=[list(r) for r in rows],
            row_count=len(rows),
            truncated=truncated,
        )
