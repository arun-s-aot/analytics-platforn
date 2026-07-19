-- Seed data for local dev: two tenants sharing the same tables.
-- Demonstrates that RLS + the forced tenant GUC keep tenants apart.

CREATE TABLE IF NOT EXISTS forms (
  id          serial PRIMARY KEY,
  tenant_key  text NOT NULL,
  name        text NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
  id          serial PRIMARY KEY,
  tenant_key  text NOT NULL,
  form_id     int  NOT NULL,
  status      text NOT NULL,
  created_at  timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS country_codes (
  code text PRIMARY KEY,
  name text NOT NULL
);

INSERT INTO forms (tenant_key, name) VALUES
  ('tenant-a', 'Intake Form'),
  ('tenant-a', 'Consent Form'),
  ('tenant-b', 'Onboarding Form');

INSERT INTO submissions (tenant_key, form_id, status) VALUES
  ('tenant-a', 1, 'completed'),
  ('tenant-a', 1, 'open'),
  ('tenant-a', 2, 'completed'),
  ('tenant-b', 3, 'open'),
  ('tenant-b', 3, 'completed');

INSERT INTO country_codes (code, name) VALUES
  ('CA', 'Canada'), ('US', 'United States')
ON CONFLICT DO NOTHING;
