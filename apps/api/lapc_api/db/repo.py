"""Repositories over the application tables: jobs/reports, accounts/credits, usage events.

Every method opens its own connection through :class:`~lapc_api.db.connection.AppDb` unless an
``executor`` (an open transaction from :meth:`AppDb.transaction`) is passed, which lets the job
creation consume a credit and insert the job row atomically. JSON columns are written as
``json.dumps`` strings and read back with :func:`normalise_json`.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

import psycopg

from .connection import AppDb, normalise_json, parse_ts, utcnow_iso

#: Heartbeat age after which a ``running`` job is considered abandoned and may be re-claimed.
STALE_HEARTBEAT_S = 600


class SqlExecutor(Protocol):
    """What the repositories need: :class:`AppDb` itself or an open transaction."""

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> int: ...

    def fetchone(
        self, sql: str, params: tuple[Any, ...] | list[Any] = ()
    ) -> dict[str, Any] | None: ...

    def fetchall(
        self, sql: str, params: tuple[Any, ...] | list[Any] = ()
    ) -> list[dict[str, Any]]: ...


_INTEGRITY_ERRORS: tuple[type[Exception], ...] = (sqlite3.IntegrityError, psycopg.IntegrityError)


@dataclass
class JobRecord:
    """One row of ``{{S}}jobs`` with JSON columns decoded."""

    job_id: str
    user_id: str
    status: str
    progress_step: str | None
    progress_pct: int
    progress_message: str | None
    input: dict[str, Any]
    error: dict[str, Any] | None
    storage_key: str
    sha256: str
    created_at: datetime
    updated_at: datetime
    heartbeat_at: datetime | None
    attempts: int
    credit_consumed: bool
    extra: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> JobRecord:
        """Decode one database row."""
        return cls(
            job_id=str(row["job_id"]),
            user_id=str(row["user_id"]),
            status=str(row["status"]),
            progress_step=row.get("progress_step"),
            progress_pct=int(row.get("progress_pct") or 0),
            progress_message=row.get("progress_message"),
            input=normalise_json(row["input"]) or {},
            error=normalise_json(row.get("error")),
            storage_key=str(row["storage_key"]),
            sha256=str(row["sha256"]),
            created_at=parse_ts(row["created_at"]),
            updated_at=parse_ts(row["updated_at"]),
            heartbeat_at=parse_ts(row["heartbeat_at"]) if row.get("heartbeat_at") else None,
            attempts=int(row.get("attempts") or 0),
            credit_consumed=bool(row.get("credit_consumed")),
        )


class JobsRepo:
    """``{{S}}jobs`` and ``{{S}}reports``."""

    def __init__(self, db: AppDb) -> None:
        self.db = db

    def create(
        self,
        job_id: str,
        user_id: str,
        input: dict[str, Any],
        storage_key: str,
        sha256: str,
        *,
        credit_consumed: bool = False,
        executor: SqlExecutor | None = None,
    ) -> JobRecord:
        """Insert a ``queued`` job row and return it."""
        now = utcnow_iso()
        (executor or self.db).execute(
            "INSERT INTO {{S}}jobs (job_id, user_id, status, progress_step, progress_pct, "
            "progress_message, input, error, storage_key, sha256, created_at, updated_at, "
            "heartbeat_at, attempts, credit_consumed) VALUES (?, ?, 'queued', 'queued', 0, "
            "'Queued', ?, NULL, ?, ?, ?, ?, NULL, 0, ?)",
            (
                job_id,
                user_id,
                json.dumps(input),
                storage_key,
                sha256,
                now,
                now,
                1 if credit_consumed else 0,
            ),
        )
        return JobRecord(
            job_id=job_id,
            user_id=user_id,
            status="queued",
            progress_step="queued",
            progress_pct=0,
            progress_message="Queued",
            input=input,
            error=None,
            storage_key=storage_key,
            sha256=sha256,
            created_at=parse_ts(now),
            updated_at=parse_ts(now),
            heartbeat_at=None,
            attempts=0,
            credit_consumed=credit_consumed,
        )

    def get(self, job_id: str, executor: SqlExecutor | None = None) -> JobRecord | None:
        """The job row or ``None``."""
        row = (executor or self.db).fetchone("SELECT * FROM {{S}}jobs WHERE job_id = ?", (job_id,))
        return JobRecord.from_row(row) if row else None

    def list_for_user(self, user_id: str, limit: int = 20) -> list[JobRecord]:
        """The user's jobs, newest first."""
        rows = self.db.fetchall(
            "SELECT * FROM {{S}}jobs WHERE user_id = ? ORDER BY created_at DESC, job_id LIMIT ?",
            (user_id, int(limit)),
        )
        return [JobRecord.from_row(row) for row in rows]

    def set_status(self, job_id: str, status: str) -> None:
        """Change ``status`` and touch ``updated_at``."""
        self.db.execute(
            "UPDATE {{S}}jobs SET status = ?, updated_at = ? WHERE job_id = ?",
            (status, utcnow_iso(), job_id),
        )

    def set_progress(self, job_id: str, step: str, pct: int, message: str) -> None:
        """Record the pipeline step (and refresh the heartbeat)."""
        now = utcnow_iso()
        self.db.execute(
            "UPDATE {{S}}jobs SET progress_step = ?, progress_pct = ?, progress_message = ?, "
            "updated_at = ?, heartbeat_at = ? WHERE job_id = ?",
            (step, int(pct), message, now, now, job_id),
        )

    def heartbeat(self, job_id: str) -> None:
        """Refresh ``heartbeat_at`` (the worker is alive)."""
        self.db.execute(
            "UPDATE {{S}}jobs SET heartbeat_at = ? WHERE job_id = ?", (utcnow_iso(), job_id)
        )

    def set_error(self, job_id: str, code: str, message: str) -> None:
        """Mark the job ``failed`` with a :class:`~lapc_api.schemas.JobError` payload."""
        now = utcnow_iso()
        self.db.execute(
            "UPDATE {{S}}jobs SET status = 'failed', progress_step = 'failed', error = ?, "
            "updated_at = ? WHERE job_id = ?",
            (json.dumps({"code": code, "message": message}), now, job_id),
        )

    def claim(self, job_id: str, *, stale_after_s: int = STALE_HEARTBEAT_S) -> str:
        """Try to take the job for processing (idempotent re-delivery guard).

        Returns ``"done"`` when the job already finished, ``"running"`` when another worker holds
        it with a fresh heartbeat, ``"missing"`` when there is no such job, else ``"claimed"``
        after marking it ``running`` and bumping ``attempts``.
        """
        with self.db.transaction() as tx:
            job = self.get(job_id, executor=tx)
            if job is None:
                return "missing"
            if job.status == "done":
                return "done"
            if job.status == "running" and job.heartbeat_at is not None:
                age = (parse_ts(utcnow_iso()) - job.heartbeat_at).total_seconds()
                if age < stale_after_s:
                    return "running"
            now = utcnow_iso()
            tx.execute(
                "UPDATE {{S}}jobs SET status = 'running', progress_step = 'ingest', "
                "progress_pct = 1, progress_message = 'Starting', updated_at = ?, "
                "heartbeat_at = ?, attempts = attempts + 1, error = NULL WHERE job_id = ?",
                (now, now, job_id),
            )
        return "claimed"

    def save_report(self, job_id: str, report: dict[str, Any], schema_version: str) -> None:
        """Upsert the report JSON and mark the job ``done``."""
        now = utcnow_iso()
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM {{S}}reports WHERE job_id = ?", (job_id,))
            tx.execute(
                "INSERT INTO {{S}}reports (job_id, schema_version, report, created_at) "
                "VALUES (?, ?, ?, ?)",
                (job_id, schema_version, json.dumps(report), now),
            )
            tx.execute(
                "UPDATE {{S}}jobs SET status = 'done', progress_step = 'done', progress_pct = 100, "
                "progress_message = 'Done', updated_at = ?, heartbeat_at = ? WHERE job_id = ?",
                (now, now, job_id),
            )

    def get_report(self, job_id: str) -> dict[str, Any] | None:
        """The stored report JSON or ``None``."""
        row = self.db.fetchone("SELECT report FROM {{S}}reports WHERE job_id = ?", (job_id,))
        return normalise_json(row["report"]) if row else None


