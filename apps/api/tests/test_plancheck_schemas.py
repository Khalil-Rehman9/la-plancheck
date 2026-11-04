"""``PlanCheckReport`` and friends validate the canonical sample and round-trip its key sets."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from lapc_api.schemas import (
    PLANCHECK_DISCLAIMER,
    PLANCHECK_SCHEMA_VERSION,
    JobProgress,
    JobStatus,
    Markup,
    PlanCheckReport,
    ProposalInput,
    ProposalSummary,
    SheetInfo,
)


def _key_sets(value: Any, path: str = "$") -> dict[str, set[str]]:
    """Every dict's key set in a nested structure, addressed by a JSON-ish path."""
    out: dict[str, set[str]] = {}
    if isinstance(value, dict):
        out[path] = set(value)
        for key, child in value.items():
            out.update(_key_sets(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            out.update(_key_sets(child, f"{path}[{index}]"))
    return out


def test_sample_validates(sample_report: dict[str, Any]) -> None:
    report = PlanCheckReport.model_validate(sample_report)
    assert report.schema_version == PLANCHECK_SCHEMA_VERSION == "2.0"
    assert report.kind == "pre_check"
    assert report.disclaimer == PLANCHECK_DISCLAIMER
    assert report.disclaimer.startswith("Pre-check, not approval.")
    assert len(report.sheets) == 4 and len(report.facts) == 15
    assert len(report.findings) == 9 and len(report.markups) == 12
    assert report.feasibility.schema_version == "1.1"
    assert report.feasibility.findings == report.findings


def test_sample_round_trips_with_identical_key_sets(sample_report: dict[str, Any]) -> None:
    report = PlanCheckReport.model_validate(sample_report)
    dumped = json.loads(report.model_dump_json())
    assert _key_sets(dumped) == _key_sets(sample_report)
    assert PlanCheckReport.model_validate(dumped) == report


def test_sample_values_survive_round_trip(sample_report: dict[str, Any]) -> None:
    dumped = json.loads(PlanCheckReport.model_validate(sample_report).model_dump_json())
    for key in ("facts", "findings", "markups", "commonly_cited", "stats", "links", "sheets"):
        assert dumped[key] == sample_report[key], key
    assert dumped["feasibility"]["proposal"] == sample_report["feasibility"]["proposal"]


def test_every_finding_has_rule_citation_and_sheet_refs(sample_report: dict[str, Any]) -> None:
    for finding in sample_report["findings"]:
        assert finding["rule_id"]
        assert finding["citation"]["code"] in ("LAMC", "Gov. Code")
        assert "sheet_refs" in finding
    report = PlanCheckReport.model_validate(sample_report)
    for finding in report.findings:
        assert finding.citation.section
        assert isinstance(finding.sheet_refs, list)


def test_helpers_find_findings_and_facts(sample_report: dict[str, Any]) -> None:
    report = PlanCheckReport.model_validate(sample_report)
    assert report.finding("f-004") is not None and report.finding("f-004").status == "fail"
    assert report.finding("f-999") is None
    assert report.fact("proposed_height_ft").value == 34.5
    assert report.fact("nope") is None


def test_markup_label_is_capped_and_status_literal() -> None:
    base = {
        "id": "m-001",
        "page_index": 0,
        "kind": "bbox",
        "coords": [0, 0, 1, 1],
        "coord_space": "pdf_points",
        "color": "#dc2626",
        "finding_id": None,
        "fact_key": None,
    }
    assert Markup(**base, label="x" * 120, status="fact").label == "x" * 120
    with pytest.raises(ValidationError):
        Markup(**base, label="x" * 121, status="fact")
    with pytest.raises(ValidationError):
        Markup(**base, label="ok", status="approved")  # type: ignore[arg-type]


def test_sheet_info_rejects_unknown_kind(sample_report: dict[str, Any]) -> None:
    sheet = dict(sample_report["sheets"][0])
    sheet["kind"] = "napkin"
    with pytest.raises(ValidationError):
        SheetInfo.model_validate(sheet)


def test_job_status_shape(sample_report: dict[str, Any]) -> None:
    status = JobStatus(
        job_id="j",
        status="done",
        created_at="2026-11-04T18:00:00Z",
        updated_at="2026-11-04T18:00:05Z",
        progress=JobProgress(step="done", pct=100, message="Done"),
        input=sample_report["input"],
        error=None,
        report=sample_report,
        links={"self": "/plancheck/jobs/j", "json": "", "pdf": "", "file": ""},
    )
    payload = json.loads(status.model_dump_json())
    assert set(payload) == {
        "job_id",
        "status",
        "created_at",
        "updated_at",
        "progress",
        "input",
        "error",
        "report",
        "links",
    }
    with pytest.raises(ValidationError):
        JobProgress(step="done", pct=101)
    with pytest.raises(ValidationError):
        JobProgress(step="dancing", pct=1)  # type: ignore[arg-type]


def test_proposal_input_and_summary() -> None:
    proposal = ProposalInput(
        project_type="single_family",
        facts={"proposed_height_ft": 34.5, "side_setback_ft": {"value": 4.5, "confidence": 0.9}},
    ).to_proposal()
    assert proposal.source == "manual"
    assert proposal.facts["proposed_height_ft"].method == "manual"
    assert proposal.facts["side_setback_ft"].confidence == 0.9
    summary = ProposalSummary.from_proposal(proposal)
    assert set(summary.facts) == {"proposed_height_ft", "side_setback_ft"}
    assert summary.facts["proposed_height_ft"].unit == "ft"
    assert json.loads(summary.model_dump_json())["facts"]["side_setback_ft"] == {
        "value": 4.5,
        "unit": "ft",
        "confidence": 0.9,
        "status": "ok",
    }
    with pytest.raises(ValidationError):
        ProposalInput(project_type="castle")  # type: ignore[arg-type]
