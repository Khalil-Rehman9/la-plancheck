"""Flags: yes / no / unknown per key, explanations, SiteFacts derivation, computed flags."""

from __future__ import annotations

import pytest

from lapc_api.schemas import AduSection, Sb9Section
from lapc_api.services.flags import (
    FLAG_ORDER,
    FLAG_SPECS,
    build_flags,
    computed_flags,
    site_facts_from,
)
from lapc_geo import OverlayHit, Parcel, SiteLookup, ZoningHit, load_catalog
from lapc_geo.catalog import Catalog
from lapc_rules import Citation, parse_zone_string, sb9_eligibility

SQUARE = {
    "type": "Polygon",
    "coordinates": [
        [[-118.3, 34.0], [-118.3, 34.001], [-118.299, 34.001], [-118.299, 34.0], [-118.3, 34.0]]
    ],
}


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog()


def make_lookup(
    overlays: list[OverlayHit],
    loaded: list[str],
    *,
    zoning: list[ZoningHit] | None = None,
    lot_area: float = 6000.0,
) -> SiteLookup:
    parcel = Parcel(
        apn="1234-567-890",
        ain="1234567890",
        situs_address="1 TEST ST",
        use_type="Residential",
        use_description="Single Family Residence",
        lot_area_sqft=lot_area,
        lot_area_source="assessor",
        lot_width_ft=50.0,
        lot_depth_ft=120.0,
        geometry=SQUARE,
        centroid=(-118.2995, 34.0005),
    )
    return SiteLookup(
        parcel=parcel,
        zoning=zoning
        or [ZoningHit(zone_string="R1-1", zone_class="R1", height_district="1", area_fraction=1.0)],
        overlays=overlays,
        data_mode="fixtures",
        data_vintage={},
        loaded_datasets=loaded,
    )


def catalogue_flag_keys(catalog: Catalog) -> list[str]:
    return [d.flag_key for d in catalog.flagged if d.flag_key]


def test_every_catalogue_flag_key_has_a_spec(catalog: Catalog) -> None:
    for key in catalogue_flag_keys(catalog):
        assert key in FLAG_SPECS, key
        assert key in FLAG_ORDER, key


def test_flags_emitted_for_every_catalogue_key_in_order(catalog: Catalog) -> None:
    keys = catalogue_flag_keys(catalog)
    flags = build_flags(make_lookup([], loaded=keys), catalog)
    assert [f.key for f in flags] == [k for k in FLAG_ORDER if k in keys]
    assert all(f.status == "yes" if f.key == "city_boundary" else f.status == "no" for f in flags)
    assert all(f.severity == "info" for f in flags)


@pytest.mark.parametrize(
    "key", [k for k in FLAG_ORDER if k not in ("city_boundary", "rent_stabilization")]
)
def test_each_key_yes_no_unknown(catalog: Catalog, key: str) -> None:
    dataset = next(d for d in catalog.flagged if d.flag_key == key)
    hit = OverlayHit(
        dataset_key=dataset.key,
        name="Test Overlay",
        attributes={"NAME": "Test Overlay"},
        area_fraction=0.8,
    )

    yes = {f.key: f for f in build_flags(make_lookup([hit], loaded=[dataset.key]), catalog)}[key]
    assert yes.status == "yes"
    assert yes.severity == FLAG_SPECS[key].severity
    assert yes.source_dataset == dataset.key
    assert yes.attributes["area_fraction"] == 0.8
    assert yes.explanation and yes.impact
    assert "{" not in yes.explanation  # every template placeholder filled

    no = {f.key: f for f in build_flags(make_lookup([], loaded=[dataset.key]), catalog)}[key]
    assert no.status == "no"
    assert no.severity == "info"
    assert no.attributes == {}

    unknown = {f.key: f for f in build_flags(make_lookup([], loaded=[]), catalog)}[key]
    assert unknown.status == "unknown"
    assert "not loaded" in unknown.explanation
    assert "ZIMAS" in unknown.explanation


def test_city_boundary_flag_reflects_whether_the_check_ran(catalog: Catalog) -> None:
    yes = {f.key: f for f in build_flags(make_lookup([], loaded=["city_boundary"]), catalog)}
    assert yes["city_boundary"].status == "yes"
    unknown = {f.key: f for f in build_flags(make_lookup([], loaded=[]), catalog)}
    assert unknown["city_boundary"].status == "unknown"


def test_overlay_name_and_attributes_are_copied(catalog: Catalog) -> None:
    hits = [
        OverlayHit(
            dataset_key="coastal_zone",
            name="Coastal Zone",
            attributes={"NAME": "Coastal Zone", "PERMIT_JURISDICTION": "Dual"},
            area_fraction=0.6,
        ),
        OverlayHit(
            dataset_key="coastal_zone",
            name="Coastal Zone",
            attributes={"NAME": "Coastal Zone", "PERMIT_JURISDICTION": "Dual"},
            area_fraction=0.4,
        ),
    ]
    flag = {f.key: f for f in build_flags(make_lookup(hits, loaded=["coastal_zone"]), catalog)}[
        "coastal_zone"
    ]
    assert flag.attributes["PERMIT_JURISDICTION"] == "Dual"
    assert flag.attributes["name"] == "Coastal Zone"
    assert flag.attributes["feature_count"] == 2
    assert flag.attributes["area_fraction"] == 1.0
    assert "dual-permit" in flag.explanation
    assert flag.citation is not None and flag.citation.section == "12.20.2"


