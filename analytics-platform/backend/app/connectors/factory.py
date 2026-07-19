"""Build a connector from a stored DataSource row."""
from __future__ import annotations

from ..db import decrypt_config
from ..models.models import DataSource
from .base import Connector
from .mongo import MongoConnector
from .postgres import PostgresConnector

_REGISTRY = {"postgres": PostgresConnector, "mongodb": MongoConnector}


def build_connector(source: DataSource) -> Connector:
    cls = _REGISTRY.get(source.type)
    if cls is None:
        raise ValueError(f"Unknown data source type '{source.type}'")
    config = decrypt_config(source.encrypted_config)
    col_map = dict(source.tenant_column_map or {})
    shared = set(col_map.pop("__shared__", []))
    return cls(config=config, tenant_column_map=col_map, shared_tables=shared)
