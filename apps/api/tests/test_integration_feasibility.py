"""End-to-end ``POST /feasibility`` for the three fixture sites in ``packages/geo/fixtures/sites.json``."""

from __future__ import annotations

import os
from typing import Any

import pytest
from fastapi.testclient import TestClient
from lapc_api_testhelpers import make_settings

from lapc_api.agent.summary import ClaudeAgentSummaryWriter
from lapc_api.schemas import DISCLAIMER, FeasibilityReport, FeasibilityRequest
from lapc_api.services.feasibility import ReportContext, assemble_report

SITE_IDS = ["getty_house", "ennis_house", "venice_ofw"]


def _site(sites: list[dict[str, Any]], site_id: str) -> dict[str, Any]:
    return next(s for s in sites if s["id"] == site_id)


def _assert_matches_site(body: dict[str, Any], site: dict[str, Any]) -> None:
    expected = site["expected"]
    assert body["kind"] == "pre_check" and body["schema_version"] == "1.1"
    assert body["proposal"] is None and body["findings"] == []  # no proposal -> nothing guessed
    assert body["disclaimer"] == DISCLAIMER
    assert body["zoning"]["zone_string"] == expected["zone_string"]
    assert body["zoning"]["zone_class"] == expected["zone_class"]
    assert body["zoning"]["height_district"] == expected["height_district"]
    assert body["zoning"]["is_residential"] is True
    assert body["zoning"]["split_zoning"] is False
    assert body["parcel"]["apn"] == expected["apn"]
    assert body["parcel"]["lot_area_sqft"] > 0
    assert body["parcel"]["lot_area_sqft"] == pytest.approx(
        expected["lot_area_sqft_approx"], rel=0.05
    )
    assert body["parcel"]["geometry"]["type"] in ("Polygon", "MultiPolygon")

    flags = {f["key"]: f for f in body["flags"]}
    for key in expected["flags_yes"]:
        assert flags[key]["status"] == "yes", key
        assert flags[key]["explanation"] and flags[key]["impact"]
    for key in expected["flags_no"]:
        assert flags[key]["status"] == "no", key
    assert (
        flags["sb9"]["source_dataset"] == "computed"
        and flags["adu"]["source_dataset"] == "computed"
    )
    assert flags["city_boundary"]["status"] == "yes"
    if "hpoz_name" in expected:
        assert flags["hpoz"]["attributes"]["name"] == expected["hpoz_name"]
    if "specific_plan_name" in expected:
        assert flags["specific_plan"]["attributes"]["name"] == expected["specific_plan_name"]
    if "coastal_permit_jurisdiction" in expected:
        assert (
            flags["coastal_zone"]["attributes"]["PERMIT_JURISDICTION"]
            == expected["coastal_permit_jurisdiction"]
        )
    if "hcm_number" in expected:
        assert flags["historic_resource"]["attributes"]["HCM_NUMBER"] == expected["hcm_number"]
    if "community_plan_area" in expected:
        assert flags["community_plan_area"]["attributes"]["name"] == expected["community_plan_area"]

    items = {i["key"]: i for i in body["envelope"]["items"]}
    assert "max_height_ft" in items
    assert {"front_setback_ft", "side_setback_ft", "rear_setback_ft"} <= set(items)
    for item in items.values():
        assert item["citation"]["code"] in ("LAMC", "Gov. Code")
        assert item["citation"]["section"]
    assert body["envelope"]["rules_pack"] == "la_city_residential_zoning"
    assert body["sb9"]["eligibility"] in ("likely", "conditional", "unlikely", "not_applicable")
    assert body["adu"]["allowed"] is True

    assert body["summary"] is not None
    assert body["summary"]["generated_by"] == "template"  # no ANTHROPIC_API_KEY in CI
    assert body["summary"]["model"] is None
    assert body["summary"]["text"].rstrip().endswith(DISCLAIMER)
    assert "## What you can build" in body["summary"]["text"]
    assert body["summary"]["citations"]

    assert body["data"]["mode"] == "fixtures"
    assert any("unverified" in w for w in body["warnings"])


