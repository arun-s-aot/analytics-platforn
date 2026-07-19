# Build Prompt — Lightweight Multitenant Analytics Platform ("Redash-lite")

## Role & Goal
You are a senior full-stack engineer. Build a **lightweight, self-hostable analytics
platform** comparable to Redash but leaner and purpose-built for a **multitenant SaaS**
where many tenants share the same databases. Users authenticate via our existing
**Keycloak** (OIDC). Every tenant's rows live in shared tables that carry a
**tenant key column**. The platform must let analysts write standard queries and build
dashboards, while **guaranteeing that a user can never read another tenant's data** —
even through hand-written SQL.

Optimize for: security-by-default tenant isolation, small operational footprint, and a
clean query → visualization → dashboard flow. Do **not** rebuild all of Redash; ship the
80% that matters.

## Non-negotiable Requirement: Tenant Isolation ("the guardrail")
This is the core of the product. Treat it as a security boundary, not a feature.

- Each authenticated user resolves to exactly one `tenant_key` (see Auth below).
- Every query executed against any data source **must** be scoped to that user's
  `tenant_key`. This must hold for raw SQL, saved queries, scheduled refreshes, and
  dashboard loads.
- Use **defense in depth** — at least two independent layers so a bug in one does not
  leak data:

  **Layer 1 — Database-enforced (primary, PostgreSQL):**
  Use PostgreSQL **Row-Level Security (RLS)**. Connect with a dedicated **read-only,
  non-superuser, RLS-not-bypassing** role. Before running any user query, set a
  per-transaction session variable, e.g. `SET LOCAL app.current_tenant = '<tenant_key>'`,
  and rely on RLS policies (`USING (tenant_key = current_setting('app.current_tenant'))`)
  on every multitenant table. Provide migration/bootstrap SQL that creates these policies.
  RLS is the source of truth for isolation — the query text cannot escape it.

  **Layer 2 — Query firewall (validation/rewrite, all sources):**
  Parse every SQL statement with a SQL AST library (e.g. **sqlglot**). Reject anything
  that is not a single read-only `SELECT`/CTE: no `INSERT/UPDATE/DELETE/DDL`, no multiple
  statements, no `COPY`, no `pg_read_file`, no `SET`/`RESET` by the user, no calls to
  functions on a denylist. Optionally inject a `tenant_key = :tenant` predicate on
  referenced multitenant tables as a secondary check. Enforce a mandatory `LIMIT`,
  `statement_timeout`, and max-rows cap on the connection.

  **For MongoDB (no RLS):** never accept raw JS/`$where`/`mapReduce`/aggregation with
  `$function`. Accept only a constrained find/aggregate spec; the connector **always**
  prepends/merges a `{ tenantKey: <tenant> }` `$match`/filter that the user cannot remove
  or override. Use a read-only Mongo user scoped to the analytics DBs.

- Tenant-key column/field name must be **configurable per data source and per
  table/collection** (e.g. `tenant_key`, `tenant_id`, `tenantKey`), because our schemas
  vary. Ship sane defaults.
- Fail closed: if the tenant key cannot be resolved, or a referenced table has no
  configured tenant column and isn't explicitly marked "global/shared", **refuse to run**.
- Add automated tests proving cross-tenant leakage is impossible (see Acceptance).

## Authentication & Multitenancy (Keycloak / OIDC)
- Integrate **Keycloak** via standard OIDC Authorization Code + PKCE. Validate JWTs
  against the realm JWKS; support token refresh and logout.
- Resolve `tenant_key` from a **configurable JWT claim** (e.g. `tenant_key`, a group, or
  the realm/client). Support a mapping config so we can point it at whatever claim our
  Keycloak issues. Reject tokens with no resolvable tenant.
- Map Keycloak **roles** to platform roles (see RBAC). Never trust a tenant value sent by
  the client body/query string — only from the verified token.
- Support service-account / machine tokens for scheduled refreshes that still carry a
  tenant context.

## Feature Scope (Redash-like, but lighter)
1. **Data sources**: connect **multiple PostgreSQL and MongoDB** instances. Encrypted
   credential storage. Test-connection. Read-only enforced. Per-source tenant-column map.
2. **Query editor**: write SQL (Postgres) / query spec (Mongo), run, see tabular results,
   save, version, parameterize (`{{param}}` with typed inputs). Schema browser (tables/
   columns) that only shows what the tenant can see.
3. **Visualizations**: table, line, bar, pie, area, counter/single-stat, pivot. Configure
   from a query result set.
4. **Dashboards**: arrange multiple visualizations in a grid; dashboard-level filters/
   parameters; share within tenant (respecting RBAC).
5. **Scheduling & caching**: refresh saved queries on a schedule (cron-like); cache last
   result with TTL; manual refresh. Scheduled runs execute under the owning tenant's
   context.
