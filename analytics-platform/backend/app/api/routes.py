"""REST API routes.

Every route resolves the tenant from the verified token (never from the body).
Metadata reads/writes are always filtered by the caller's tenant_id.
"""
from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from .. import cache
from ..auth.deps import current_principal, require_role, tenant_context
from ..auth.oidc import Principal
from ..config import settings
from ..connectors.base import QueryResult, TenantContext
from ..connectors.factory import build_connector
from ..db import encrypt_config, get_session
from ..models.models import (AuditLog, Dashboard, DashboardWidget, DataSource,
                             Query, Schedule, Tenant, Visualization)
from ..query.params import ParamError, build_mongo, build_pg

router = APIRouter()


def _prepare(ds: DataSource, raw_query, definitions: list[dict], values: dict):
    """Resolve ``{{param}}`` placeholders into a runnable query.

    Returns (exec_query, bind_values, cache_payload). For Postgres, placeholders
    become bound %(name)s params (never interpolated). For Mongo, values are
    substituted into the structured spec. The cache_payload carries the resolved
    values so different parameter values never share a cache entry.
    """
    definitions = definitions or []
    values = values or {}
    if ds.type == "mongodb":
        spec = raw_query if isinstance(raw_query, dict) else json.loads(raw_query)
        resolved = build_mongo(spec, definitions, values)
        return resolved, None, resolved
    sql, binds = build_pg(raw_query, definitions, values)
    return sql, binds, {"sql": sql, "binds": binds}


def _execute(ds: DataSource, query, ctx: TenantContext, *, max_rows: int,
             bind_values: dict | None = None, cache_payload=None,
             use_cache: bool = True) -> QueryResult:
    """Shared, guardrailed execution path used by run + export + widgets.

    Checks the tenant-scoped cache first, then falls through to the connector
    (which enforces the tenant guardrail). Never runs an unguarded query.
    """
    key_payload = cache_payload if cache_payload is not None else query
    if use_cache:
        hit = cache.get(ctx.tenant_key, ds.id, key_payload)
        if hit is not None:
            return hit
    result = build_connector(ds).run(query, ctx, bind_values=bind_values,
                                     max_rows=max_rows,
                                     timeout_ms=settings.default_timeout_ms)
    cache.put(ctx.tenant_key, ds.id, key_payload, result)
    return result


def _load_source(session, principal: Principal, data_source_id: str) -> DataSource:
    tid = _tenant_id(principal, session)
    ds = session.get(DataSource, data_source_id)
    if ds is None or (ds.tenant_id not in (None, tid)):
        raise HTTPException(404, "Data source not found")
    return ds


def _tenant_id(principal: Principal, session) -> str:
    tenant = session.scalar(select(Tenant).where(Tenant.tenant_key == principal.tenant_key))
    if tenant is None:
        raise HTTPException(404, "Tenant not provisioned")
    return tenant.id


# ---- Data sources -----------------------------------------------------------
class DataSourceIn(BaseModel):
    name: str
    type: str
    config: dict
    tenant_column_map: dict = {}
    is_shared: bool = False


