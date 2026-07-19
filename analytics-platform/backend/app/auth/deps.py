"""FastAPI auth dependencies: resolve the current principal + enforce roles."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status

from ..connectors.base import TenantContext
from .oidc import AuthError, Principal, verify_token

# Role hierarchy: admin > editor > viewer.
ROLE_ORDER = {"viewer": 0, "editor": 1, "admin": 2}


def current_principal(authorization: str = Header(default="")) -> Principal:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1]
    try:
        return verify_token(token)
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from e


def tenant_context(principal: Principal = Depends(current_principal)) -> TenantContext:
    return TenantContext(tenant_key=principal.tenant_key, user_id=principal.user_id)


def require_role(minimum: str):
    """Dependency factory enforcing a minimum platform role."""
    needed = ROLE_ORDER[minimum]

    def _dep(principal: Principal = Depends(current_principal)) -> Principal:
        best = max((ROLE_ORDER.get(r, -1) for r in principal.roles), default=-1)
        if best < needed:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Requires '{minimum}' role or higher.")
        return principal

    return _dep
