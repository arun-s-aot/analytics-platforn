-- Layer 1 of tenant isolation: PostgreSQL Row-Level Security.
--
-- Run this against every SHARED customer database that the analytics platform
-- reads from. It creates a read-only role that CANNOT bypass RLS and attaches a
-- policy to each multitenant table keyed off the `app.current_tenant` GUC that
-- the connector sets per transaction (see backend/app/connectors/postgres.py).
--
-- The query text a user writes is irrelevant: RLS filters rows at the engine.

-- 1) Read-only role used by the analytics connector. NOSUPERUSER + no BYPASSRLS.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_reader') THEN
    CREATE ROLE analytics_reader LOGIN PASSWORD 'change-me'
      NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END$$;

GRANT USAGE ON SCHEMA public TO analytics_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analytics_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analytics_reader;

-- 2) Example multitenant tables. Repeat this block per table that has a tenant
--    column. `submissions` and `forms` are illustrative; adapt names/columns.
ALTER TABLE submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE submissions FORCE ROW LEVEL SECURITY;   -- applies even to table owner
DROP POLICY IF EXISTS tenant_isolation ON submissions;
CREATE POLICY tenant_isolation ON submissions
  USING (tenant_key = current_setting('app.current_tenant', true));

ALTER TABLE forms ENABLE ROW LEVEL SECURITY;
ALTER TABLE forms FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON forms;
CREATE POLICY tenant_isolation ON forms
  USING (tenant_key = current_setting('app.current_tenant', true));

-- 3) Shared/global reference tables (no tenant column) stay readable to all.
--    e.g. country_codes -- leave RLS disabled or add an always-true policy.
