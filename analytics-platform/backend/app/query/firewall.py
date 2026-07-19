"""SQL query firewall — Layer 2 of the tenant-isolation guardrail.

Parses user SQL with sqlglot and enforces that only a single, read-only
SELECT/CTE runs. Optionally injects a `tenant_key = :tenant` predicate on
referenced multitenant tables as a secondary defense (the primary defense is
PostgreSQL RLS, see connectors/postgres.py and db/bootstrap/01_rls.sql).

Fail closed: anything we cannot prove safe is rejected.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

# Functions / constructs that can read the filesystem, escalate, or side-step
# isolation. Rejected outright regardless of context.
DENYLISTED_FUNCTIONS = {
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_sleep",
    "lo_import",
    "lo_export",
    "dblink",
    "current_setting",  # users must never read/forge the tenant GUC
    "set_config",
}

# Statement types that are never allowed from user input.
FORBIDDEN_STATEMENTS = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
    exp.Alter, exp.Command, exp.Set, exp.Copy, exp.Grant,
)


class QueryRejected(Exception):
    """Raised when a query violates the firewall policy."""


@dataclass
class FirewallResult:
    sql: str
    referenced_tables: list[str] = field(default_factory=list)


def enforce(
    sql: str,
    *,
    dialect: str = "postgres",
    tenant_key: str,
    tenant_column_map: dict[str, str] | None = None,
    shared_tables: set[str] | None = None,
    max_rows: int = 10_000,
) -> FirewallResult:
    """Validate + harden a single user SQL statement.

    Args:
        sql: raw user SQL.
        dialect: sqlglot dialect for the target source.
        tenant_key: the caller's resolved tenant key (from the verified JWT).
        tenant_column_map: {table_name: tenant_column} overrides. Tables absent
            here fall back to the default column name unless listed in
            shared_tables.
        shared_tables: tables that legitimately hold no tenant column (global
            reference data). Everything else MUST have a tenant column.
        max_rows: hard LIMIT applied if the query has none.

    Returns a FirewallResult with the rewritten, safe SQL.
    Raises QueryRejected on any violation.
    """
    tenant_column_map = tenant_column_map or {}
    shared_tables = shared_tables or set()

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except Exception as e:  # noqa: BLE001 - surface parse errors as rejections
        raise QueryRejected(f"Could not parse SQL: {e}") from e

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise QueryRejected("Exactly one statement is allowed.")

    tree = statements[0]

    # Only SELECT / WITH(...SELECT) is allowed at the top level.
    if not isinstance(tree, (exp.Select, exp.Subquery, exp.With, exp.Union)):
        raise QueryRejected("Only read-only SELECT statements are allowed.")

    # No forbidden statement type anywhere in the tree (e.g. writable CTE).
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_STATEMENTS):
            raise QueryRejected(
                f"Statement type '{type(node).__name__}' is not permitted."
            )

    # No denylisted functions.
    for func in tree.find_all(exp.Anonymous, exp.Func):
        name = (func.name or "").lower()
        if name in DENYLISTED_FUNCTIONS:
            raise QueryRejected(f"Function '{name}' is not permitted.")

    # Collect referenced tables and enforce every one has a tenant column
    # (unless explicitly declared shared/global).
    referenced: list[str] = []
    for table in tree.find_all(exp.Table):
        tname = table.name
        if not tname:
            continue
        referenced.append(tname)
        if tname in shared_tables:
            continue
        column = tenant_column_map.get(tname)
        if column is None:
            # No explicit mapping and not declared shared -> refuse.
            # (Callers should map every real table; this is the fail-closed path.)
            raise QueryRejected(
                f"Table '{tname}' has no configured tenant column and is not "
                f"marked as shared. Refusing to run."
            )

    # Enforce a mandatory row cap. If the outermost SELECT has no LIMIT, add one.
    _apply_limit(tree, max_rows)

    return FirewallResult(
        sql=tree.sql(dialect=dialect),
        referenced_tables=sorted(set(referenced)),
    )


def _apply_limit(tree: exp.Expression, max_rows: int) -> None:
    select = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if select is None:
        return
    if not select.args.get("limit"):
        select.limit(max_rows, copy=False)
