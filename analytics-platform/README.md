# Analytics Platform (Redash-lite, multitenant)

A lightweight, self-hostable analytics platform — a leaner alternative to Redash,
purpose-built for **multitenant SaaS on shared databases**. Users log in with
**Keycloak (OIDC)**; every row in the shared databases carries a **tenant key**;
and **every query is guardrailed by that tenant key** so a user can never read
another tenant's data — even with hand-written SQL.

> This repo is the scaffold for FormsFlow v9.0 Initiative 6 (native analytics,
> retiring Redash). It ships the security-critical core (tenant isolation) as
> working, tested code, plus a runnable skeleton for the rest.

## Why this exists
Redash is powerful but heavy, and it does not enforce per-tenant isolation on
shared tables. Here isolation is the product's spine, not an afterthought.

## The tenant-isolation guardrail (read this first)
Isolation is **defense in depth** — two independent layers, so a bug in one does
not leak data.

### Layer 1 — PostgreSQL Row-Level Security (primary)
- The connector logs in as a **read-only, non-superuser, `NOBYPASSRLS`** role.
- Before running any user SQL, inside the same transaction it sets a GUC:
  `SELECT set_config('app.current_tenant', <tenant_key>, true)` (parameterized).
- Every multitenant table has an RLS policy
  `USING (tenant_key = current_setting('app.current_tenant', true))`.
- Result: the query text is irrelevant. `WHERE 1=1`, `OR tenant_key <> …`,
  `UNION`, subqueries — RLS filters rows **at the engine**.
- Bootstrap SQL: [`db/bootstrap/01_rls.sql`](db/bootstrap/01_rls.sql).
- Code: [`backend/app/connectors/postgres.py`](backend/app/connectors/postgres.py).

### Layer 2 — Query firewall (all sources)
- Parses SQL with **sqlglot** and allows only a single read-only `SELECT`/CTE.
- Rejects DDL/DML, multi-statement, `SET`/`COPY`/`GRANT`, and denylisted
  functions (`pg_read_file`, `dblink`, `current_setting`, `set_config`, …).
- Refuses any table with no configured tenant column that isn't explicitly marked
  shared (**fail closed**), and injects a mandatory `LIMIT`.
- Code: [`backend/app/query/firewall.py`](backend/app/query/firewall.py).

### MongoDB (no RLS, so the connector is the boundary)
- Accepts only a constrained find/aggregate spec — no raw JS, `$where`,
  `$function`, `$out`, `$merge`.
- **Always** merges an unremovable `{ tenantKey: <tenant> }` as the first
  `$match` / a top-level `$and`, so a user filter can only narrow, never widen.
- Code: [`backend/app/connectors/mongo.py`](backend/app/connectors/mongo.py).

### Tenant identity
Resolved **only** from the verified JWT (`tenant_key` claim, configurable via
`TENANT_CLAIM`). Never from request bodies or query params. No tenant claim →
access refused. Code: [`backend/app/auth/oidc.py`](backend/app/auth/oidc.py).

### Query parameters (`{{param}}`)
Saved queries can declare typed parameters. Values are **bound**, never
string-interpolated: `{{name}}` becomes a psycopg `%(name)s` placeholder and the
value travels in the bind dict, so a value containing SQL is carried as *data*
and cannot inject SQL or widen tenant scope (proven in
`tests/isolation/test_params.py`). Mongo params substitute into the structured
spec, which has no injection surface. Code:
[`backend/app/query/params.py`](backend/app/query/params.py).

## Architecture
```
Keycloak (OIDC) ──token──> FastAPI API ──> Connectors ──> shared Postgres / Mongo
                                │  │            │
                     metadata DB │  │ Redis     └─ Layer 1 (RLS) + Layer 2 (firewall)
                    (Postgres)   │  └─ Celery workers (scheduled refreshes)
                                 └─ audit log, RBAC (viewer/editor/admin)
```
Stack: FastAPI · SQLAlchemy · sqlglot · psycopg · pymongo · Celery/Redis ·
React + Vite + ECharts · Keycloak. Deliberately few moving parts.

## Layout
```
backend/app/{auth,connectors,query,models,api,workers}   # API + isolation core
backend/tests/isolation/                                 # the security gate (CI)
db/bootstrap/                                            # RLS policies + seed data
keycloak/realm-export.json                              # dev realm, 2 tenants
frontend/src/{auth,api,pages}                           # React query editor
docs/BUILD_PROMPT.md                                    # reusable build spec
docker-compose.yml
```

## Run it locally
```bash
cp .env.example .env
# generate a Fernet key and paste into CREDENTIALS_ENCRYPTION_KEY:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build
```
- API: http://localhost:8000  (`/health`, `/docs`)
- Frontend: http://localhost:5173
- Keycloak: http://localhost:8080  (admin/admin) — realm `analytics`,
  users `analyst-a` / `analyst-b` (password `password`), tenants `tenant-a` /
  `tenant-b`.
- The shared `data-db` is seeded so both tenants share the `forms`/`submissions`
  tables — log in as each user and confirm you only see your tenant's rows.

## Tests — the security gate
```bash
cd backend && pip install -r requirements.txt
python -m pytest tests/isolation -q          # firewall + mongo guard (no DB needed)
# Layer-1 RLS integration test (needs a bootstrapped DB):
TEST_PG_DSN="postgresql://analytics_reader:change-me@localhost:5433/shared_app" \
  python -m pytest tests/isolation/test_rls_integration.py -q
```
CI runs `tests/isolation` on every push — these prove malicious hand-written
queries cannot cross tenants. Treat a failure here as a release blocker.

## Roadmap (scaffold → product)
Implemented: auth + tenant resolution; Postgres/Mongo connectors with both
guardrail layers; query firewall; run + save-query API; **tenant-scoped result
cache** (`app/cache.py`); **visualizations** (table/line/bar/pie/area/counter/
pivot via ECharts); **dashboards** with a widget grid; **saved-query parameters**
(`{{param}}` typed inputs, bind-bound — see below); **dashboard-level filters**
that feed every widget; **CSV/JSON export**; **schedules wired to Celery beat**
(`beat` service enqueues refreshes that warm the cache); RBAC
(viewer/editor/admin); audit log; isolation tests (incl. cache-isolation and
parameter-injection); Docker Compose; seed data.

Next: per-schedule cron honouring (the scaffold refreshes all enabled schedules
on each beat tick), saved-visualization editor UI, and Redash→platform
transition notes.

## Out of scope (v1, keeping it light)
Alerting/anomaly detection, large connector catalog (Postgres + Mongo only),
Python/R data sources, public unauthenticated dashboards, full Redash API parity.