@pytest.mark.parametrize("site_id", SITE_IDS)
def test_post_feasibility_by_address(
    client: TestClient, sites: list[dict[str, Any]], site_id: str
) -> None:
    site = _site(sites, site_id)
    response = client.post("/feasibility", json={"address": site["address"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["input"] == {"address": site["address"], "apn": None}
    assert body["location"]["geocoder"] == "fixture"
    assert body["location"]["matched_address"]
    _assert_matches_site(body, site)


def test_post_feasibility_by_apn(client: TestClient, sites: list[dict[str, Any]]) -> None:
    site = _site(sites, "getty_house")
    apn = site["expected"]["apn"]
    response = client.post("/feasibility", json={"apn": apn.replace("-", "")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["input"] == {"address": None, "apn": apn.replace("-", "")}
    assert body["location"]["geocoder"] == "apn"
    assert body["parcel"]["apn"] == apn
    _assert_matches_site(body, site)


def test_site_specific_expectations(client: TestClient, sites: list[dict[str, Any]]) -> None:
    getty = client.post(
        "/feasibility", json={"address": _site(sites, "getty_house")["address"]}
    ).json()
    ennis = client.post(
        "/feasibility", json={"address": _site(sites, "ennis_house")["address"]}
    ).json()
    venice = client.post(
        "/feasibility", json={"address": _site(sites, "venice_ofw")["address"]}
    ).json()

    assert getty["sb9"]["eligibility"] == "unlikely"  # HPOZ excludes SB 9
    getty_height = next(i for i in getty["envelope"]["items"] if i["key"] == "max_height_ft")
    assert getty_height["conditions"] == "hillside_area=false"  # flat-land BMO rule

    assert ennis["sb9"]["eligibility"] == "unlikely"  # HCM excludes SB 9; VHFHSZ is conditional
    ennis_height = next(i for i in ennis["envelope"]["items"] if i["key"] == "max_height_ft")
    assert ennis_height["conditions"] == "hillside_area=true"  # BHO rule
    assert "slope" in ennis["summary"]["text"].lower()

    assert venice["sb9"]["eligibility"] == "not_applicable"  # RD1.5 is multi-family
    assert venice["zoning"]["overlays"] == ["O"]
    venice_density = next(i for i in venice["envelope"]["items"] if i["key"] == "max_density_units")
    assert venice_density["value"] == 1  # 2,699 sq ft / 1,500 per unit -> 1
    assert "Coastal Development Permit" in venice["summary"]["text"]


def test_include_summary_false(client: TestClient, sites: list[dict[str, Any]]) -> None:
    response = client.post(
        "/feasibility",
        json={"address": _site(sites, "venice_ofw")["address"], "include_summary": False},
    )
    assert response.status_code == 200
    assert response.json()["summary"] is None


def test_report_ids_are_unique(client: TestClient, sites: list[dict[str, Any]]) -> None:
    address = _site(sites, "getty_house")["address"]
    first = client.post("/feasibility", json={"address": address}).json()
    second = client.post("/feasibility", json={"address": address}).json()
    assert first["report_id"] != second["report_id"]
    assert first["flags"] == second["flags"] and first["envelope"] == second["envelope"]


@pytest.mark.live  # the root conftest.py skips this unless LAPC_LIVE=1
@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"), reason="live Claude agent run needs ANTHROPIC_API_KEY"
)
async def test_live_claude_agent_summary(ctx: ReportContext, sites: list[dict[str, Any]]) -> None:
    """Runs the real Claude Agent SDK (network, costs tokens); skipped unless opted in."""
    settings = make_settings(
        anthropic_api_key=os.environ["ANTHROPIC_API_KEY"],
        summary_model=os.environ.get("LAPC_SUMMARY_MODEL", "claude-opus-5-5"),
    )
    writer = ClaudeAgentSummaryWriter(settings, ctx.pack)
    report: FeasibilityReport = assemble_report(
        FeasibilityRequest(address=_site(sites, "ennis_house")["address"]), ctx
    )
    section = await writer.write(report)
    assert section.generated_by == "claude_agent_sdk", report.warnings
    assert section.model
    assert section.text.rstrip().endswith(DISCLAIMER)
    assert "## What you can build" in section.text
    assert section.citations, "the agent must cite LAMC sections"
    assert "approved" not in section.text.lower()
