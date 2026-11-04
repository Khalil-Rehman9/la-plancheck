"""CLI: ``python -m lapc_api.db migrate [--url postgresql://... | --sqlite path]``.

Without options the target follows the environment (``LAPC_APP_DB`` / ``DATABASE_URL`` /
``LAPC_APP_SQLITE_PATH``, with the ``auto`` probe). Prints the versions applied by this run and the
full list afterwards; exit code 0 on success, 2 when the database is unreachable.
"""

from __future__ import annotations

import argparse
import logging
import sys

from ..settings import Settings
from .connection import AppDb, AppDbError, connect
from .migrate import applied_versions, migrate


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m lapc_api.db")
    sub = parser.add_subparsers(dest="command", required=True)
    mig = sub.add_parser("migrate", help="apply pending migrations")
    target = mig.add_mutually_exclusive_group()
    target.add_argument("--url", help="Postgres URL (overrides DATABASE_URL / LAPC_APP_DB)")
    target.add_argument("--sqlite", help="SQLite file path (overrides LAPC_APP_DB)")
    mig.add_argument("--schema", default="app", help="schema / table prefix (default app)")
    mig.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    try:
        if args.url:
            db = AppDb("postgres", url=args.url, schema=args.schema)
        elif args.sqlite:
            db = AppDb("sqlite", path=args.sqlite, schema=args.schema)
        else:
            db = connect(Settings(), schema=args.schema)
        applied = migrate(db)
        versions = applied_versions(db)
    except AppDbError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{db.dialect}: applied {applied or 'nothing'}; versions present: {versions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
