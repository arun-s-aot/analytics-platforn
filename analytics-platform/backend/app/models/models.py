"""SQLAlchemy metadata models (the platform's own store).

NOTE: every tenant-scoped table carries `tenant_id`. All queries against these
models MUST filter by the caller's tenant — see api/routes.py helpers. Treat the
metadata store with the same isolation discipline as customer data.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (JSON, Boolean, DateTime, ForeignKey, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    tenant_key: Mapped[str] = mapped_column(String, unique=True, index=True)
    name: Mapped[str] = mapped_column(String)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    keycloak_sub: Mapped[str] = mapped_column(String, unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)


class Membership(Base):
    __tablename__ = "tenant_memberships"
    __table_args__ = (UniqueConstraint("user_id", "tenant_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    role: Mapped[str] = mapped_column(String, default="viewer")  # viewer|editor|admin


class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    # Nullable tenant_id => a shared source usable by all tenants (still guarded
    # by tenant_column_map at query time).
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)
    name: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String)  # "postgres" | "mongodb"
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    encrypted_config: Mapped[str] = mapped_column(Text)  # Fernet-encrypted JSON
    # {table_or_collection: tenant_column} + {"__shared__": [table, ...]}
    tenant_column_map: Mapped[dict] = mapped_column(JSON, default=dict)


class Query(Base):
    __tablename__ = "queries"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    data_source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(Text)  # SQL string or JSON mongo spec
    # Parameter definitions: [{name, type: string|number|date, default?}].
    params: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Visualization(Base):
    __tablename__ = "visualizations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    query_id: Mapped[str] = mapped_column(ForeignKey("queries.id"))
    type: Mapped[str] = mapped_column(String)  # table|line|bar|pie|area|counter|pivot
    options: Mapped[dict] = mapped_column(JSON, default=dict)


class Dashboard(Base):
    __tablename__ = "dashboards"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String)
    layout: Mapped[dict] = mapped_column(JSON, default=dict)
    widgets: Mapped[list["DashboardWidget"]] = relationship(
        back_populates="dashboard", cascade="all, delete-orphan")


class DashboardWidget(Base):
    __tablename__ = "dashboard_widgets"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    dashboard_id: Mapped[str] = mapped_column(ForeignKey("dashboards.id"))
    visualization_id: Mapped[str] = mapped_column(ForeignKey("visualizations.id"))
    position: Mapped[dict] = mapped_column(JSON, default=dict)
    dashboard: Mapped[Dashboard] = relationship(back_populates="widgets")


class Schedule(Base):
    __tablename__ = "schedules"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    query_id: Mapped[str] = mapped_column(ForeignKey("queries.id"))
    cron: Mapped[str] = mapped_column(String)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String)
    tenant_id: Mapped[str] = mapped_column(String, index=True)
    action: Mapped[str] = mapped_column(String)
    data_source_id: Mapped[str | None] = mapped_column(String, nullable=True)
    statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_count: Mapped[int | None] = mapped_column(nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
