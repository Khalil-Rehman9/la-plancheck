"""PostGIS schema for the catalogue: ``python -m lapc_geo.schema [--print] [--schema geo]``.

One table per loadable dataset (``geo.<key>``) with ``id serial``, ``source_id text``,
``attributes jsonb``, ``geom geometry(Geometry, 4326)`` + GIST index and a ``loaded_at`` stamp
(used to sweep rows that disappeared upstream after a full reload), plus
``geo.dataset_vintage`` and ``geo.load_progress`` (resumable loads).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import conninfo, sql

from .catalog import Catalog, load_catalog

DEFAULT_SCHEMA = "geo"
DEFAULT_DATABASE_URL = "postgresql://lapc:lapc@localhost:5433/lapc"


def database_url() -> str:
    """``DATABASE_URL`` or the docker-compose default."""
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def redact_url(url: str) -> str:
    """Return ``url`` with any password replaced by ``***`` so it can be logged or raised.

    Handles ``postgresql://user:secret@host:5432/db`` URLs and libpq ``key=value`` conninfo
    strings (``password=...``). Anything that cannot be parsed comes back as a fixed placeholder
    rather than leaking the original.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<unparseable connection string>"
    if parts.scheme and parts.netloc:
        if parts.password is None:
            return url
        host = parts.hostname or ""
        if ":" in host:  # IPv6 literal
            host = f"[{host}]"
        netloc = f"{parts.username or ''}:***@{host}"
        if parts.port is not None:
            netloc += f":{parts.port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    try:
        fields = conninfo.conninfo_to_dict(url)
    except psycopg.ProgrammingError:
        return "<unparseable connection string>"
    if "password" in fields:
        fields["password"] = "***"
    return " ".join(f"{k}={v}" for k, v in fields.items())


def _ident(name: str) -> str:
    if not name.replace("_", "").isalnum():
        raise ValueError(f"unsafe SQL identifier {name!r}")
    return name


def dataset_table_sql(key: str, schema: str = DEFAULT_SCHEMA) -> str:
    """DDL for one dataset table (idempotent)."""
    s, t = _ident(schema), _ident(key)
    return f"""
CREATE TABLE IF NOT EXISTS {s}.{t} (
    id          serial PRIMARY KEY,
    source_id   text,
    attributes  jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    geom        geometry(Geometry, 4326),
    loaded_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS {t}_source_id_key ON {s}.{t} (source_id);
CREATE INDEX IF NOT EXISTS {t}_geom_gist ON {s}.{t} USING GIST (geom);
""".strip()


def schema_sql(catalog: Catalog | None = None, schema: str = DEFAULT_SCHEMA) -> str:
    """Full DDL script for the catalogue (extension, schema, tables, vintage, progress)."""
    catalog = catalog or load_catalog()
    s = _ident(schema)
    parts = [
        "CREATE EXTENSION IF NOT EXISTS postgis;",
        f"CREATE SCHEMA IF NOT EXISTS {s};",
    ]
    parts.extend(dataset_table_sql(d.key, schema) for d in catalog.loadable)
    parts.append(
        f"""
CREATE TABLE IF NOT EXISTS {s}.dataset_vintage (
    dataset_key    text PRIMARY KEY,
    loaded_at      timestamptz NOT NULL DEFAULT now(),
    feature_count  integer NOT NULL DEFAULT 0,
    source_url     text
);
CREATE TABLE IF NOT EXISTS {s}.load_progress (
    dataset_key    text PRIMARY KEY,
    next_offset    integer NOT NULL DEFAULT 0,
    source_url     text,
    started_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
""".strip()
    )
    return "\n\n".join(parts) + "\n"


def connection_hint(url: str, exc: Exception) -> str:
    """Plain-English explanation of a failed connection to ``url`` (password redacted)."""
    text = str(exc).lower()
    where = redact_url(url)
    if "role" in text and "does not exist" in text:
        return (
            f"Could not connect to {where}: a Postgres server answered, but it has no 'lapc' role, "
            "so it is not the Docker database from docker-compose.yml. Another Postgres (Homebrew, "
            "Postgres.app) is probably answering on that port. Either stop it and run `make infra`, or "
            "start the Docker database on another port with `LAPC_DB_PORT=5433 make infra` and "
            "put that port in DATABASE_URL."
        )
    if "refused" in text or "failed" in text or "could not connect" in text:
        return (
            f"Could not connect to {where}: nothing answered. Start the database with "
            "`make infra` (Docker) first, or point DATABASE_URL at a running PostGIS."
        )
    return f"Could not connect to {where}: {exc}"


def apply_schema(
    url: str | None = None, catalog: Catalog | None = None, schema: str = DEFAULT_SCHEMA
) -> None:
    """Execute :func:`schema_sql` against ``url`` (``DATABASE_URL`` by default)."""
    ddl = schema_sql(catalog, schema)
    with psycopg.connect(url or database_url()) as conn:
        conn.execute(ddl)  # type: ignore[arg-type]
        conn.commit()


def drop_schema(url: str, schema: str) -> None:
    """``DROP SCHEMA ... CASCADE`` (test helper; refuses the default schema)."""
    if schema == DEFAULT_SCHEMA:
        raise ValueError("refusing to drop the production 'geo' schema")
    with psycopg.connect(url) as conn:
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        conn.commit()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: print or apply the schema."""
    parser = argparse.ArgumentParser(prog="python -m lapc_geo.schema", description=__doc__)
    parser.add_argument("--print", action="store_true", help="print the DDL instead of applying")
    parser.add_argument("--database-url", default=None, help="overrides DATABASE_URL")
    parser.add_argument("--schema", default=DEFAULT_SCHEMA)
    args = parser.parse_args(argv)
    catalog = load_catalog()
    if args.print:
        print(schema_sql(catalog, args.schema))
        return 0
    url = args.database_url or database_url()
    try:
        apply_schema(url, catalog, args.schema)
    except psycopg.OperationalError as exc:
        print(connection_hint(url, exc), file=sys.stderr)
        return 2
    print(
        f"schema {args.schema!r} ready ({len(catalog.loadable)} dataset tables) at {redact_url(url)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