def test_hazard_explanations_name_the_required_study(catalog: Catalog) -> None:
    keys = [
        "alquist_priolo",
        "liquefaction",
        "landslide",
        "vhfhsz",
        "hpoz",
        "historic_resource",
        "specific_plan",
        "methane_zone",
        "major_transit_stop",
    ]
    hits = [OverlayHit(dataset_key=k, name="X", attributes={}, area_fraction=1.0) for k in keys]
    flags = {f.key: f for f in build_flags(make_lookup(hits, loaded=keys), catalog)}
    assert "fault" in flags["alquist_priolo"].explanation.lower()
    assert "geotechnical" in flags["liquefaction"].explanation.lower()
    assert "geotechnical" in flags["landslide"].explanation.lower()
    assert "Chapter 7A" in flags["vhfhsz"].explanation and "brush" in flags["vhfhsz"].explanation
    assert "Certificate of Appropriateness" in flags["hpoz"].explanation
    assert "CEQA" in flags["historic_resource"].explanation
    assert "Project Permit Compliance" in flags["specific_plan"].explanation
    assert "Methane" in flags["methane_zone"].explanation
    assert "AB 2097" in flags["major_transit_stop"].explanation


def test_site_facts_from_flags(catalog: Catalog) -> None:
    hits = [
        OverlayHit(dataset_key="hillside_area", name="Yes", attributes={}, area_fraction=1.0),
        OverlayHit(dataset_key="hcr", name="HCR", attributes={}, area_fraction=1.0),
        OverlayHit(dataset_key="vhfhsz", name="Very High", attributes={}, area_fraction=1.0),
        OverlayHit(
            dataset_key="specific_plan",
            name="Venice Coastal Zone",
            attributes={"SP_NAME": "Venice Coastal Zone"},
            area_fraction=1.0,
        ),
        OverlayHit(dataset_key="cpio", name="Boyle Heights", attributes={}, area_fraction=1.0),
        OverlayHit(dataset_key="major_transit_stop", name="HQTA", attributes={}, area_fraction=1.0),
    ]
    loaded = [d.key for d in catalog.flagged]
    lookup = make_lookup(hits, loaded=loaded, lot_area=7500.0)
    facts = site_facts_from(lookup, build_flags(lookup, catalog))
    assert facts.lot_area_sqft == 7500.0
    assert facts.lot_width_ft == 50.0 and facts.lot_depth_ft == 120.0
    assert facts.hillside_area and facts.hcr and facts.vhfhsz
    assert not facts.hpoz and not facts.historic_resource and not facts.coastal_zone
    assert facts.specific_plan == "Venice Coastal Zone"
    assert facts.cpio == "Boyle Heights"
    assert facts.ico is None
    assert facts.near_major_transit is True
    assert facts.average_slope_pct is None


def test_site_facts_flood_zone_feeds_the_sb9_screen(catalog: Catalog) -> None:
    hit = OverlayHit(
        dataset_key="flood_zone", name="AE", attributes={"FLD_ZONE": "AE"}, area_fraction=1.0
    )
    loaded = [d.key for d in catalog.flagged]
    facts = site_facts_from(
        make_lookup([hit], loaded=loaded), build_flags(make_lookup([hit], loaded=loaded), catalog)
    )
    assert facts.flood_zone is True
    eligibility, reasons, _ = sb9_eligibility(parse_zone_string("R1-1"), facts)
    assert eligibility == "conditional"
    assert any("Flood Hazard" in r for r in reasons)
    # Layer not loaded -> unknown -> False (the report's "Not evaluated" warning covers it).
    facts = site_facts_from(
        make_lookup([], loaded=[]), build_flags(make_lookup([], loaded=[]), catalog)
    )
    assert facts.flood_zone is False


def test_site_facts_transit_unknown_when_layer_missing(catalog: Catalog) -> None:
    lookup = make_lookup([], loaded=[])
    facts = site_facts_from(lookup, build_flags(lookup, catalog))
    assert facts.near_major_transit is None
    lookup = make_lookup([], loaded=["major_transit_stop"])
    facts = site_facts_from(lookup, build_flags(lookup, catalog))
    assert facts.near_major_transit is False


def _citation() -> Citation:
    return Citation(
        code="Gov. Code",
        section="65852.21",
        title="SB 9",
        url="https://leginfo.legislature.ca.gov/",
    )


@pytest.mark.parametrize(
    ("eligibility", "status", "severity"),
    [
        ("likely", "yes", "info"),
        ("conditional", "yes", "caution"),
        ("unlikely", "no", "caution"),
        ("not_applicable", "no", "info"),
    ],
)
def test_computed_sb9_flag(eligibility: str, status: str, severity: str) -> None:
    sb9 = Sb9Section(eligibility=eligibility, reasons=["Reason one."], citation=_citation())  # type: ignore[arg-type]
    adu = AduSection(allowed=False, items=[], notes=[], citation=None)
    flags = {f.key: f for f in computed_flags(sb9, adu)}
    assert flags["sb9"].status == status
    assert flags["sb9"].severity == severity
    assert flags["sb9"].explanation == "Reason one."
    assert flags["sb9"].source_dataset == "computed"
    assert flags["adu"].status == "no"
    assert flags["adu"].citation is None
