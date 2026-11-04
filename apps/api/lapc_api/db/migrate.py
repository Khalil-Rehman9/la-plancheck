"""Apply ``migrations/NNNN_*.sql`` in order, recording each in ``{{S}}schema_migrations``.

Idempotent: versions already recorded are skipped, every statement uses ``IF NOT EXISTS``, and
the bootstrap (schema + ``schema_migrations`` table) runs on every call. Statements are split on
``;`` at the end of a line; ``--`` comments are stripped first. ``CREATE SCHEMA`` statements are
dropped for SQLite (its ``{{S}}`` prefix is part of the table name).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from .connection import AppDb, utcnow_iso

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_COMMENT_RE = re.compile(r"--[^\n]*")
_SPLIT_RE = re.compile(r";[ \t]*$", re.MULTILINE)

_BOOTSTRAP = (
    "CREATE SCHEMA IF NOT EXISTS {{SCHEMA}}",
    "CREATE TABLE IF NOT EXISTS {{S}}schema_migrations "
    "(version TEXT PRIMARY KEY, applied_at {{TS}} NOT NULL)",
)


def split_statements(sql: str) -> list[str]:
    """Strip ``--`` comments and split ``sql`` on ``;`` at the end of a line."""
    cleaned = _COMMENT_RE.sub("", sql)
    return [part.strip() for part in _SPLIT_RE.split(cleaned) if part.strip()]


def migration_files(migrations_dir: Path = MIGRATIONS_DIR) -> list[Path]:
    """The ``NNNN_*.sql`` files in version order."""
    return sorted(p for p in migrations_dir.glob("*.sql") if re.match(r"\d{4}_", p.name))


def _skip_for_dialect(statement: str, db: AppDb) -> bool:
    return db.dialect == "sqlite" and statement.upper().startswith("CREATE SCHEMA")


def applied_versions(db: AppDb) -> list[str]:
    """Versions recorded in ``schema_migrations`` (empty before the first migrate)."""
    rows = db.fetchall("SELECT version FROM {{S}}schema_migrations ORDER BY version")
    return [str(row["version"]) for row in rows]


def migrate(db: AppDb, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply every pending migration; returns the versions applied by this call."""
    for statement in _BOOTSTRAP:
        if not _skip_for_dialect(statement, db):
            db.execute(statement)
    done = set(applied_versions(db))
    applied: list[str] = []
    for path in migration_files(migrations_dir):
        version = path.stem
        if version in done:
            continue
        statements = [
            s
            for s in split_statements(path.read_text(encoding="utf-8"))
            if not _skip_for_dialect(s, db)
        ]
        with db.transaction() as tx:
            for statement in statements:
                tx.execute(statement)
            tx.execute(
                "INSERT INTO {{S}}schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, utcnow_iso()),
            )
        log.info("applied migration %s (%d statements) on %s", version, len(statements), db)
        applied.append(version)
    return applied
