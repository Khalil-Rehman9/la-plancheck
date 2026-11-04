"""The repository test suite, run once per dialect (``test_db_sqlite.py`` / ``test_db_postgres.py``).

Subclasses provide the ``db`` fixture (a migrated :class:`AppDb`).
"""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest

from lapc_api.db import (
    AccountsRepo,
    AppDb,
    JobsRepo,
    UsageRepo,
    applied_versions,
    migrate,
    normalise_json,
    parse_ts,
    split_statements,
)


def _create(jobs: JobsRepo, job_id: str, user: str = "u1", **extra: Any) -> Any:
    return jobs.create(
        job_id,
        user,
        {"filename": f"{job_id}.pdf", "size_bytes": 12, "nested": {"a": [1, 2]}, **extra},
        f"jobs/{job_id}/source.pdf",
        "deadbeef",
    )


class DbSuite:
    """Dialect-neutral repository behaviour."""

    def test_rewrite_placeholders(self, db: AppDb) -> None:
        sql = (
            "SELECT * FROM {{S}}jobs WHERE job_id = ? AND x {{JSON}} {{TS}} {{AUTOINC}} {{SCHEMA}}"
        )
        out = db.rewrite(sql)
        if db.dialect == "postgres":
            assert out.startswith(f"SELECT * FROM {db.schema}.jobs WHERE job_id = %s")
            assert "JSONB TIMESTAMPTZ GENERATED ALWAYS AS IDENTITY" in out
        else:
            assert out.startswith(f"SELECT * FROM {db.schema}_jobs WHERE job_id = ?")
            assert "TEXT TEXT AUTOINCREMENT" in out
        assert out.endswith(db.schema)

    def test_migrate_is_idempotent(self, db: AppDb) -> None:
        assert applied_versions(db) == ["0001_app"]
        assert migrate(db) == []
        assert applied_versions(db) == ["0001_app"]
        for table in ("accounts", "jobs", "reports", "usage_events", "credit_ledger"):
            assert db.fetchall(f"SELECT * FROM {{{{S}}}}{table}") == []

    def test_split_statements(self) -> None:
        parts = split_statements(
            "-- c\nCREATE TABLE a (x INT); -- trailing\nCREATE INDEX i ON a (x);\n"
        )
        assert parts == ["CREATE TABLE a (x INT)", "CREATE INDEX i ON a (x)"]

    def test_jobs_create_get_list(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        assert jobs.get("missing") is None
        created = _create(jobs, "j1")
        assert created.status == "queued" and created.progress_step == "queued"
        row = jobs.get("j1")
        assert row is not None and row.input == created.input and row.sha256 == "deadbeef"
        assert row.input["nested"] == {"a": [1, 2]}  # JSON decoded in both dialects
        assert row.created_at.tzinfo is not None and row.heartbeat_at is None
        _create(jobs, "j2")
        _create(jobs, "j3", user="u2")
        listed = jobs.list_for_user("u1", limit=10)
        assert [j.job_id for j in listed] == ["j2", "j1"]
        assert [j.job_id for j in jobs.list_for_user("u1", limit=1)] == ["j2"]
        assert jobs.list_for_user("nobody") == []

    def test_jobs_progress_status_error(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        _create(jobs, "j1")
        jobs.set_progress("j1", "extract", 30, "Reading")
        row = jobs.get("j1")
        assert row is not None
        assert (row.progress_step, row.progress_pct, row.progress_message) == (
            "extract",
            30,
            "Reading",
        )
        assert row.heartbeat_at is not None
        jobs.set_status("j1", "running")
        assert jobs.get("j1").status == "running"  # type: ignore[union-attr]
        before = jobs.get("j1").heartbeat_at  # type: ignore[union-attr]
        jobs.heartbeat("j1")
        assert jobs.get("j1").heartbeat_at >= before  # type: ignore[union-attr, operator]
        jobs.set_error("j1", "geocode_failed", "no fixture")
        row = jobs.get("j1")
        assert row is not None and row.status == "failed" and row.progress_step == "failed"
        assert row.error == {"code": "geocode_failed", "message": "no fixture"}

    def test_claim_is_idempotent(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        assert jobs.claim("missing") == "missing"
        _create(jobs, "j1")
        assert jobs.claim("j1") == "claimed"
        row = jobs.get("j1")
        assert row is not None and row.status == "running" and row.attempts == 1
        assert jobs.claim("j1") == "running"  # fresh heartbeat -> another worker holds it
        assert jobs.claim("j1", stale_after_s=0) == "claimed"  # stale heartbeat -> re-claimed
        assert jobs.get("j1").attempts == 2  # type: ignore[union-attr]
        jobs.save_report("j1", {"ok": True}, "2.0")
        assert jobs.claim("j1") == "done"
        assert jobs.get("j1").attempts == 2  # type: ignore[union-attr]

    def test_reports_save_and_get(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        _create(jobs, "j1")
        assert jobs.get_report("j1") is None
        report = {"job_id": "j1", "findings": [{"id": "f-001", "limit": 5000.0}], "x": None}
        jobs.save_report("j1", report, "2.0")
        assert jobs.get_report("j1") == report
        row = jobs.get("j1")
        assert row is not None and row.status == "done" and row.progress_pct == 100
        jobs.save_report("j1", {"job_id": "j1", "v": 2}, "2.0")  # upsert
        assert jobs.get_report("j1") == {"job_id": "j1", "v": 2}
        stored = db.fetchone("SELECT schema_version FROM {{S}}reports WHERE job_id = ?", ("j1",))
        assert stored == {"schema_version": "2.0"}

    def test_accounts_and_credit_ledger_idempotency(self, db: AppDb) -> None:
        accounts = AccountsRepo(db)
        assert accounts.credits("u1") == 0
        account = accounts.get_or_create("u1", email="a@b.test", auth_mode="clerk")
        assert (
            account["user_id"] == "u1"
            and account["email"] == "a@b.test"
            and account["credits"] == 0
        )
        assert accounts.get_or_create("u1", email="new@b.test")["email"] == "new@b.test"
        assert accounts.add_credits("u1", 2, "checkout", stripe_event_id="evt_1") is True
        assert accounts.add_credits("u1", 2, "checkout", stripe_event_id="evt_1") is False
        assert accounts.credits("u1") == 2
        assert accounts.add_credits("u1", 1, "manual") is True
        assert accounts.add_credits("u1", 1, "manual") is True  # no event id: not deduplicated
        assert accounts.credits("u1") == 4
        ledger = accounts.ledger("u1")
        assert [row["delta"] for row in ledger] == [2, 1, 1]
        assert ledger[0]["stripe_event_id"] == "evt_1" and ledger[1]["stripe_event_id"] is None

    def test_consume_and_refund_credit(self, db: AppDb) -> None:
        accounts = AccountsRepo(db)
        jobs = JobsRepo(db)
        assert accounts.consume_credit("u1", "j1") is False  # no account / no credit
        accounts.add_credits("u1", 1, "checkout", stripe_event_id="evt_2")
        with db.transaction() as tx:
            assert accounts.consume_credit("u1", "j1", executor=tx) is True
            jobs.create(
                "j1", "u1", {"filename": "a.pdf"}, "k", "s", credit_consumed=True, executor=tx
            )
        assert accounts.credits("u1") == 0
        assert accounts.consume_credit("u1", "j2") is False
        assert accounts.refund_credit("nope") is False
        assert accounts.refund_credit("j1") is True
        assert accounts.refund_credit("j1") is False  # only once
        assert accounts.credits("u1") == 1
        assert jobs.get("j1").credit_consumed is False  # type: ignore[union-attr]
        reasons = [row["reason"] for row in accounts.ledger("u1")]
        assert reasons == ["checkout", "job", "refund"]

    def test_transaction_rolls_back_on_error(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        with pytest.raises(RuntimeError):
            with db.transaction() as tx:
                jobs.create("j1", "u1", {"filename": "a"}, "k", "s", executor=tx)
                raise RuntimeError("boom")
        assert jobs.get("j1") is None

    def test_usage_events(self, db: AppDb) -> None:
        usage = UsageRepo(db)
        usage.record(
            "u1",
            "j1",
            "vision",
            model="claude-sonnet-5-5",
            input_tokens=10,
            output_tokens=5,
            cost_usd=0.01,
        )
        usage.record(
            "u1",
            "j1",
            "summary",
            model="claude-opus-5-5",
            input_tokens=20,
            output_tokens=7,
            cost_usd=0.02,
        )
        usage.record("u1", None, "summary", model=None)
        rows = usage.for_job("j1")
        assert [r["kind"] for r in rows] == ["vision", "summary"]
        assert rows[0]["input_tokens"] == 10 and rows[1]["cost_usd"] == pytest.approx(0.02)
        assert len(usage.for_user("u1")) == 3
        assert parse_ts(rows[0]["created_at"]).tzinfo is not None

    def test_concurrent_writes_from_two_threads(self, db: AppDb) -> None:
        jobs = JobsRepo(db)
        errors: list[BaseException] = []

        def worker(prefix: str) -> None:
            try:
                for index in range(15):
                    job_id = f"{prefix}-{index}"
                    _create(jobs, job_id, user=prefix)
                    jobs.set_progress(job_id, "extract", index, "step")
                    with db.transaction() as tx:
                        tx.execute(
                            "UPDATE {{S}}jobs SET progress_message = ? WHERE job_id = ?",
                            (f"tx {index}", job_id),
                        )
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(p,)) for p in ("a", "b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert len(jobs.list_for_user("a", limit=100)) == 15
        assert len(jobs.list_for_user("b", limit=100)) == 15
        assert jobs.get("b-14").progress_message == "tx 14"  # type: ignore[union-attr]

    def test_json_and_timestamp_helpers(self, db: AppDb) -> None:
        assert normalise_json(json.dumps({"a": 1})) == {"a": 1}
        assert normalise_json({"a": 1}) == {"a": 1}
        assert normalise_json(None) is None
        assert parse_ts("2026-11-04T18:00:00Z").isoformat() == "2026-11-04T18:00:00+00:00"
        assert db.fetchone("SELECT COUNT(*) AS n FROM {{S}}jobs") == {"n": 0}
