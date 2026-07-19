"""Celery tasks for scheduled query refreshes.

Scheduled runs execute under the owning tenant's context — the tenant key is
loaded from the saved query's tenant, never from ambient state — so isolation
holds for background work exactly as it does for interactive queries.
"""
from __future__ import annotations

import json

from celery import Celery
from sqlalchemy import select

from .. import cache
from ..config import settings
from ..connectors.base import TenantContext
from ..connectors.factory import build_connector
from ..db import get_session
from ..models.models import DataSource, Query, Schedule, Tenant

celery_app = Celery("analytics", broker=settings.redis_url, backend=settings.redis_url)


@celery_app.task
def refresh_query(query_id: str) -> dict:
    with get_session() as session:
        q = session.get(Query, query_id)
        if q is None:
            return {"error": "query not found"}
        tenant = session.get(Tenant, q.tenant_id)
        ds = session.get(DataSource, q.data_source_id)
        # Execute under the OWNING query's tenant — isolation holds for
        # background work exactly as for interactive queries.
        ctx = TenantContext(tenant_key=tenant.tenant_key, user_id=q.owner_id)
        query = json.loads(q.text) if ds.type == "mongodb" else q.text
        result = build_connector(ds).run(query, ctx, max_rows=settings.default_max_rows,
                                         timeout_ms=settings.default_timeout_ms)
        # Populate the tenant-scoped cache so dashboards serve fresh results.
        cache.put(tenant.tenant_key, ds.id, query, result)
        return {"row_count": result.row_count}


@celery_app.task
def enqueue_due_refreshes() -> dict:
    """Beat-driven fan-out: enqueue a refresh for every enabled schedule.

    A production build would honour each Schedule.cron individually; this keeps
    the scaffold simple by refreshing all enabled schedules on the beat tick.
    """
    with get_session() as session:
        schedules = session.scalars(select(Schedule).where(Schedule.enabled.is_(True))).all()
        for sched in schedules:
            refresh_query.delay(sched.query_id)
        return {"enqueued": len(schedules)}


# Celery beat: tick every 60s and enqueue due refreshes.
celery_app.conf.beat_schedule = {
    "enqueue-due-refreshes": {
        "task": "app.workers.tasks.enqueue_due_refreshes",
        "schedule": 60.0,
    }
}