6. **RBAC** (per tenant): at least `viewer`, `editor`, `admin`. Editors create queries/
   dashboards; viewers consume; admins manage data sources & members. Object-level
   sharing within a tenant. No cross-tenant sharing, ever.
7. **Audit log**: record who ran what query, against which source, with which tenant
   context, and row counts — for security review.
8. **Export**: CSV/JSON download of a result set (still tenant-scoped).

Explicitly **out of scope** (keep it light): alerting/anomaly detection, a huge connector
catalog (Postgres + Mongo only for v1), Python/R data-source, public unauthenticated
dashboard sharing, and full Redash API compatibility.

## Suggested Architecture & Stack (adjust if you have a better justification)
- **Backend**: Python **FastAPI** (async) or Node/**NestJS** — pick one and be consistent.
  Query execution workers separate from the API (a task queue: Celery/RQ or BullMQ) so
  long queries don't block the API.
- **Metadata store**: PostgreSQL (platform's own DB: users, tenants, data sources,
  queries, dashboards, schedules, audit).
- **Cache/queue**: Redis (result cache + job broker).
- **Frontend**: React + TypeScript, a component lib (e.g. Mantine/AntD), a charting lib
  (ECharts or Recharts), a SQL editor (Monaco/CodeMirror).
- **Packaging**: Docker Compose for local + a Helm chart or compose file for deploy.
  Keep the number of moving parts minimal (that's the "lighter than Redash" mandate).

## Data Model (platform metadata — sketch, refine as needed)
- `tenants(id, tenant_key, name, ...)`
- `users(id, keycloak_sub, email, ...)` and `tenant_memberships(user_id, tenant_id, role)`
- `data_sources(id, tenant_id NULLABLE for shared, type, encrypted_config,
  tenant_column_map JSONB, is_shared)`
- `queries(id, tenant_id, data_source_id, name, text, params, owner_id, ...)`
- `query_results(id, query_id, data_hash, rows_ref, ran_at, tenant_id)`
- `visualizations(id, query_id, type, options)`
- `dashboards(id, tenant_id, name, layout)` + `dashboard_widgets(...)`
- `schedules(id, query_id, cron, enabled)`
- `audit_log(id, user_id, tenant_id, action, data_source_id, statement, row_count, at)`
Note: even the platform's own metadata tables must be filtered by `tenant_id` in every
query path — apply the same discipline internally.

## Security Requirements
- Read-only DB roles for all connected sources; least privilege.
- Encrypt data-source secrets at rest (e.g. Fernet/KMS); never log them.
- Enforce `statement_timeout`, max rows, and result-size caps.
- CSRF/CORS locked down; secure cookies; JWT signature + audience + expiry validation.
- All isolation logic covered by tests; add a CI job that runs the leakage test suite.
- Parameter substitution must be bind-parameter based (no string interpolation into SQL).

## Deliverables
1. Running app via `docker compose up` with seed data: 2+ tenants sharing tables, sample
   Postgres + Mongo sources, and a Keycloak realm export for local dev.
2. Backend API + query workers with the two-layer guardrail implemented.
3. React frontend: login (Keycloak), data-source admin, query editor, visualizations,
   dashboards, scheduling.
4. RLS bootstrap SQL + tenant-column mapping config.
5. README: architecture, how isolation is enforced, how to configure the Keycloak claim
   and tenant-column map, and a "Redash → this platform" transition note.
6. Test suite, prominently including cross-tenant isolation tests.

## Acceptance Criteria (must all pass)
- A user from Tenant A can build queries/dashboards over shared Postgres and Mongo
  sources and sees **only** Tenant A rows.
- With a deliberately malicious hand-written query (e.g. `WHERE 1=1`, `OR tenant_key <> …`,
  `UNION`, subqueries, comment tricks, multi-statement, `SET ROLE`, Mongo `$where`), the
  platform **still** returns only the caller's tenant rows or rejects the query — proven
  by automated tests.
- Removing/omitting the tenant claim from a token causes queries to be refused, not run
  broadly.
- Scheduled refreshes and cached results are tenant-correct.
- Postgres **and** MongoDB sources both work end to end.
- RBAC prevents viewers from editing and blocks any cross-tenant object access.
- App runs with a small footprint (API, worker, Redis, metadata DB, frontend) — no heavy
  BI engine dependency.

## Build Approach
Work in vertical slices and keep it runnable at each step:
1. Auth + tenant resolution from Keycloak.
2. Postgres connector with RLS + query firewall + isolation tests (prove leakage is
   impossible before adding features).
3. Query editor + results + saving.
4. Mongo connector with the same guardrail model.
5. Visualizations → dashboards.
6. Scheduling, caching, audit log, RBAC, exports.
7. Docker Compose, seed data, docs.
Explain the isolation design in the README and call out every place tenant scoping is
enforced.
