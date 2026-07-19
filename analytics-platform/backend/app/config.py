"""Application configuration (env-driven)."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Platform metadata DB
    metadata_db_url: str = "postgresql+psycopg://analytics:analytics@localhost:5432/analytics_meta"

    # Redis (cache + celery broker)
    redis_url: str = "redis://localhost:6379/0"

    # Keycloak / OIDC
    oidc_issuer: str = "http://localhost:8080/realms/analytics"
    oidc_audience: str = "analytics-platform"
    oidc_jwks_url: str = "http://localhost:8080/realms/analytics/protocol/openid-connect/certs"
    # Which JWT claim carries the tenant key. Supports dotted paths for nested
    # claims, e.g. "tenant.key". Change this to match your Keycloak mapper.
    tenant_claim: str = "tenant_key"

    # Query execution limits
    default_max_rows: int = 10_000
    default_timeout_ms: int = 30_000

    # Secret used to encrypt data-source credentials at rest (Fernet key).
    credentials_encryption_key: str = ""


settings = Settings()
