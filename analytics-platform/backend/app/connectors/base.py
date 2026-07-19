"""Connector abstraction. Every connector MUST scope results to a tenant."""
from __future__ import annotations

import abc
from dataclasses import dataclass


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    row_count: int
    truncated: bool = False


@dataclass
class TenantContext:
    """The resolved, trusted tenant context for a request.

    `tenant_key` comes only from the verified JWT — never from client input.
    """
    tenant_key: str
    user_id: str


class Connector(abc.ABC):
    """Base class for all data-source connectors.

    Contract: `run` MUST NOT return any row belonging to a tenant other than
    `ctx.tenant_key`, no matter what the user query text says.
    """

    def __init__(self, config: dict, tenant_column_map: dict[str, str] | None = None,
                 shared_tables: set[str] | None = None):
        self.config = config
        self.tenant_column_map = tenant_column_map or {}
        self.shared_tables = shared_tables or set()

    @abc.abstractmethod
    def run(self, query: str | dict, ctx: TenantContext, *,
            bind_values: dict | None = None,
            max_rows: int = 10_000, timeout_ms: int = 30_000) -> QueryResult:
        ...

    @abc.abstractmethod
    def test_connection(self) -> bool:
        ...
