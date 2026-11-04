"""The repository suite on Postgres in a scratch schema ``app_test_<pid>`` (dropped afterwards)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from lapc_api_db_suite import DbSuite
from lapc_api_testhelpers import make_settings, postgres_available

from lapc_api.db import AppDb, applied_versions, connect, migrate

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://lapc:lapc@localhost:5432/lapc")
SCHEMA = f"app_test_{os.getpid()}"

pytestmark = [
    pytest.mark.postgis,
    pytest.mark.skipif(
        not postgres_available(DATABASE_URL), reason=f"Postgres not reachable at {DATABASE_URL}"
    ),
]


class TestDbPostgres(DbSuite):
    @pytest.fixture
    def db(self) -> Iterator[AppDb]:
        db = AppDb("postgres", url=DATABASE_URL, schema=SCHEMA)
        db.drop_all()
        migrate(db)
        yield db
        db.drop_all()

    def test_schema_and_index_names(self, db: AppDb) -> None:
        tables = {
            r["table_name"]
            for r in db.fetchall(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = ?", (SCHEMA,)
            )
        }
        assert tables == {
            "schema_migrations",
            "accounts",
            "jobs",
            "reports",
            "usage_events",
            "credit_ledger",
        }
        indexes = {
            r["indexname"]
            for r in db.fetchall("SELECT indexname FROM pg_indexes WHERE schemaname = ?", (SCHEMA,))
        }
        assert {"app_jobs_user_created", "app_credit_ledger_event"} <= indexes
        kinds = db.fetchall(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = ? AND table_name = 'jobs' AND column_name IN ('input', 'created_at')",
            (SCHEMA,),
        )
        assert {(r["column_name"], r["data_type"]) for r in kinds} == {
            ("input", "jsonb"),
            ("created_at", "timestamp with time zone"),
        }

    def test_scratch_schema_is_isolated_from_app(self, db: AppDb) -> None:
        assert db.table_prefix == f"{SCHEMA}."
        assert applied_versions(db) == ["0001_app"]


def test_connect_postgres_mode_and_auto_probe() -> None:
    explicit = connect(make_settings(app_db="postgres", database_url=DATABASE_URL))
    assert explicit.dialect == "postgres"
    settings = make_settings(app_db="auto", database_url=DATABASE_URL)
    auto = connect(settings)
    assert auto.dialect == "postgres" and settings.app_db_resolved == "postgres"
