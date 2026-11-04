"""The repository suite on SQLite (one file per test under ``tmp_path``)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from lapc_api_db_suite import DbSuite
from lapc_api_testhelpers import make_settings

from lapc_api.db import AppDb, AppDbError, connect, migrate


class TestDbSqlite(DbSuite):
    @pytest.fixture
    def db(self, tmp_path: Path) -> Iterator[AppDb]:
        db = AppDb("sqlite", path=tmp_path / "nested" / "app.sqlite3")
        migrate(db)
        yield db
        db.drop_all()

    def test_sqlite_connection_rules(self, db: AppDb) -> None:
        with db.connection() as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
            assert conn.isolation_level is None
        with db.connection() as a, db.connection() as b:
            assert a is not b  # one connection per operation, never shared

    def test_drop_all_removes_only_prefixed_tables(self, db: AppDb) -> None:
        db.drop_all()
        with sqlite3.connect(str(db.path)) as conn:
            names = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert not any(n.startswith("app_") for n in names)
        migrate(db)  # usable again


def test_connect_sqlite_creates_parent_dir(tmp_path: Path) -> None:
    settings = make_settings(app_db="sqlite", app_sqlite_path=tmp_path / "deep" / "x.sqlite3")
    db = connect(settings)
    assert db.dialect == "sqlite" and settings.app_db_resolved == "sqlite"
    migrate(db)
    assert (tmp_path / "deep" / "x.sqlite3").is_file()


def test_connect_auto_falls_back_to_sqlite_when_postgres_unreachable(tmp_path: Path) -> None:
    settings = make_settings(
        app_db="auto",
        database_url="postgresql://lapc:lapc@127.0.0.1:1/lapc",
        app_sqlite_path=tmp_path / "auto.sqlite3",
    )
    db = connect(settings)
    assert db.dialect == "sqlite" and settings.app_db_resolved == "sqlite"


def test_connect_postgres_unreachable_raises(tmp_path: Path) -> None:
    settings = make_settings(
        app_db="postgres", database_url="postgresql://lapc:lapc@127.0.0.1:1/lapc"
    )
    db = connect(settings)
    assert db.dialect == "postgres"
    with pytest.raises(AppDbError):
        db.fetchall("SELECT 1")


def test_appdb_argument_validation(tmp_path: Path) -> None:
    with pytest.raises(AppDbError):
        AppDb("postgres")
    with pytest.raises(AppDbError):
        AppDb("sqlite")
    with pytest.raises(AppDbError):
        AppDb("sqlite", path=tmp_path / "x", schema="bad name; drop")
    assert "sqlite" in repr(AppDb("sqlite", path=tmp_path / "x"))
