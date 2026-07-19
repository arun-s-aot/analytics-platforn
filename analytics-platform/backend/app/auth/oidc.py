"""OIDC token verification + tenant resolution.

The tenant key is resolved ONLY from the cryptographically verified JWT. Client
request bodies / query params are never trusted for tenant identity.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx
from jose import jwt
from jose.exceptions import JWTError

from ..config import settings

_jwks_cache: dict | None = None


class AuthError(Exception):
    pass


def _get_jwks() -> dict:
    global _jwks_cache
    if _jwks_cache is None:
        resp = httpx.get(settings.oidc_jwks_url, timeout=5.0)
        resp.raise_for_status()
        _jwks_cache = resp.json()
    return _jwks_cache


def _claim(payload: dict, path: str):
    node = payload
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


@dataclass
class Principal:
    user_id: str
    email: str | None
    tenant_key: str
    roles: list[str]


def verify_token(token: str) -> Principal:
    """Validate signature/issuer/audience/expiry and resolve the tenant.

    Fail closed: a token with no resolvable tenant is rejected.
    """
    try:
        payload = jwt.decode(
            token,
            _get_jwks(),
            algorithms=["RS256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"verify_at_hash": False},
        )
    except JWTError as e:
        raise AuthError(f"Invalid token: {e}") from e

    tenant_key = _claim(payload, settings.tenant_claim)
    if not tenant_key or not isinstance(tenant_key, str):
        raise AuthError("Token has no resolvable tenant; refusing access.")

    # Keycloak realm roles live under realm_access.roles by convention.
    roles = _claim(payload, "realm_access.roles") or []
    return Principal(
        user_id=payload.get("sub"),
        email=payload.get("email"),
        tenant_key=tenant_key,
        roles=list(roles),
    )
