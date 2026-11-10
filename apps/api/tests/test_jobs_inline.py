"""End-to-end plan-check jobs through the TestClient with the inline runner."""

from __future__ import annotations

import io
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pypdf
import pytest
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE, isolated_settings, make_settings
from PIL import Image

from lapc_api.db import JobsRepo, UsageRepo
from lapc_api.jobs.pipeline import TransientJobError, execute_job, map_error
from lapc_api.main import create_app
from lapc_api.schemas import PLANCHECK_DISCLAIMER, PlanCheckReport
from lapc_api.services.plancheck import (
    PlanCheckError,
    detect_format,
    job_links,
    sheet_url,
    sniff_format,
    validate_site,
)
from lapc_extract import ExtractionError, UnsupportedFormat
from lapc_geo import GeocodeFailed, OutsideCityOfLA, ParcelNotFound


def _upload(client: TestClient, path: Path, **form: Any) -> Any:
    data = {"address": GETTY_HOUSE, "project_type": "single_family"}
    data.update({k: v for k, v in form.items() if v is not None})
    content_type = "application/pdf" if path.suffix == ".pdf" else "image/vnd.dxf"
    return client.post(
        "/plancheck/jobs", files={"file": (path.name, path.read_bytes(), content_type)}, data=data
    )


def _wait(
    client: TestClient, job_id: str, timeout: float = 120.0
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    deadline = time.time() + timeout
    seen: list[dict[str, Any]] = []
    while time.time() < deadline:
        response = client.get(f"/plancheck/jobs/{job_id}")
        assert response.status_code == 200, response.text
        body = response.json()
        seen.append({"status": body["status"], **body["progress"]})
        if body["status"] in ("done", "failed"):
            return body, seen
        time.sleep(0.15)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


@pytest.fixture(scope="module")
def done_job(
    client: TestClient, synth_dir: Path
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    created = _upload(client, synth_dir / "single_family_01.pdf")
    assert created.status_code == 202, created.text
    job_id = created.json()["job_id"]
    body, seen = _wait(client, job_id)
    return job_id, body, seen


@pytest.fixture(scope="module")
def report(done_job: tuple[str, dict[str, Any], list[dict[str, Any]]]) -> PlanCheckReport:
    assert done_job[1]["status"] == "done", done_job[1]["error"]
    return PlanCheckReport.model_validate(done_job[1]["report"])


def test_create_returns_202_with_links(client: TestClient, synth_dir: Path) -> None:
    response = _upload(client, synth_dir / "single_family_01.pdf", include_summary="false")
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["links"] == {"self": f"/plancheck/jobs/{body['job_id']}"}
    status, _ = _wait(client, body["job_id"])
    assert status["status"] == "done" and status["report"]["summary"] is None


def test_status_transitions(done_job: tuple[str, dict[str, Any], list[dict[str, Any]]]) -> None:
    job_id, body, seen = done_job
    assert body["status"] == "done" and body["error"] is None
    statuses = [s["status"] for s in seen]
    assert statuses[-1] == "done" and set(statuses) <= {"queued", "running", "done"}
    assert statuses == sorted(statuses, key=["queued", "running", "done"].index)
    pcts = [s["pct"] for s in seen]
    assert pcts == sorted(pcts) and pcts[-1] == 100
    assert body["progress"] == {"step": "done", "pct": 100, "message": "Done"}
    assert body["created_at"] <= body["updated_at"]
    assert body["links"] == job_links(make_settings(), job_id)
    assert body["input"]["filename"] == "single_family_01.pdf"
    assert body["input"]["content_type"] == "application/pdf" and body["input"]["size_bytes"] > 1000
    assert body["input"]["address"] == GETTY_HOUSE and body["input"]["apn"] is None
    assert body["input"]["project_type"] == "single_family"


def test_report_is_complete(report: PlanCheckReport, done_job: tuple[str, Any, Any]) -> None:
    job_id = done_job[0]
    assert report.job_id == job_id and report.schema_version == "2.0" and report.kind == "pre_check"
    assert report.disclaimer == PLANCHECK_DISCLAIMER
    assert report.source.format == "pdf" and report.source.page_count == len(report.sheets)
    assert (
        report.source.file_url == f"/plancheck/jobs/{job_id}/file"
        and len(report.source.sha256) == 64
    )
    assert len(report.sheets) >= 3 and len(report.facts) >= 8 and len(report.findings) >= 5
    for finding in report.findings:
        assert finding.rule_id and finding.citation.code in ("LAMC", "Gov. Code")
        assert isinstance(finding.sheet_refs, list)
        if finding.status in ("pass", "fail"):
            assert finding.sheet_refs, finding.rule_id
    assert {f.status for f in report.findings} >= {"pass", "fail"}
    assert report.feasibility.findings == report.findings
    assert (
        report.feasibility.proposal is not None
        and report.feasibility.proposal.source == "extraction"
    )
    assert report.stats.findings["pass"] + report.stats.findings["fail"] + report.stats.findings[
        "needs_info"
    ] + report.stats.findings["not_applicable"] == len(report.findings)
    assert report.stats.facts["ok"] + report.stats.facts["needs_info"] == len(report.facts)
    assert sum(report.stats.sheets_by_kind.values()) == len(report.sheets)
    assert report.extraction.backend == "deterministic" and report.extraction.vision_model is None
    assert (
        report.extraction.pipeline_version
        and report.extraction.confidence_thresholds["default"] == 0.6
    )
    assert report.usage.model_dump() == {
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
        "model": None,
    }
    assert report.links == {
        "json": f"/plancheck/jobs/{job_id}/report.json",
        "pdf": f"/plancheck/jobs/{job_id}/report.pdf",
        "file": f"/plancheck/jobs/{job_id}/file",
    }
    for sheet in report.sheets:
        assert (
            sheet.thumbnail_url == f"/plancheck/jobs/{job_id}/sheets/{sheet.page_index}.png?w=240"
        )
        assert sheet.raster_url == f"/plancheck/jobs/{job_id}/sheets/{sheet.page_index}.png"


def test_markups_reference_existing_findings_and_fit_sheets(report: PlanCheckReport) -> None:
    assert report.markups
    finding_ids = {f.finding_id for f in report.findings}
    sheets = {s.page_index: s for s in report.sheets}
    for markup in report.markups:
        assert markup.page_index in sheets
        sheet = sheets[markup.page_index]
        assert markup.coord_space == sheet.coord_space
        if markup.finding_id is not None:
            assert markup.finding_id in finding_ids
            assert markup.status == report.finding(markup.finding_id).status  # type: ignore[union-attr]
        points = (
            markup.coords if markup.kind == "polyline" else [markup.coords[:2], markup.coords[2:]]
        )
        for x, y in points:  # type: ignore[misc]
            assert 0 <= x <= sheet.width + 1e-6 and 0 <= y <= sheet.height + 1e-6
    assert [m.id for m in report.markups] == [
        f"m-{i:03d}" for i in range(1, len(report.markups) + 1)
    ]
    assert any(m.kind == "polyline" for m in report.markups)


def test_commonly_cited_are_not_findings(report: PlanCheckReport) -> None:
    assert report.commonly_cited
    rule_ids = {f.rule_id for f in report.findings}
    for correction in report.commonly_cited:
        assert correction.correction_id not in rule_ids
        assert correction.citation.code in ("LAMC", "Gov. Code")
        assert correction.review_status == "needs_verification"
    failed = {f.category for f in report.findings if f.status == "fail"}
    assert failed and any(c.topic in {"setbacks", "parking"} for c in report.commonly_cited)


def test_summary_is_template_with_disclaimer(report: PlanCheckReport) -> None:
    assert report.summary is not None and report.summary.generated_by == "template"
    assert report.summary.model is None
    assert report.summary.text.rstrip().endswith(PLANCHECK_DISCLAIMER)
    for heading in ("## What the drawings show", "## Findings", "## Next steps"):
        assert heading in report.summary.text
    assert report.summary.citations


def test_warnings_lot_area_gap_and_site_only(report: PlanCheckReport) -> None:
    assert any("differs from the Assessor lot area" in w for w in report.warnings)
    assert any("'deterministic'" in w for w in report.warnings)
    assert not any("decided from site data only" in w for w in report.warnings)
    assert any("fixtures" in w for w in report.warnings)


def test_report_json_endpoint(
    client: TestClient, done_job: tuple[str, dict[str, Any], Any]
) -> None:
    job_id, body, _ = done_job
    response = client.get(f"/plancheck/jobs/{job_id}/report.json")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == body["report"]


def test_report_pdf_endpoint(client: TestClient, done_job: tuple[str, Any, Any]) -> None:
    response = client.get(f"/plancheck/jobs/{done_job[0]}/report.pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline; filename=")
    reader = pypdf.PdfReader(io.BytesIO(response.content))
    assert len(reader.pages) >= 2
    for page in reader.pages:
        assert "Pre-check, not approval" in page.extract_text()


def test_sheet_png_endpoints(
    client: TestClient, done_job: tuple[str, Any, Any], report: PlanCheckReport
) -> None:
    job_id = done_job[0]
    full = client.get(f"/plancheck/jobs/{job_id}/sheets/0.png")
    assert full.status_code == 200 and full.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(full.content)) as image:
        assert image.width == round(report.sheets[0].width)
    thumb = client.get(f"/plancheck/jobs/{job_id}/sheets/1.png", params={"w": 240})
    assert thumb.status_code == 200
    with Image.open(io.BytesIO(thumb.content)) as image:
        assert image.width == 240
    again = client.get(f"/plancheck/jobs/{job_id}/sheets/1.png", params={"w": 240})
    assert again.content == thumb.content  # served from the storage cache
    assert (
        client.get(f"/plancheck/jobs/{job_id}/sheets/0.png", params={"w": 5000}).status_code == 422
    )
    missing = client.get(f"/plancheck/jobs/{job_id}/sheets/99.png")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "sheet_not_found"


def test_file_endpoint(client: TestClient, done_job: tuple[str, Any, Any], synth_dir: Path) -> None:
    response = client.get(f"/plancheck/jobs/{done_job[0]}/file")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="single_family_01.pdf"'
    assert response.content == (synth_dir / "single_family_01.pdf").read_bytes()


def test_409_before_done(client: TestClient) -> None:
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    JobsRepo(ctx.db).create(
        "queued-job",
        "anonymous",
        {"filename": "x.pdf", "format": "pdf"},
        "jobs/queued-job/source.pdf",
        "0" * 64,
    )
    for path in ("report.json", "report.pdf"):
        response = client.get(f"/plancheck/jobs/queued-job/{path}")
        assert response.status_code == 409 and response.json()["detail"]["code"] == "job_not_done"
    status = client.get("/plancheck/jobs/queued-job")
    assert (
        status.status_code == 200
        and status.json()["status"] == "queued"
        and status.json()["report"] is None
    )
    assert client.get("/plancheck/jobs/queued-job/sheets/0.png").status_code == 404


def test_404_unknown_job(client: TestClient) -> None:
    for path in ("", "/report.json", "/report.pdf", "/file", "/sheets/0.png"):
        response = client.get(f"/plancheck/jobs/does-not-exist{path}")
        assert response.status_code == 404, path
        assert response.json()["detail"]["code"] == "job_not_found"


def test_400_bad_extension(client: TestClient, synth_dir: Path) -> None:
    pdf = (synth_dir / "single_family_01.pdf").read_bytes()
    for name in ("plans.txt", "plans.dwg", "plans", "plans.PNG"):
        response = client.post(
            "/plancheck/jobs", files={"file": (name, pdf)}, data={"address": GETTY_HOUSE}
        )
        assert response.status_code == 400, name
        assert response.json()["detail"]["code"] == "unsupported_file_type"


def test_400_bad_sniffed_header(client: TestClient, synth_dir: Path) -> None:
    pdf = (synth_dir / "single_family_01.pdf").read_bytes()
    cases = [
        ("plans.pdf", b"hello, not a pdf at all"),
        ("plans.dxf", pdf),  # PDF content with a .dxf name
        ("plans.pdf", b"  0\nSECTION\n  2\nHEADER"),  # DXF content with a .pdf name
        ("plans.pdf", b""),
    ]
    for name, content in cases:
        response = client.post(
            "/plancheck/jobs", files={"file": (name, content)}, data={"address": GETTY_HOUSE}
        )
        assert response.status_code == 400, name
        assert response.json()["detail"]["code"] == "unsupported_file_type"


def test_413_size_limit(tmp_path: Path, synth_dir: Path) -> None:
    settings = isolated_settings(tmp_path, upload_max_mb=1)
    pdf = (synth_dir / "single_family_01.pdf").read_bytes()
    with TestClient(create_app(settings)) as client:
        big = pdf + b"%" * (1024 * 1024 + 1 - len(pdf))
        response = client.post(
            "/plancheck/jobs", files={"file": ("big.pdf", big)}, data={"address": GETTY_HOUSE}
        )
        assert (
            response.status_code == 413 and response.json()["detail"]["code"] == "upload_too_large"
        )
        ok = client.post(
            "/plancheck/jobs",
            files={"file": ("ok.pdf", pdf)},
            data={"address": GETTY_HOUSE, "include_summary": "false"},
        )
        assert ok.status_code == 202
        assert client.get("/health").json()["app_db"] == "sqlite"


def test_422_validation(client: TestClient, synth_dir: Path) -> None:
    pdf = (synth_dir / "single_family_01.pdf").read_bytes()
    both = client.post(
        "/plancheck/jobs",
        files={"file": ("a.pdf", pdf)},
        data={"address": GETTY_HOUSE, "apn": "5503016001"},
    )
    assert both.status_code == 422 and both.json()["detail"]["code"] == "validation_error"
    neither = client.post("/plancheck/jobs", files={"file": ("a.pdf", pdf)}, data={"address": "  "})
    assert neither.status_code == 422
    bad_type = client.post(
        "/plancheck/jobs",
        files={"file": ("a.pdf", pdf)},
        data={"address": GETTY_HOUSE, "project_type": "tower"},
    )
    assert bad_type.status_code == 422
    assert (
        client.post("/plancheck/jobs", data={"address": GETTY_HOUSE}).status_code == 422
    )  # no file


def test_dxf_upload_completes(client: TestClient, synth_dir: Path) -> None:
    created = _upload(client, synth_dir / "single_family_01.dxf", include_summary="false")
    assert created.status_code == 202, created.text
    body, _ = _wait(client, created.json()["job_id"])
    assert body["status"] == "done", body["error"]
    report = PlanCheckReport.model_validate(body["report"])
    assert report.source.format == "dxf" and report.input.content_type == "image/vnd.dxf"
    assert all(s.coord_space == "raster_px" for s in report.sheets)
    assert len(report.findings) >= 5 and report.markups
    sheets = {s.page_index: s for s in report.sheets}
    for markup in report.markups:
        assert markup.coord_space == "raster_px"
        sheet = sheets[markup.page_index]
        points = (
            markup.coords if markup.kind == "polyline" else [markup.coords[:2], markup.coords[2:]]
        )
        for x, y in points:  # type: ignore[misc]
            assert 0 <= x <= sheet.width + 1e-6 and 0 <= y <= sheet.height + 1e-6
    png = client.get(f"/plancheck/jobs/{report.job_id}/sheets/0.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    file = client.get(f"/plancheck/jobs/{report.job_id}/file")
    assert file.status_code == 200 and file.headers["content-type"] == "image/vnd.dxf"


def test_same_file_twice_is_deterministic(
    client: TestClient, synth_dir: Path, report: PlanCheckReport
) -> None:
    created = _upload(client, synth_dir / "single_family_01.pdf")
    body, _ = _wait(client, created.json()["job_id"])
    second = PlanCheckReport.model_validate(body["report"])
    assert second.job_id != report.job_id
    assert second.facts == report.facts and second.findings == report.findings
    assert second.markups == report.markups and second.stats == report.stats
    assert second.source.sha256 == report.source.sha256
    assert second.commonly_cited == report.commonly_cited
    assert second.summary is not None and report.summary is not None
    assert second.summary.text == report.summary.text


def test_failure_unknown_address(client: TestClient, synth_dir: Path) -> None:
    created = _upload(
        client, synth_dir / "duplex_01.pdf", address="1 Nowhere St, Los Angeles, CA 90000"
    )
    assert created.status_code == 202
    body, seen = _wait(client, created.json()["job_id"])
    assert body["status"] == "failed" and body["report"] is None
    assert body["error"]["code"] in ("geocode_failed", "parcel_not_found")
    assert "Nowhere" in body["error"]["message"]
    assert body["progress"]["step"] == "failed"
    assert client.get(f"/plancheck/jobs/{body['job_id']}/report.json").status_code == 409
    assert client.get(f"/plancheck/jobs/{body['job_id']}/file").status_code == 200


def test_list_jobs(client: TestClient, done_job: tuple[str, Any, Any]) -> None:
    response = client.get("/plancheck/jobs")
    assert response.status_code == 200
    jobs = response.json()["jobs"]
    ids = [j["job_id"] for j in jobs]
    assert done_job[0] in ids
    assert all(j["report"] is None for j in jobs)  # list view omits the bodies
    created = [j["created_at"] for j in jobs]
    assert created == sorted(created, reverse=True)
    assert len(client.get("/plancheck/jobs", params={"limit": 1}).json()["jobs"]) == 1
    assert client.get("/plancheck/jobs", params={"limit": 0}).status_code == 422


def test_execute_job_is_idempotent(client: TestClient, done_job: tuple[str, Any, Any]) -> None:
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    job_id = done_job[0]
    before = JobsRepo(ctx.db).get(job_id)
    assert before is not None and before.status == "done" and before.attempts == 1
    row = execute_job(job_id, ctx)
    assert row.status == "done" and row.attempts == 1 and row.updated_at == before.updated_at
    with pytest.raises(TransientJobError):
        execute_job("never-created", ctx)
    assert UsageRepo(ctx.db).for_job(job_id) == []  # deterministic backend, template summary


def test_sniff_and_detect_format() -> None:
    assert sniff_format(b"%PDF-1.7\n%....") == "pdf"
    assert sniff_format(b"  0\nSECTION") == "dxf"
    assert sniff_format(b"0\r\nSECTION") == "dxf"
    assert sniff_format(b"999\nezdxf comment\n  0\nSECTION") == "dxf"
    assert sniff_format(b"PK\x03\x04") is None and sniff_format(b"") is None
    assert detect_format("set.PDF", b"%PDF-1.4") == "pdf"
    assert detect_format("set.dxf", b"  0\r\nSECTION") == "dxf"
    for name, head in (
        ("set.dwg", b"AC1027"),
        ("set.pdf", b"  0\nSECTION"),
        ("set.dxf", b"%PDF-"),
        ("set.png", b"\x89PNG"),
    ):
        with pytest.raises(PlanCheckError) as exc:
            detect_format(name, head)
        assert exc.value.status_code == 400 and exc.value.code == "unsupported_file_type"
    assert validate_site(" x ", None) == ("x", None) and validate_site(None, " 1 ") == (None, "1")
    with pytest.raises(PlanCheckError) as both:
        validate_site("x", "y")
    assert both.value.status_code == 422 and both.value.detail() == {
        "code": "validation_error",
        "message": "provide 'address' or 'apn', not both",
    }


def test_public_api_url_makes_links_absolute() -> None:
    settings = make_settings(public_api_url="https://api.example.test/")
    links = job_links(settings, "j")
    assert links["self"] == "https://api.example.test/plancheck/jobs/j"
    assert links["pdf"] == "https://api.example.test/plancheck/jobs/j/report.pdf"
    assert (
        sheet_url(settings, "j", 2, 240)
        == "https://api.example.test/plancheck/jobs/j/sheets/2.png?w=240"
    )
    assert sheet_url(make_settings(), "j", 2) == "/plancheck/jobs/j/sheets/2.png"


def test_map_error_codes() -> None:
    assert map_error(ParcelNotFound("x"))[0] == "parcel_not_found"
    assert map_error(GeocodeFailed("x"))[0] == "geocode_failed"
    assert map_error(OutsideCityOfLA("x"))[0] == "outside_city_of_la"
    from lapc_geo import OutsideFixtureCoverage

    assert map_error(OutsideFixtureCoverage("x"))[0] == "outside_fixture_coverage"
    assert map_error(ExtractionError("x"))[0] == "extraction_failed"
    assert map_error(UnsupportedFormat("x"))[0] == "extraction_failed"
    assert map_error(KeyError("x")) == ("internal_error", "KeyError: 'x'")


def test_report_json_round_trips_from_storage(
    client: TestClient, done_job: tuple[str, Any, Any]
) -> None:
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    stored = json.loads(ctx.storage.get_bytes(f"jobs/{done_job[0]}/report.json"))
    assert PlanCheckReport.model_validate(stored).job_id == done_job[0]
    assert stored == done_job[1]["report"]


@pytest.fixture
def no_summary_client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(isolated_settings(tmp_path))) as client:
        yield client


def test_include_summary_false_and_apn_input(
    no_summary_client: TestClient, synth_dir: Path
) -> None:
    created = no_summary_client.post(
        "/plancheck/jobs",
        files={"file": ("adu_01.pdf", (synth_dir / "adu_01.pdf").read_bytes(), "application/pdf")},
        data={"apn": "5503-016-001", "project_type": "adu", "include_summary": "false"},
    )
    assert created.status_code == 202, created.text
    body, _ = _wait(no_summary_client, created.json()["job_id"])
    assert body["status"] == "done", body["error"]
    report = PlanCheckReport.model_validate(body["report"])
    assert (
        report.summary is None
        and report.input.apn == "5503-016-001"
        and report.input.address is None
    )
    assert report.input.project_type == "adu"
    adu = next(f for f in report.findings if f.rule_id == "adu.state_standards")
    assert adu.status != "not_applicable"
