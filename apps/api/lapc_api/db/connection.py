"""The application database wrapper (``PHASE2_CONTRACTS.md`` section 6.3).

One :class:`AppDb` wraps a connection *factory* for either Postgres (``psycopg``) or SQLite.
SQL is written once with ``?`` placeholders and the ``{{S}}`` table prefix; the wrapper rewrites
it per dialect:

* ``?`` -> ``%s`` (Postgres only),
* ``{{S}}`` -> ``app.`` (Postgres) / ``app_`` (SQLite) - or the overridden schema name,
* ``{{SCHEMA}}`` -> the bare schema name,
* DDL types ``{{JSON}}`` -> ``JSONB`` / ``TEXT``, ``{{TS}}`` -> ``TIMESTAMPTZ`` / ``TEXT``,
  ``{{AUTOINC}}`` -> ``GENERATED ALWAYS AS IDENTITY`` / ``AUTOINCREMENT``.

Connections are opened per operation (SQLite: ``timeout=30``, ``isolation_level=None``,
``check_same_thread=False``, WAL journal and a 30 s busy timeout; Postgres:
``connect_timeout=2``, autocommit), so the inline runner's worker thread and the request thread
never share a connection. :meth:`AppDb.transaction` opens one connection with an explicit
``BEGIN IMMEDIATE`` / ``BEGIN`` and commits (or rolls back) at the end.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from ..settings import Settings

log = logging.getLogger(__name__)

Dialect = Literal["postgres", "sqlite"]
Params = tuple[Any, ...] | list[Any]

DEFAULT_SCHEMA = "app"
POSTGRES_CONNECT_TIMEOUT_S = 2
SQLITE_TIMEOUT_S = 30
SQLITE_BUSY_TIMEOUT_MS = 30_000

_DDL_TOKENS: dict[Dialect, dict[str, str]] = {
    "postgres": {
        "{{JSON}}": "JSONB",
        "{{TS}}": "TIMESTAMPTZ",
        "{{AUTOINC}}": "GENERATED ALWAYS AS IDENTITY",
    },
    "sqlite": {"{{JSON}}": "TEXT", "{{TS}}": "TEXT", "{{AUTOINC}}": "AUTOINCREMENT"},
}


class AppDbError(RuntimeError):
    """The application database is misconfigured or unreachable."""


def utcnow_iso() -> str:
    """The current UTC time as an ISO 8601 string (the format every ``{{TS}}`` column stores)."""
    return datetime.now(UTC).isoformat()


def parse_ts(value: Any) -> datetime:
    """A ``{{TS}}`` value (ISO string from SQLite, ``datetime`` from Postgres) as an aware datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def normalise_json(value: Any) -> Any:
    """A ``{{JSON}}`` column value as Python data (Postgres returns it decoded, SQLite as text)."""
    if value is None or isinstance(value, dict | list):
        return value
    return json.loads(value)


