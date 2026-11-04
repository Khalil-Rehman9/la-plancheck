"""``POST /feasibility`` with and without a proposal (schema 1.1)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE, REPO_ROOT

from lapc_api.agent.prompts import build_user_prompt, report_facts
from lapc_api.agent.summary import TemplateSummaryWriter
from lapc_api.schemas import FeasibilityReport, FeasibilityRequest, ProposalInput
from lapc_api.services.feasibility import ReportContext, assemble_report
from lapc_rules import Proposal

MANUAL_FACTS: dict[str, Any] = {
    "proposed_height_ft": 34.5,
    "stories": 2,
    "front_setback_ft": 20,
    "side_setback_ft": {"value": 4.5, "unit": "ft", "confidence": 1.0},
    "proposed_rfa_sqft": 6850,
    "parking_spaces": 2,
    "proposed_units": 1,
}


def _without_volatile(report: FeasibilityReport) -> dict[str, Any]:
    payload = json.loads(report.model_dump_json())
    payload.pop("report_id")
    payload.pop("generated_at")
    return payload


def test_no_proposal_leaves_every_phase1_value_unchanged(
    ctx: ReportContext, getty_report: FeasibilityReport
) -> None:
    again = assemble_report(FeasibilityRequest(address=GETTY_HOUSE, proposal=None), ctx)
    assert _without_volatile(again) == _without_volatile(getty_report)
    assert again.proposal is None and again.findings == []
    assert again.schema_version == "1.1"


def test_manual_proposal_findings_match_rules_cli(ctx: ReportContext) -> None:
    request = FeasibilityRequest(
        address=GETTY_HOUSE,
        proposal=ProposalInput(project_type="single_family", facts=MANUAL_FACTS),
    )
    report = assemble_report(request, ctx)
    assert report.proposal is not None and report.proposal.source == "manual"
    assert report.proposal.project_type == "single_family"
    assert set(report.proposal.facts) == set(MANUAL_FACTS)
    assert report.findings, "a proposal must produce findings"
    simple = {k: (v["value"] if isinstance(v, dict) else v) for k, v in MANUAL_FACTS.items()}
    parcel = report.parcel
    cmd = [
        sys.executable,
        "-m",
        "lapc_rules",
        "check",
        report.zoning.zone_string,
        "--lot-area",
        str(parcel.lot_area_sqft),
        "--lot-width",
        str(parcel.lot_width_ft),
        "--lot-depth",
        str(parcel.lot_depth_ft),
        "--hpoz",
        "--project-type",
        "single_family",
        "--facts",
        json.dumps(simple),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True, cwd=REPO_ROOT)
    cli = json.loads(out.stdout)
    assert [(f["rule_id"], f["status"]) for f in cli] == [
        (f.rule_id, f.status) for f in report.findings
    ]
    statuses = {f.rule_id: f.status for f in report.findings}
    assert statuses["r1.side_yard"] == "fail" and statuses["bmo.height.single_family"] == "fail"
    assert statuses["r1.rear_yard"] == "needs_info"


def test_phase1_values_identical_with_and_without_proposal(ctx: ReportContext) -> None:
    plain = assemble_report(FeasibilityRequest(address=GETTY_HOUSE), ctx)
    with_proposal = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE, proposal=ProposalInput(facts=MANUAL_FACTS)), ctx
    )
    a, b = _without_volatile(plain), _without_volatile(with_proposal)
    for key in (
        "input",
        "location",
        "parcel",
        "zoning",
        "flags",
        "envelope",
        "sb9",
        "adu",
        "data",
        "warnings",
    ):
        assert a[key] == b[key], key


def test_every_finding_carries_rule_citation_and_sheet_refs_key(ctx: ReportContext) -> None:
    report = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE, proposal=ProposalInput(facts=MANUAL_FACTS)), ctx
    )
    for finding in json.loads(report.model_dump_json())["findings"]:
        assert finding["rule_id"] and finding["citation"]["code"] in ("LAMC", "Gov. Code")
        assert finding["sheet_refs"] == []  # manual facts carry no sheet sources
        assert finding["fact_keys"]


async def test_template_summary_lists_findings_in_first_section(ctx: ReportContext) -> None:
    report = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE, proposal=ProposalInput(facts=MANUAL_FACTS)), ctx
    )
    section = await TemplateSummaryWriter().write(report)
    text = section.text
    first, rest = text.split("## Constraints and overlays", 1)
    assert "## What you can build" in first
    assert "f-004" in first and "**fail**" in first and "LAMC 12.08 C.2" in first
    assert "## Findings" not in text  # Phase 1 summaries keep their three headings
    assert "approved" not in text.lower()


def test_prompt_gains_findings_block(ctx: ReportContext, getty_report: FeasibilityReport) -> None:
    assert "findings" not in report_facts(getty_report)
    report = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE, proposal=ProposalInput(facts=MANUAL_FACTS)), ctx
    )
    facts = report_facts(report)
    assert facts["findings"][0]["finding_id"] == "f-001"
    assert "never re-decide" in build_user_prompt(report)
    assert "never re-decide" not in build_user_prompt(getty_report)


def test_post_feasibility_with_proposal(client: TestClient) -> None:
    response = client.post(
        "/feasibility",
        json={
            "address": GETTY_HOUSE,
            "include_summary": False,
            "proposal": {"project_type": "single_family", "facts": MANUAL_FACTS},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema_version"] == "1.1"
    assert body["proposal"]["facts"]["side_setback_ft"] == {
        "value": 4.5,
        "unit": "ft",
        "confidence": 1.0,
        "status": "ok",
    }
    assert {f["status"] for f in body["findings"]} >= {"pass", "fail", "needs_info"}
    assert all("sheet_refs" in f for f in body["findings"])


def test_post_feasibility_rejects_bad_proposal(client: TestClient) -> None:
    response = client.post(
        "/feasibility", json={"address": GETTY_HOUSE, "proposal": {"project_type": "tower"}}
    )
    assert response.status_code == 422
    response = client.post(
        "/feasibility", json={"address": GETTY_HOUSE, "proposal": {"facts": {}, "extra": 1}}
    )
    assert response.status_code == 422


def test_explicit_proposal_overrides_request(ctx: ReportContext) -> None:
    extracted = Proposal.from_simple({"proposed_height_ft": 40}, project_type="single_family")
    extracted.source = "extraction"
    report = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE, proposal=ProposalInput(facts={"stories": 1})),
        ctx,
        proposal=extracted,
    )
    assert report.proposal is not None and report.proposal.source == "extraction"
    assert set(report.proposal.facts) == {"proposed_height_ft"}
    height = next(f for f in report.findings if f.rule_id == "bmo.height.single_family")
    assert height.status == "fail" and height.measured == 40
