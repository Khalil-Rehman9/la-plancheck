"""``build_markups`` reproduces the sample's 12 markups and follows the two-step rule."""

from __future__ import annotations

import json
from typing import Any

import pytest

from lapc_api.schemas import SheetInfo
from lapc_api.services.markups import (
    FACT_COLOR,
    build_markups,
    finding_label,
    format_value,
    message_head,
)
from lapc_rules import Finding, ProposalFact, SheetRef


@pytest.fixture(scope="module")
def sample_parts(
    sample_report: dict[str, Any],
) -> tuple[list[ProposalFact], list[Finding], list[SheetInfo]]:
    facts = [ProposalFact.model_validate(f) for f in sample_report["facts"]]
    findings = [Finding.model_validate(f) for f in sample_report["findings"]]
    sheets = [SheetInfo.model_validate(s) for s in sample_report["sheets"]]
    return facts, findings, sheets


def test_sample_markups_are_reproduced_exactly(
    sample_report: dict[str, Any], sample_parts: tuple[Any, Any, Any]
) -> None:
    facts, findings, sheets = sample_parts
    got = [m.model_dump(mode="json") for m in build_markups(facts, findings, sheets)]
    assert got == sample_report["markups"]


def test_ids_kinds_pages_and_colours(sample_parts: tuple[Any, Any, Any]) -> None:
    markups = build_markups(*sample_parts)
    assert [m.id for m in markups] == [f"m-{i:03d}" for i in range(1, 13)]
    assert [m.kind for m in markups].count("polyline") == 1
    assert markups[8].kind == "polyline" and markups[8].coords[0] == markups[8].coords[-1]
    assert {m.color for m in markups if m.status == "fail"} == {"#dc2626"}
    assert {m.color for m in markups if m.status == "pass"} == {"#16a34a"}
    assert {m.color for m in markups if m.status == "needs_info"} == {"#d97706"}
    assert {m.color for m in markups if m.status == "fact"} == {FACT_COLOR}
    assert [m.finding_id for m in markups[:8]] == [f"f-{i:03d}" for i in range(1, 9)]
    assert all(m.finding_id is None for m in markups[8:])
    assert [m.fact_key for m in markups[8:]] == [
        "lot_area_sqft",
        "building_footprint_sqft",
        "height_datum",
        "stories",
    ]
    assert all(m.coord_space == "pdf_points" for m in markups)
    assert all(len(m.label) <= 120 for m in markups)


def test_not_applicable_findings_and_needs_info_facts_get_no_markup(
    sample_parts: tuple[Any, Any, Any],
) -> None:
    facts, findings, sheets = sample_parts
    markups = build_markups(facts, findings, sheets)
    assert not any(m.finding_id == "f-009" for m in markups)  # adu not_applicable
    needs_info_only = [f for f in facts if f.status == "needs_info"]
    assert needs_info_only
    # rear_setback_ft is needs_info but its finding f-005 draws it (step 1); open_space has no sources
    assert not any(m.fact_key == "open_space_sqft" for m in markups)


def test_dedup_by_page_and_bbox(sample_parts: tuple[Any, Any, Any]) -> None:
    facts, findings, sheets = sample_parts
    markups = build_markups(facts, findings, sheets)
    seen = {(m.page_index, tuple(m.coords)) for m in markups if m.kind == "bbox"}
    assert len(seen) == sum(1 for m in markups if m.kind == "bbox")
    # floor_area_by_level shares the rfa bbox and parking_covered the parking bbox: drawn once
    assert not any(m.fact_key in ("floor_area_by_level", "parking_covered") for m in markups)


def test_property_line_is_never_a_finding_bbox(sample_parts: tuple[Any, Any, Any]) -> None:
    facts, findings, sheets = sample_parts
    markups = build_markups(facts, findings, sheets)
    polyline = [m for m in markups if m.kind == "polyline"]
    assert len(polyline) == 1 and polyline[0].label == "Property line (site plan)"
    assert not any(m.kind == "bbox" and m.coords == [90.0, 70.0, 520.0, 700.0] for m in markups)


def test_label_helpers() -> None:
    assert format_value(39005.0) == "39,005"
    assert format_value(4.5) == "4.5"
    assert format_value(2) == "2"
    assert format_value(None) == "not read"
    assert format_value(True) == "yes"
    assert format_value({"1": 3900.0}) == "1 3,900"
    assert message_head("2 spaces meets the required 2 (x). Confirm transit.") == (
        "2 spaces meets the required 2 (x)"
    )
    assert message_head("Lot area meets the minimum.") == "Lot area meets the minimum"


def test_finding_label_truncates_to_120(sample_parts: tuple[Any, Any, Any]) -> None:
    facts, findings, _ = sample_parts
    fact = next(f for f in facts if f.key == "side_setback_ft")
    finding = next(f for f in findings if f.finding_id == "f-004")
    label = finding_label(fact, finding)
    assert len(label) == 120 and label.startswith("Side setback (smallest) 4.5 ft - Side yard")


def test_coord_space_follows_the_sheet() -> None:
    sheet = SheetInfo(
        page_index=0,
        sheet_number="A-1",
        title="SITE PLAN",
        kind="site_plan",
        width=1600,
        height=1000,
        coord_space="raster_px",
        thumbnail_url="/t",
        raster_url="/r",
        classification_confidence=0.9,
        classification_method="heuristic",
    )
    fact = ProposalFact(
        key="stories",
        label="Stories",
        value=2,
        unit="stories",
        confidence=0.9,
        method="text_table",
        sources=[
            SheetRef(
                page_index=0, bbox=[1, 2, 3, 4], coord_space="raster_px", raw_text="STORIES: 2"
            )
        ],
    )
    markups = build_markups([fact], [], [sheet])
    assert len(markups) == 1 and markups[0].coord_space == "raster_px"
    assert markups[0].label == "Stories: STORIES: 2" and markups[0].status == "fact"


def test_sample_json_markups_match_their_finding_pages(sample_report: dict[str, Any]) -> None:
    pages = {s["page_index"] for s in sample_report["sheets"]}
    findings = {f["finding_id"] for f in sample_report["findings"]}
    for markup in json.loads(json.dumps(sample_report["markups"])):
        assert markup["page_index"] in pages
        assert markup["finding_id"] is None or markup["finding_id"] in findings
