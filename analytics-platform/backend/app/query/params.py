"""Saved-query parameters.

Queries may contain ``{{param}}`` placeholders. Values are supplied at run time
and bound as parameters — NEVER string-interpolated into SQL — so a parameter
value can't inject SQL or widen tenant scope. Types are validated/coerced before
binding.

Postgres: ``{{name}}`` -> ``%(name)s`` (psycopg named placeholder); values go in
a dict passed to ``cursor.execute``.
Mongo: placeholder markers inside the spec are replaced with typed values (the
spec is structured data, not a string, so there is no injection surface).
"""
from __future__ import annotations

import re
from datetime import date, datetime

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


class ParamError(Exception):
    pass


def find_params(text: str) -> list[str]:
    """Return the distinct placeholder names referenced in a query string."""
    return sorted(set(PLACEHOLDER_RE.findall(text)))


def coerce(name: str, value, ptype: str):
    """Validate + coerce a single value to its declared type."""
    try:
        if ptype == "number":
            if isinstance(value, bool):
                raise ValueError
            return float(value) if not float(value).is_integer() else int(value)
        if ptype == "date":
            if isinstance(value, (date, datetime)):
                return value.isoformat()[:10]
            datetime.strptime(str(value), "%Y-%m-%d")  # validate format
            return str(value)
        if ptype == "string":
            return str(value)
        raise ParamError(f"Unknown param type '{ptype}' for '{name}'")
    except (ValueError, TypeError) as e:
        raise ParamError(f"Invalid value for '{name}' (expected {ptype})") from e


def build_pg(text: str, definitions: list[dict], values: dict) -> tuple[str, dict]:
    """Return (sql_with_named_binds, bind_values) for Postgres.

    ``definitions`` is a list of {name, type[, default]}. Every placeholder in
    the text must have a definition and a resolvable value (or default).
    """
    defs = {d["name"]: d for d in definitions}
    referenced = find_params(text)
    bound: dict = {}
    for name in referenced:
        if name not in defs:
            raise ParamError(f"Placeholder '{name}' has no parameter definition.")
        d = defs[name]
        raw = values.get(name, d.get("default"))
        if raw is None:
            raise ParamError(f"Missing value for required parameter '{name}'.")
        bound[name] = coerce(name, raw, d.get("type", "string"))
    sql = PLACEHOLDER_RE.sub(lambda m: f"%({m.group(1)})s", text)
    return sql, bound


def build_mongo(spec: dict, definitions: list[dict], values: dict) -> dict:
    """Substitute ``{{name}}`` markers appearing as whole string values in a
    Mongo spec with typed values. Only exact-match placeholders are replaced."""
    defs = {d["name"]: d for d in definitions}

    def _resolve(node):
        if isinstance(node, str):
            m = PLACEHOLDER_RE.fullmatch(node.strip())
            if m:
                name = m.group(1)
                if name not in defs:
                    raise ParamError(f"Placeholder '{name}' has no definition.")
                d = defs[name]
                raw = values.get(name, d.get("default"))
                if raw is None:
                    raise ParamError(f"Missing value for parameter '{name}'.")
                return coerce(name, raw, d.get("type", "string"))
            return node
        if isinstance(node, dict):
            return {k: _resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_resolve(v) for v in node]
        return node

    return _resolve(spec)
