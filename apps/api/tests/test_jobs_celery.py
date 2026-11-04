"""Celery-mode jobs against a real Redis broker (``redis://.../1``) with an in-process worker.

Skipped cleanly when Redis is unreachable (``REDIS_URL=redis://localhost:1/0`` must skip).
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE, isolated_settings, redis_available

from lapc_api.db import JobsRepo
from lapc_api.main import create_app
from lapc_api.schemas import PlanCheckReport

_BASE = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
REDIS_TEST_URL = _BASE.rsplit("/", 1)[0] + "/1" if _BASE.count("/") >= 3 else _BASE + "/1"

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(
        not redis_available(REDIS_TEST_URL), reason=f"Redis not reachable at {REDIS_TEST_URL}"
    ),
]


@pytest.fixture(scope="module")
def celery_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, Any]]:
    import redis
    from celery.contrib.testing.worker import start_worker

    from lapc_api.jobs import tasks
    from lapc_api.jobs.celery_app import celery_app, configure_celery

    redis.Redis.from_url(REDIS_TEST_URL).flushdb()
    configure_celery(REDIS_TEST_URL)
    tmp = tmp_path_factory.mktemp("celery")
    settings = isolated_settings(tmp, jobs_mode="celery", redis_url=REDIS_TEST_URL)
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = app.state.ctx
        tasks.set_worker_context(ctx)
        try:
            with start_worker(
                celery_app, perform_ping_check=False, loglevel="warning", shutdown_timeout=30
            ):
                yield client, ctx
        finally:
            tasks.set_worker_context(None)


def _wait(client: TestClient, job_id: str, timeout: float = 120.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/plancheck/jobs/{job_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.25)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


def _upload(client: TestClient, path: Path, **form: str) -> Any:
    data = {"address": GETTY_HOUSE, "project_type": "single_family", "include_summary": "false"}
    data.update(form)
    return client.post(
        "/plancheck/jobs",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data=data,
    )


def test_health_reports_celery(celery_client: tuple[TestClient, Any]) -> None:
    client, _ = celery_client
    assert client.get("/health").json()["jobs_mode"] == "celery"


def test_celery_job_matches_inline_report(
    celery_client: tuple[TestClient, Any], synth_dir: Path, tmp_path: Path
) -> None:
    client, ctx = celery_client
    created = _upload(client, synth_dir / "single_family_01.pdf")
    assert created.status_code == 202, created.text
    job_id = created.json()["job_id"]
    body = _wait(client, job_id)
    assert body["status"] == "done", body["error"]
    report = PlanCheckReport.model_validate(body["report"])
    assert len(report.sheets) >= 3 and len(report.facts) >= 8 and len(report.findings) >= 5
    for finding in report.findings:
        assert finding.rule_id and finding.citation.section and isinstance(finding.sheet_refs, list)
    assert client.get(f"/plancheck/jobs/{job_id}/report.pdf").status_code == 200
    assert client.get(f"/plancheck/jobs/{job_id}/sheets/1.png").status_code == 200
    row = JobsRepo(ctx.db).get(job_id)
    assert row is not None and row.attempts == 1 and row.heartbeat_at is not None

    inline_settings = isolated_settings(tmp_path)
    with TestClient(create_app(inline_settings)) as inline:
        inline_created = _upload(inline, synth_dir / "single_family_01.pdf")
        inline_body = _wait(inline, inline_created.json()["job_id"])
    inline_report = PlanCheckReport.model_validate(inline_body["report"])
    assert inline_report.facts == report.facts
    assert inline_report.findings == report.findings
    assert inline_report.markups == report.markups
    assert inline_report.stats == report.stats


def test_task_redelivery_is_idempotent(
    celery_client: tuple[TestClient, Any], synth_dir: Path
) -> None:
    from lapc_api.jobs.tasks import run_plancheck_job

    client, ctx = celery_client
    created = _upload(client, synth_dir / "duplex_01.pdf")
    job_id = created.json()["job_id"]
    body = _wait(client, job_id)
    assert body["status"] == "done", body["error"]
    before = JobsRepo(ctx.db).get(job_id)
    assert before is not None and before.attempts == 1
    result = run_plancheck_job.apply(args=[job_id]).get()  # re-delivery, in process
    assert result == {"job_id": job_id, "status": "done", "attempts": 1}
    after = JobsRepo(ctx.db).get(job_id)
    assert after is not None and after.attempts == 1 and after.updated_at == before.updated_at
    assert client.get(f"/plancheck/jobs/{job_id}").json()["report"] == body["report"]


def test_celery_failure_path(celery_client: tuple[TestClient, Any], synth_dir: Path) -> None:
    client, _ = celery_client
    created = _upload(client, synth_dir / "duplex_01.pdf", address="1 Nowhere St, Los Angeles, CA")
    body = _wait(client, created.json()["job_id"])
    assert body["status"] == "failed" and body["error"]["code"] == "geocode_failed"