class AccountsRepo:
    """``{{S}}accounts`` and ``{{S}}credit_ledger``."""

    def __init__(self, db: AppDb) -> None:
        self.db = db

    def get_or_create(
        self,
        user_id: str,
        *,
        email: str | None = None,
        auth_mode: str = "none",
        executor: SqlExecutor | None = None,
    ) -> dict[str, Any]:
        """The account row, created with zero credits when missing."""
        ex = executor or self.db
        row = ex.fetchone("SELECT * FROM {{S}}accounts WHERE user_id = ?", (user_id,))
        if row is not None:
            if email and row.get("email") != email:
                ex.execute("UPDATE {{S}}accounts SET email = ? WHERE user_id = ?", (email, user_id))
                row["email"] = email
            return row
        now = utcnow_iso()
        try:
            ex.execute(
                "INSERT INTO {{S}}accounts (user_id, email, auth_mode, created_at, credits) "
                "VALUES (?, ?, ?, ?, 0)",
                (user_id, email, auth_mode, now),
            )
        except _INTEGRITY_ERRORS:
            pass  # created concurrently
        return ex.fetchone("SELECT * FROM {{S}}accounts WHERE user_id = ?", (user_id,)) or {}

    def credits(self, user_id: str) -> int:
        """Available credits (0 for unknown users)."""
        row = self.db.fetchone("SELECT credits FROM {{S}}accounts WHERE user_id = ?", (user_id,))
        return int(row["credits"]) if row else 0

    def add_credits(
        self,
        user_id: str,
        delta: int,
        reason: str,
        *,
        stripe_event_id: str | None = None,
        job_id: str | None = None,
    ) -> bool:
        """Grant (or remove) credits with a ledger row; ``False`` when the Stripe event was seen."""
        try:
            with self.db.transaction() as tx:
                if stripe_event_id is not None:
                    seen = tx.fetchone(
                        "SELECT id FROM {{S}}credit_ledger WHERE stripe_event_id = ?",
                        (stripe_event_id,),
                    )
                    if seen is not None:
                        return False
                self.get_or_create(user_id, executor=tx)
                tx.execute(
                    "INSERT INTO {{S}}credit_ledger (user_id, delta, reason, stripe_event_id, "
                    "job_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, int(delta), reason, stripe_event_id, job_id, utcnow_iso()),
                )
                tx.execute(
                    "UPDATE {{S}}accounts SET credits = credits + ? WHERE user_id = ?",
                    (int(delta), user_id),
                )
        except _INTEGRITY_ERRORS:
            return False  # the unique index on stripe_event_id caught a concurrent duplicate
        return True

    def consume_credit(
        self, user_id: str, job_id: str, *, executor: SqlExecutor | None = None
    ) -> bool:
        """Take one credit for ``job_id``; ``False`` (and no change) when none is available."""
        if executor is None:
            with self.db.transaction() as tx:
                return self.consume_credit(user_id, job_id, executor=tx)
        self.get_or_create(user_id, executor=executor)
        changed = executor.execute(
            "UPDATE {{S}}accounts SET credits = credits - 1 WHERE user_id = ? AND credits > 0",
            (user_id,),
        )
        if changed != 1:
            return False
        executor.execute(
            "INSERT INTO {{S}}credit_ledger (user_id, delta, reason, stripe_event_id, job_id, "
            "created_at) VALUES (?, -1, 'job', NULL, ?, ?)",
            (user_id, job_id, utcnow_iso()),
        )
        return True

    def refund_credit(self, job_id: str) -> bool:
        """Give back the credit consumed for ``job_id`` (once); ``False`` when nothing to refund."""
        with self.db.transaction() as tx:
            consumed = tx.fetchone(
                "SELECT user_id FROM {{S}}credit_ledger WHERE job_id = ? AND reason = 'job'",
                (job_id,),
            )
            if consumed is None:
                return False
            refunded = tx.fetchone(
                "SELECT id FROM {{S}}credit_ledger WHERE job_id = ? AND reason = 'refund'",
                (job_id,),
            )
            if refunded is not None:
                return False
            user_id = str(consumed["user_id"])
            tx.execute(
                "INSERT INTO {{S}}credit_ledger (user_id, delta, reason, stripe_event_id, job_id, "
                "created_at) VALUES (?, 1, 'refund', NULL, ?, ?)",
                (user_id, job_id, utcnow_iso()),
            )
            tx.execute(
                "UPDATE {{S}}accounts SET credits = credits + 1 WHERE user_id = ?", (user_id,)
            )
            tx.execute(
                "UPDATE {{S}}jobs SET credit_consumed = 0, updated_at = ? WHERE job_id = ?",
                (utcnow_iso(), job_id),
            )
        return True

    def ledger(self, user_id: str) -> list[dict[str, Any]]:
        """The user's ledger rows, oldest first."""
        return self.db.fetchall(
            "SELECT * FROM {{S}}credit_ledger WHERE user_id = ? ORDER BY id", (user_id,)
        )


class UsageRepo:
    """``{{S}}usage_events``: one row per model call group (``vision`` / ``summary``)."""

    def __init__(self, db: AppDb) -> None:
        self.db = db

    def record(
        self,
        user_id: str,
        job_id: str | None,
        kind: str,
        *,
        model: str | None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """Insert one usage row."""
        self.db.execute(
            "INSERT INTO {{S}}usage_events (user_id, job_id, kind, model, input_tokens, "
            "output_tokens, cost_usd, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                job_id,
                kind,
                model,
                int(input_tokens),
                int(output_tokens),
                float(cost_usd),
                utcnow_iso(),
            ),
        )

    def for_job(self, job_id: str) -> list[dict[str, Any]]:
        """Usage rows of one job, oldest first."""
        return self.db.fetchall(
            "SELECT * FROM {{S}}usage_events WHERE job_id = ? ORDER BY id", (job_id,)
        )

    def for_user(self, user_id: str) -> list[dict[str, Any]]:
        """Usage rows of one user, oldest first."""
        return self.db.fetchall(
            "SELECT * FROM {{S}}usage_events WHERE user_id = ? ORDER BY id", (user_id,)
        )
