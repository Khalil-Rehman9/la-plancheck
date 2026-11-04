-- 0001_app.sql: application tables (jobs, reports, accounts, credits, usage).
-- Written with the AppDb placeholders: {{SCHEMA}} bare schema name, {{S}} table prefix
-- ("app." on Postgres, "app_" on SQLite), {{JSON}}, {{TS}}, {{AUTOINC}}. Index names are never
-- schema-qualified (an index lives in its table's schema), so they carry a literal app_ prefix.
CREATE SCHEMA IF NOT EXISTS {{SCHEMA}};
CREATE TABLE IF NOT EXISTS {{S}}schema_migrations (version TEXT PRIMARY KEY, applied_at {{TS}} NOT NULL);
CREATE TABLE IF NOT EXISTS {{S}}accounts (user_id TEXT PRIMARY KEY, email TEXT, auth_mode TEXT NOT NULL,
  created_at {{TS}} NOT NULL, credits INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS {{S}}jobs (job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, status TEXT NOT NULL,
  progress_step TEXT, progress_pct INTEGER NOT NULL DEFAULT 0, progress_message TEXT,
  input {{JSON}} NOT NULL, error {{JSON}}, storage_key TEXT NOT NULL, sha256 TEXT NOT NULL,
  created_at {{TS}} NOT NULL, updated_at {{TS}} NOT NULL, heartbeat_at {{TS}}, attempts INTEGER NOT NULL DEFAULT 0,
  credit_consumed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS app_jobs_user_created ON {{S}}jobs (user_id, created_at);
CREATE TABLE IF NOT EXISTS {{S}}reports (job_id TEXT PRIMARY KEY, schema_version TEXT NOT NULL, report {{JSON}} NOT NULL, created_at {{TS}} NOT NULL);
CREATE TABLE IF NOT EXISTS {{S}}usage_events (id INTEGER PRIMARY KEY {{AUTOINC}}, user_id TEXT NOT NULL, job_id TEXT, kind TEXT NOT NULL,
  model TEXT, input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0,
  created_at {{TS}} NOT NULL);
CREATE TABLE IF NOT EXISTS {{S}}credit_ledger (id INTEGER PRIMARY KEY {{AUTOINC}}, user_id TEXT NOT NULL, delta INTEGER NOT NULL,
  reason TEXT NOT NULL, stripe_event_id TEXT, job_id TEXT, created_at {{TS}} NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS app_credit_ledger_event ON {{S}}credit_ledger (stripe_event_id);
