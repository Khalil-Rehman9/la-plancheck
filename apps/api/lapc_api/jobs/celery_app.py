"""The Celery application for plan-check jobs (section 6.2).

Worker entrypoint (``make worker``)::

    celery -A lapc_api.jobs.celery_app worker --loglevel=info --concurrency=2

with the same environment as the API (``LAPC_JOBS_MODE=celery``, ``REDIS_URL``, ``LAPC_APP_DB``,
``LAPC_STORAGE_DIR`` or the S3 variables, ``LAPC_DATA_MODE`` ...). The worker builds its own
:class:`~lapc_api.services.feasibility.ReportContext` once (see :mod:`lapc_api.jobs.tasks`).

``celery_app`` is built from ``get_settings().redis_url`` at import; :func:`configure_celery`
re-points the broker and result backend (tests call it with ``redis://localhost:6379/1``).
"""

from __future__ import annotations

from celery import Celery

from ..settings import get_settings

TASK_MODULES: tuple[str, ...] = ("lapc_api.jobs.tasks",)


def configure_celery(redis_url: str, app: Celery | None = None) -> Celery:
    """Point ``app`` (default: :data:`celery_app`) at ``redis_url`` for broker and results."""
    target = app if app is not None else celery_app
    target.conf.update(
        broker_url=redis_url,
        result_backend=redis_url,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        result_expires=24 * 3600,
    )
    return target


celery_app = Celery("lapc", include=list(TASK_MODULES))
configure_celery(get_settings().redis_url, celery_app)

__all__ = ["TASK_MODULES", "celery_app", "configure_celery"]
