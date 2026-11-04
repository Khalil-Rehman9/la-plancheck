"""Job runners (section 6.2): run the pipeline in a thread (inline) or enqueue it on Celery."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Protocol, runtime_checkable

from ..db import JobRecord
from ..services.feasibility import ReportContext
from ..settings import Settings
from .pipeline import execute_job

log = logging.getLogger(__name__)


@runtime_checkable
class JobRunner(Protocol):
    """Anything that takes a queued job id and gets :func:`execute_job` run for it."""

    name: str

    def submit(self, job_id: str) -> None:
        """Schedule the job."""
        ...


class InlineRunner:
    """Run jobs on a small thread pool inside the API process (dev-lite, tests)."""

    name = "inline"

    def __init__(self, ctx: ReportContext, max_workers: int = 2) -> None:
        self.ctx = ctx
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="lapc-job"
        )
        self._futures: dict[str, Future[JobRecord]] = {}
        self._lock = threading.Lock()

    def submit(self, job_id: str) -> None:
        """Run :func:`execute_job` for ``job_id`` on the pool."""
        future = self._executor.submit(execute_job, job_id, self.ctx)
        with self._lock:
            self._futures[job_id] = future
        future.add_done_callback(lambda f: self._log_outcome(job_id, f))

    def _log_outcome(self, job_id: str, future: Future[JobRecord]) -> None:
        exc = future.exception()
        if exc is not None:
            log.error("job %s crashed outside the pipeline: %s", job_id, exc)

    def wait(self, job_id: str, timeout: float | None = None) -> JobRecord | None:
        """Block until the job's thread finished (tests); ``None`` for unknown ids."""
        with self._lock:
            future = self._futures.get(job_id)
        return future.result(timeout=timeout) if future is not None else None

    def shutdown(self, wait: bool = True) -> None:
        """Stop accepting work."""
        self._executor.shutdown(wait=wait, cancel_futures=not wait)


class CeleryRunner:
    """Enqueue ``lapc.plancheck.run`` on the Redis broker; a ``celery`` worker runs it."""

    name = "celery"

    def __init__(self, app: Any | None = None) -> None:
        from .celery_app import celery_app

        self.app = app or celery_app

    def submit(self, job_id: str) -> None:
        """``run_plancheck_job.delay(job_id)``."""
        from .tasks import run_plancheck_job

        run_plancheck_job.apply_async(args=[job_id], task_id=f"plancheck-{job_id}")


def select_runner(settings: Settings, ctx: ReportContext) -> JobRunner:
    """``InlineRunner`` for ``LAPC_JOBS_MODE=inline``, ``CeleryRunner`` for ``celery``."""
    if settings.jobs_mode == "celery":
        return CeleryRunner()
    return InlineRunner(ctx)