def _normalise_row(row: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if isinstance(value, datetime):
            value = (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()
        out[key] = value
    return out


class _Executor:
    """Execute/fetch helpers bound to one open connection (used inside transactions)."""

    def __init__(self, db: AppDb, conn: Any) -> None:
        self._db = db
        self._conn = conn

    def execute(self, sql: str, params: Params = ()) -> int:
        """Run ``sql`` and return the affected row count (``-1`` when unknown)."""
        cursor = self._conn.execute(self._db.rewrite(sql), tuple(params))
        return cursor.rowcount if cursor.rowcount is not None else -1

    def fetchone(self, sql: str, params: Params = ()) -> dict[str, Any] | None:
        """Run ``sql`` and return the first row as a dict (or ``None``)."""
        cursor = self._conn.execute(self._db.rewrite(sql), tuple(params))
        row = cursor.fetchone()
        return _normalise_row(row) if row is not None else None

    def fetchall(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        """Run ``sql`` and return every row as a dict."""
        cursor = self._conn.execute(self._db.rewrite(sql), tuple(params))
        return [_normalise_row(row) for row in cursor.fetchall()]


class AppDb:
    """Connection factory plus dialect-aware SQL rewriting for the application tables."""

    def __init__(
        self,
        dialect: Dialect,
        *,
        url: str | None = None,
        path: str | Path | None = None,
        schema: str = DEFAULT_SCHEMA,
    ) -> None:
        if dialect == "postgres" and not url:
            raise AppDbError("AppDb(postgres) needs a database url")
        if dialect == "sqlite" and path is None:
            raise AppDbError("AppDb(sqlite) needs a file path")
        if not schema.replace("_", "").isalnum():
            raise AppDbError(f"invalid schema name {schema!r}")
        self.dialect: Dialect = dialect
        self.url = url
        self.path = Path(path) if path is not None else None
        self.schema = schema

    def __repr__(self) -> str:
        target = self.url if self.dialect == "postgres" else str(self.path)
        return f"AppDb({self.dialect}, {target!r}, schema={self.schema!r})"

    # ------------------------------------------------------------------ SQL rewriting

    @property
    def table_prefix(self) -> str:
        """``app.`` on Postgres, ``app_`` on SQLite (with the configured schema name)."""
        return f"{self.schema}." if self.dialect == "postgres" else f"{self.schema}_"

    def rewrite(self, sql: str) -> str:
        """Replace the placeholders of the module docstring for this dialect."""
        out = sql.replace("{{S}}", self.table_prefix).replace("{{SCHEMA}}", self.schema)
        for token, replacement in _DDL_TOKENS[self.dialect].items():
            out = out.replace(token, replacement)
        if self.dialect == "postgres":
            out = out.replace("?", "%s")
        return out

    # ------------------------------------------------------------------ connections

    def _connect(self) -> Any:
        if self.dialect == "sqlite":
            assert self.path is not None
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.path),
                timeout=SQLITE_TIMEOUT_S,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
            return conn
        assert self.url is not None
        try:
            return psycopg.connect(
                self.url,
                connect_timeout=POSTGRES_CONNECT_TIMEOUT_S,
                autocommit=True,
                row_factory=dict_row,
            )
        except psycopg.OperationalError as exc:
            raise AppDbError(f"cannot connect to Postgres: {exc}") from exc

    @contextmanager
    def connection(self) -> Iterator[Any]:
        """One raw connection, closed afterwards (per-operation rule)."""
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def execute(self, sql: str, params: Params = ()) -> int:
        """Run one statement on its own connection; returns the affected row count."""
        with self.connection() as conn:
            return _Executor(self, conn).execute(sql, params)

    def fetchone(self, sql: str, params: Params = ()) -> dict[str, Any] | None:
        """Run one query on its own connection; first row as a dict or ``None``."""
        with self.connection() as conn:
            return _Executor(self, conn).fetchone(sql, params)

    def fetchall(self, sql: str, params: Params = ()) -> list[dict[str, Any]]:
        """Run one query on its own connection; every row as a dict."""
        with self.connection() as conn:
            return _Executor(self, conn).fetchall(sql, params)

    @contextmanager
    def transaction(self) -> Iterator[_Executor]:
        """One connection with an explicit transaction (``BEGIN IMMEDIATE`` on SQLite)."""
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE" if self.dialect == "sqlite" else "BEGIN")
            try:
                yield _Executor(self, conn)
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # ------------------------------------------------------------------ maintenance

    def drop_all(self) -> None:
        """Drop the schema (Postgres) or every ``{{S}}`` table (SQLite); used by tests."""
        if self.dialect == "postgres":
            self.execute("DROP SCHEMA IF EXISTS {{SCHEMA}} CASCADE")
            return
        rows = self.fetchall(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE ? ESCAPE '\\'",
            (f"{self.schema}\\_%",),
        )
        for row in rows:
            self.execute(f"DROP TABLE IF EXISTS {row['name']}")


def probe_postgres(url: str, timeout_s: int = POSTGRES_CONNECT_TIMEOUT_S) -> bool:
    """``True`` when a connection to ``url`` succeeds within ``timeout_s`` seconds."""
    try:
        with psycopg.connect(url, connect_timeout=timeout_s, autocommit=True) as conn:
            conn.execute("SELECT 1")
        return True
    except (psycopg.Error, OSError) as exc:
        log.info("Postgres at %s not reachable (%s)", url.split("@")[-1], type(exc).__name__)
        return False


def connect(settings: Settings, *, schema: str = DEFAULT_SCHEMA) -> AppDb:
    """Build the :class:`AppDb` for ``settings`` (probing Postgres in ``auto`` mode).

    Records the chosen dialect on ``settings.app_db_resolved`` so ``GET /health`` can report it.
    """
    mode = settings.app_db
    if mode == "auto":
        mode = "postgres" if probe_postgres(settings.database_url) else "sqlite"
    if mode == "postgres":
        db = AppDb("postgres", url=settings.database_url, schema=schema)
    else:
        settings.app_sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        db = AppDb("sqlite", path=settings.app_sqlite_path, schema=schema)
    settings.app_db_resolved = db.dialect
    return db