@router.post("/data-sources", dependencies=[Depends(require_role("admin"))])
def create_data_source(body: DataSourceIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        ds = DataSource(
            tenant_id=None if body.is_shared else tid,
            name=body.name, type=body.type, is_shared=body.is_shared,
            encrypted_config=encrypt_config(body.config),
            tenant_column_map=body.tenant_column_map,
        )
        session.add(ds)
        session.commit()
        return {"id": ds.id}


@router.get("/data-sources")
def list_data_sources(principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        rows = session.scalars(
            select(DataSource).where(
                (DataSource.tenant_id == tid) | (DataSource.is_shared.is_(True))
            )
        ).all()
        return [{"id": r.id, "name": r.name, "type": r.type, "is_shared": r.is_shared}
                for r in rows]


# ---- Query execution --------------------------------------------------------
class RunIn(BaseModel):
    data_source_id: str
    # SQL string for postgres, or a mongo spec dict.
    query: str | dict
    # Parameter definitions [{name, type, default?}] + supplied values.
    params: list[dict] = []
    param_values: dict = {}
    max_rows: int | None = None
    fresh: bool = False  # bypass cache


@router.post("/queries/run", dependencies=[Depends(require_role("editor"))])
def run_query(body: RunIn,
              principal: Principal = Depends(current_principal),
              ctx: TenantContext = Depends(tenant_context)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        ds = _load_source(session, principal, body.data_source_id)

        max_rows = body.max_rows or settings.default_max_rows
        try:
            exec_q, binds, key = _prepare(ds, body.query, body.params, body.param_values)
            result = _execute(ds, exec_q, ctx, max_rows=max_rows, bind_values=binds,
                              cache_payload=key, use_cache=not body.fresh)
        except Exception as e:  # noqa: BLE001 - report firewall/DB errors to caller
            session.add(AuditLog(user_id=principal.user_id, tenant_id=tid,
                                 action="query.rejected", data_source_id=ds.id,
                                 statement=str(body.query)[:2000]))
            session.commit()
            raise HTTPException(400, f"Query rejected: {e}") from e

        session.add(AuditLog(user_id=principal.user_id, tenant_id=tid,
                             action="query.run", data_source_id=ds.id,
                             statement=str(body.query)[:2000],
                             row_count=result.row_count))
        session.commit()
        return {
            "columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "truncated": result.truncated,
        }


# ---- Saved queries ----------------------------------------------------------
class SaveQueryIn(BaseModel):
    name: str
    data_source_id: str
    text: str
    # Parameter definitions: [{name, type: string|number|date, default?}].
    params: list[dict] = []


@router.post("/queries", dependencies=[Depends(require_role("editor"))])
def save_query(body: SaveQueryIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        user = principal.user_id
        q = Query(tenant_id=tid, data_source_id=body.data_source_id, owner_id=user,
                  name=body.name, text=body.text, params=body.params)
        session.add(q)
        session.commit()
        return {"id": q.id}


@router.get("/queries")
def list_queries(principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        rows = session.scalars(select(Query).where(Query.tenant_id == tid)).all()
        return [{"id": r.id, "name": r.name, "data_source_id": r.data_source_id}
                for r in rows]


def _owned_query(session, principal: Principal, query_id: str) -> Query:
    """Load a saved query, enforcing it belongs to the caller's tenant."""
    tid = _tenant_id(principal, session)
    q = session.get(Query, query_id)
    if q is None or q.tenant_id != tid:
        raise HTTPException(404, "Query not found")
    return q


# ---- Export -----------------------------------------------------------------
@router.get("/queries/{query_id}/export", dependencies=[Depends(require_role("viewer"))])
def export_query(query_id: str, format: str = "csv", param_values: str = "{}",
                 principal: Principal = Depends(current_principal),
                 ctx: TenantContext = Depends(tenant_context)):
    with get_session() as session:
        q = _owned_query(session, principal, query_id)
        ds = _load_source(session, principal, q.data_source_id)
        exec_q, binds, key = _prepare(ds, q.text, q.params or [], json.loads(param_values))
        result = _execute(ds, exec_q, ctx, max_rows=settings.default_max_rows,
                          bind_values=binds, cache_payload=key)

    if format == "json":
        body = json.dumps({"columns": result.columns, "rows": result.rows}, default=str)
        return StreamingResponse(iter([body]), media_type="application/json",
                                 headers={"Content-Disposition": f'attachment; filename="{query_id}.json"'})

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(result.columns)
    writer.writerows(result.rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{query_id}.csv"'})


# ---- Visualizations ---------------------------------------------------------
class VisualizationIn(BaseModel):
    query_id: str
    type: str  # table|line|bar|pie|area|counter|pivot
    options: dict = {}


@router.post("/visualizations", dependencies=[Depends(require_role("editor"))])
def create_visualization(body: VisualizationIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        _owned_query(session, principal, body.query_id)  # tenant check
        viz = Visualization(query_id=body.query_id, type=body.type, options=body.options)
        session.add(viz)
        session.commit()
        return {"id": viz.id}


@router.get("/queries/{query_id}/visualizations")
def list_visualizations(query_id: str, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        _owned_query(session, principal, query_id)  # tenant check
        rows = session.scalars(
            select(Visualization).where(Visualization.query_id == query_id)).all()
        return [{"id": r.id, "type": r.type, "options": r.options} for r in rows]


@router.get("/visualizations/{viz_id}/result", dependencies=[Depends(require_role("viewer"))])
def visualization_result(viz_id: str, param_values: str = "{}",
                         principal: Principal = Depends(current_principal),
                         ctx: TenantContext = Depends(tenant_context)):
    """Run a visualization's saved query (tenant-scoped, cached) and return both
    the result and the chart spec, so a dashboard widget renders in one call.

    ``param_values`` is a JSON object of dashboard-filter/query-param values.
    """
    with get_session() as session:
        viz = session.get(Visualization, viz_id)
        if viz is None:
            raise HTTPException(404, "Visualization not found")
        q = _owned_query(session, principal, viz.query_id)  # enforces tenant
        ds = _load_source(session, principal, q.data_source_id)
        exec_q, binds, key = _prepare(ds, q.text, q.params or [], json.loads(param_values))
        result = _execute(ds, exec_q, ctx, max_rows=settings.default_max_rows,
                          bind_values=binds, cache_payload=key)
        return {
            "spec": {"type": viz.type, **(viz.options or {})},
            "result": {
                "columns": result.columns, "rows": result.rows,
                "row_count": result.row_count, "truncated": result.truncated,
            },
        }


# ---- Dashboards -------------------------------------------------------------
class DashboardIn(BaseModel):
    name: str
    layout: dict = {}


@router.post("/dashboards", dependencies=[Depends(require_role("editor"))])
def create_dashboard(body: DashboardIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        dash = Dashboard(tenant_id=tid, name=body.name, layout=body.layout)
        session.add(dash)
        session.commit()
        return {"id": dash.id}


@router.get("/dashboards")
def list_dashboards(principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        rows = session.scalars(select(Dashboard).where(Dashboard.tenant_id == tid)).all()
        return [{"id": r.id, "name": r.name} for r in rows]


class WidgetIn(BaseModel):
    visualization_id: str
    position: dict = {}


@router.post("/dashboards/{dashboard_id}/widgets", dependencies=[Depends(require_role("editor"))])
def add_widget(dashboard_id: str, body: WidgetIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        dash = session.get(Dashboard, dashboard_id)
        if dash is None or dash.tenant_id != tid:
            raise HTTPException(404, "Dashboard not found")
        widget = DashboardWidget(dashboard_id=dashboard_id,
                                 visualization_id=body.visualization_id,
                                 position=body.position)
        session.add(widget)
        session.commit()
        return {"id": widget.id}


@router.get("/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: str, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        tid = _tenant_id(principal, session)
        dash = session.get(Dashboard, dashboard_id)
        if dash is None or dash.tenant_id != tid:
            raise HTTPException(404, "Dashboard not found")
        return {
            "id": dash.id, "name": dash.name, "layout": dash.layout,
            "widgets": [{"id": w.id, "visualization_id": w.visualization_id,
                         "position": w.position} for w in dash.widgets],
        }


# ---- Schedules --------------------------------------------------------------
class ScheduleIn(BaseModel):
    query_id: str
    cron: str
    enabled: bool = True


@router.post("/schedules", dependencies=[Depends(require_role("editor"))])
def create_schedule(body: ScheduleIn, principal: Principal = Depends(current_principal)):
    with get_session() as session:
        _owned_query(session, principal, body.query_id)  # tenant check
        sched = Schedule(query_id=body.query_id, cron=body.cron, enabled=body.enabled)
        session.add(sched)
        session.commit()
        return {"id": sched.id}
