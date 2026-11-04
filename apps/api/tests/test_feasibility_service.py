"""The orchestrator: SiteFacts, warnings, split zoning, non-residential zones, rules_for_zone."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from lapc_api_testhelpers import ENNIS_HOUSE, GETTY_HOUSE, VENICE_OFW, make_settings

from lapc_api.schemas import FeasibilityReport, FeasibilityRequest
from lapc_api.services.feasibility import (
    FIXTURE_UNVERIFIED_WARNING,
    ReportContext,
    assemble_report,
    build_geocoder,
    build_report,
    rules_for_zone,
    zone_description,
)
from lapc_api.settings import Settings
from lapc_geo import ZoningHit
from lapc_rules import SiteFacts, parse_zone_string


class _ZoningOverrideStore:
    """Wraps the real fixture store but answers ``zoning_for`` with a fixed list."""

    def __init__(self, inner: Any, zoning: list[ZoningHit]) -> None:
        self._inner = inner
        self._zoning = zoning
        self.mode = inner.mode

    def zoning_for(self, geometry: dict[str, Any]) -> list[ZoningHit]:
        return list(self._zoning)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def test_envelope_reflects_hillside_facts(ennis_report: FeasibilityReport) -> None:
    height = ennis_report.envelope.get("max_height_ft")
    assert height is not None
    assert height.conditions == "hillside_area=true"  # the BHO rule superseded the BMO one
    far = ennis_report.envelope.get("max_far")
    assert far is not None and far.value is None  # slope unknown -> band table
    assert "slope" in far.value_text.lower()
    assert ennis_report.sb9.eligibility == "unlikely"
    assert any("historic" in r.lower() for r in ennis_report.sb9.reasons)
    assert ennis_report.adu.allowed and {i.key for i in ennis_report.adu.items} >= {
        "adu_max_sqft",
        "jadu_max_sqft",
    }
    assert any("hillside" in n.lower() for n in ennis_report.adu.notes)


def test_getty_house_is_flat_and_in_an_hpoz(getty_report: FeasibilityReport) -> None:
    height = getty_report.envelope.get("max_height_ft")
    assert height is not None and height.conditions == "hillside_area=false"  # BMO rule
    assert getty_report.flag("hpoz") is not None and getty_report.flag("hpoz").status == "yes"
    assert getty_report.flag("hpoz").attributes["name"] == "Windsor Square"
    assert getty_report.sb9.eligibility == "unlikely"
    assert getty_report.location.geocoder == "fixture"
    assert getty_report.zoning.zone_description == "R1 One-Family Zone (LAMC 12.08)"


def test_venice_multi_family_zone(venice_report: FeasibilityReport) -> None:
    assert venice_report.zoning.zone_class == "RD1.5"
    assert venice_report.zoning.overlays == ["O"]
    assert venice_report.sb9.eligibility == "not_applicable"
    assert venice_report.flag("coastal_zone").attributes["PERMIT_JURISDICTION"] == "Dual"
    assert venice_report.flag("specific_plan").attributes["name"] == "Venice Coastal Zone"
    flag_keys = [f.key for f in venice_report.flags]
    assert flag_keys[-2:] == ["sb9", "adu"]


def test_warnings_in_fixtures_mode(getty_report: FeasibilityReport) -> None:
    assert FIXTURE_UNVERIFIED_WARNING in getty_report.warnings
    assert any("needs_verification" in w for w in getty_report.warnings)
    assert any("vintage" in w for w in getty_report.warnings)
    assert not any("Split zoning" in w for w in getty_report.warnings)
    assert getty_report.data.mode == "fixtures"


def test_split_zoning_uses_primary_zone_and_warns(ctx: ReportContext) -> None:
    store = _ZoningOverrideStore(
        ctx.store,
        [
            ZoningHit(zone_string="R1-1", zone_class="R1", height_district="1", area_fraction=0.7),
            ZoningHit(zone_string="R2-1", zone_class="R2", height_district="1", area_fraction=0.3),
        ],
    )
    report = assemble_report(FeasibilityRequest(address=GETTY_HOUSE), replace(ctx, store=store))
    assert report.zoning.split_zoning is True
    assert report.zoning.zone_string == "R1-1"
    assert [z.zone_string for z in report.zoning.zones] == ["R1-1", "R2-1"]
    assert report.envelope.zone_class == "R1"
    assert any(w.startswith("Split zoning") and "R2-1" in w for w in report.warnings)


def test_unknown_zone_gives_empty_envelope_and_warning(ctx: ReportContext) -> None:
    store = _ZoningOverrideStore(
        ctx.store,
        [
            ZoningHit(
                zone_string="[Q]C2-1VL-D", zone_class="C2", height_district="1VL", area_fraction=1.0
            )
        ],
    )
    report = assemble_report(FeasibilityRequest(address=GETTY_HOUSE), replace(ctx, store=store))
    assert report.zoning.is_residential is False
    assert report.zoning.qualifiers == ["Q"]
    assert report.envelope.items == []
    assert report.sb9.eligibility == "not_applicable"
    assert report.adu.allowed is False
    assert "not covered" in report.zoning.zone_description
    assert any("not covered by the residential rule pack" in w for w in report.warnings)
    assert any("qualifying" in w for w in report.warnings)
    assert any("D limitation" in w for w in report.warnings)


def test_no_zoning_polygon_warns(ctx: ReportContext) -> None:
    report = assemble_report(
        FeasibilityRequest(address=GETTY_HOUSE),
        replace(ctx, store=_ZoningOverrideStore(ctx.store, [])),
    )
    assert report.zoning.zone_string == ""
    assert report.zoning.zones == []
    assert any("No zoning polygon" in w for w in report.warnings)
    assert report.zoning.zone_description == "No zoning polygon found for this parcel"


def test_apn_lookup_has_no_geocoder(ctx: ReportContext, sites: list[dict[str, Any]]) -> None:
    site = next(s for s in sites if s["id"] == "venice_ofw")
    report = assemble_report(FeasibilityRequest(apn=site["expected"]["apn"]), ctx)
    assert report.input.apn == site["expected"]["apn"] and report.input.address is None
    assert report.location.geocoder == "apn"
    assert report.location.lon == pytest.approx(report.parcel.centroid[0])
    assert report.zoning.zone_string == site["expected"]["zone_string"]


async def test_build_report_includes_template_summary(ctx: ReportContext) -> None:
    report = await build_report(FeasibilityRequest(address=ENNIS_HOUSE), ctx)
    assert report.summary is not None
    assert report.summary.generated_by == "template"
    assert report.summary.model is None
    without = await build_report(FeasibilityRequest(address=VENICE_OFW, include_summary=False), ctx)
    assert without.summary is None


def test_rules_for_zone_hillside(ctx: ReportContext) -> None:
    facts = SiteFacts(lot_area_sqft=6000, hillside_area=True, average_slope_pct=20)
    response = rules_for_zone("R1-1-HCR", facts, ctx)
    assert response.zone.zone_class == "R1" and response.zone.overlays == ["HCR"]
    assert response.zone.zone_description == "R1 One-Family Zone (LAMC 12.08)"
    far = response.envelope.get("max_far")
    assert far is not None and far.value == 0.45  # 15-30 % band
    rfa = response.envelope.get("max_rfa_sqft")
    assert rfa is not None and rfa.value == 2700
    assert response.sb9.eligibility == "likely"
    assert response.disclaimer.startswith("Pre-check")
    assert response.site["hillside_area"] is True


def test_zone_description_fallbacks(ctx: ReportContext) -> None:
    assert (
        zone_description(ctx.pack, parse_zone_string("C2-1"))
        == f"C2 zone (not covered by the {ctx.pack.pack_id} rule pack)"
    )
    assert zone_description(
        ctx.pack, parse_zone_string("RD1.5-1-O", ctx.pack.zone_codes())
    ).startswith("RD1.5")


def test_geocoder_selection(ctx: ReportContext) -> None:
    fixture_only = build_geocoder(make_settings(geocoder="fixture"), ctx.store)
    assert fixture_only.name == "fixture"
    chained = build_geocoder(make_settings(geocoder="census"), ctx.store)
    assert chained.name == "fixture+census+nominatim"  # fixtures first, then the live services


def test_context_from_settings_reports_backends(settings: Settings, ctx: ReportContext) -> None:
    assert ctx.store.mode == "fixtures"
    assert ctx.summary_writer.name == "template"
    assert ctx.pack.pack_id == "la_city_residential_zoning"
    assert ctx.settings is settings
