"""``LAPC_VISION_BACKEND=auto`` with a key but an unreachable Anthropic API: the job still completes."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import claude_agent_sdk
import httpx
import pytest
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE, isolated_settings

from lapc_api.db import UsageRepo
from lapc_api.main import create_app
from lapc_api.schemas import PlanCheckReport
from lapc_api.settings import Settings
from lapc_extract import ClaudeVisionBackend


class FailingMessages:
    def __init__(self) -> None:
        self.calls = 0

    def create(self, **kwargs: Any) -> Any:
        self.calls += 1
        raise anthropic.APIConnectionError(
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        )


class FakeAnthropic:
    def __init__(self) -> None:
        self.messages = FailingMessages()


@pytest.fixture
def vision_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, FakeAnthropic, Any]]:
    fake = FakeAnthropic()
    settings = isolated_settings(tmp_path, anthropic_api_key="sk-test", vision_backend="auto")
    assert settings.vision_backend_resolved == "claude"

    def factory(s: Settings) -> ClaudeVisionBackend:
        return ClaudeVisionBackend(
            api_key=s.anthropic_api_key or "", model=s.vision_model, client=fake
        )

    async def failing_query(*, prompt: str, options: Any = None, **_: Any) -> Any:
        raise RuntimeError("Claude Code CLI not available offline")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(claude_agent_sdk, "query", failing_query)
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.ctx.vision_backend_factory = factory
        yield client, fake, app.state.ctx


def _wait(client: TestClient, job_id: str, timeout: float = 120.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/plancheck/jobs/{job_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_vision_unavailable_falls_back_per_sheet(
    vision_client: tuple[TestClient, FakeAnthropic, Any], synth_dir: Path
) -> None:
    client, fake, ctx = vision_client
    assert client.get("/health").json()["vision_backend"] == "claude"
    created = client.post(
        "/plancheck/jobs",
        files={
            "file": (
                "single_family_02.pdf",  # perturbed set: an illegible dimension makes extraction ask the backend
                (synth_dir / "single_family_02.pdf").read_bytes(),
                "application/pdf",
            )
        },
        data={"address": GETTY_HOUSE, "project_type": "single_family"},
    )
    assert created.status_code == 202, created.text
    body = _wait(client, created.json()["job_id"])
    assert body["status"] == "done", body["error"]
    report = PlanCheckReport.model_validate(body["report"])
    assert fake.messages.calls >= 1
    assert report.extraction.backend == "claude"
    assert report.extraction.vision_model == "claude-sonnet-5-5"
    assert any(
        "vision backend unavailable for page" in w and "APIConnectionError" in w
        for w in report.extraction.warnings
    )
    assert any("vision backend unavailable" in w for w in report.warnings)
    assert len(report.findings) >= 5 and report.facts
    assert (
        report.usage.input_tokens == 0
        and report.usage.output_tokens == 0
        and report.usage.cost_usd == 0.0
    )
    # the summary writer also degraded to the template, with its own warning
    assert report.summary is not None and report.summary.generated_by == "template"
    assert any("Claude summary unavailable" in w for w in report.warnings)
    rows = UsageRepo(ctx.db).for_job(report.job_id)
    assert [r["kind"] for r in rows] == ["vision"]
    assert (
        rows[0]["input_tokens"] == 0
        and rows[0]["cost_usd"] == 0.0
        and rows[0]["model"] == "claude-sonnet-5-5"
    )


def test_vision_backend_factory_can_return_none(tmp_path: Path) -> None:
    from lapc_api.jobs.pipeline import resolve_backend
    from lapc_api.services.feasibility import ReportContext

    settings = isolated_settings(tmp_path, vision_backend="deterministic")
    ctx = ReportContext.from_settings(settings, with_runner=False)
    ctx.vision_backend_factory = lambda s: None
    assert resolve_backend(ctx).name == "deterministic"
    ctx.settings.vision_backend = "claude"
    ctx.settings.anthropic_api_key = "sk-test"
    assert resolve_backend(ctx).name == "claude"
