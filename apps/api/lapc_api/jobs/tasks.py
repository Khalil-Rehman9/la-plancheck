"""Celery task ``lapc.plancheck.run`` (section 6.2).

Idempotent: :func:`~lapc_api.jobs.pipeline.execute_job` returns early when the job row is already
``done`` or ``running`` with a fresh heartbeat (< 10 min), otherwise marks it ``running``, bumps
``attempts`` and runs the pipeline; every progress callback refreshes the heartbeat.
:class:`TransientJobError` (database unreachable, row not visible yet) is retried with backoff.

The worker process builds one :class:`ReportContext` lazily (:func:`get_worker_context`);
:func:`set_worker_context` overrides it so an in-process test worker shares the TestClient's
SQLite file, storage directory and fixture store.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from ..services.feasibility import ReportContext
from ..settings import get_settings
from .celery_app import celery_app
from .pipeline import TransientJobError, execute_job

log = logging.getLogger(__name__)

_worker_ctx: ReportContext | None = None
_worker_lock = threading.Lock()


def get_worker_context() -> ReportContext:
    """The worker's :class:`ReportContext` (built from ``get_settings()`` on first use)."""
    global _worker_ctx
    with _worker_lock:
        if _worker_ctx is None:
            _worker_ctx = ReportContext.from_settings(get_settings(), with_runner=False)
        return _worker_ctx


def set_worker_context(ctx: ReportContext | None) -> None:
    """Override (or with ``None`` reset) the worker context."""
    global _worker_ctx
    with _worker_lock:
        _worker_ctx = ctx


@celery_app.task(
    bind=True,
    name="lapc.plancheck.run",
    autoretry_for=(TransientJobError,),
    retry_backoff=True,
    max_retries=3,
)
def run_plancheck_job(self: Any, job_id: str) -> dict[str, Any]:
    """Run the pipeline for ``job_id`` and return a small status dict."""
    log.info("task %s running job %s (request %s)", self.name, job_id, self.request.id)
    row = execute_job(job_id, get_worker_context())
    return {"job_id": row.job_id, "status": row.status, "attempts": row.attempts}
