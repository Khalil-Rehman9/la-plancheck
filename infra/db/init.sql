-- Runs once on first container start (docker-entrypoint-initdb.d).
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS geo;

-- pgvector is optional until the Phase 4 "ask the code" index. The default dev database is the
-- stock postgis/postgis image, which does not ship it; the pgvector-enabled image in
-- infra/db/Dockerfile does. Skip quietly when the extension is not installed.
DO $$
BEGIN
  CREATE EXTENSION IF NOT EXISTS vector;
EXCEPTION
  WHEN OTHERS THEN
    RAISE NOTICE 'pgvector is not installed in this image; skipping (needed from Phase 4 only)';
END
$$;
