"""Fact extractors: every key found / below threshold / absent, conflicts, fallbacks, relevance."""

from __future__ import annotations

import json

import pytest
from lapc_extract_testhelpers import make_ds, make_sheet

from lapc_extract import DEFAULT_THRESHOLDS, DeterministicBackend, extract_facts, resolve_thresholds
from lapc_extract.facts import (
    ALWAYS_RELEVANT,
    Candidate,
    merge_candidates,
    property_line_source,
    relevant_keys,
    sheet_candidates,
    threshold_for,
)
from lapc_extract.models import FACT_KEYS, SheetRef, VectorPath

BACKEND = DeterministicBackend()
TH = dict(DEFAULT_THRESHOLDS)


def _rows(
    rows: list[str],
    *,
    kind: str = "title",
    page_index: int = 0,
    x: float = 60.0,
    y0: float = 80.0,
    size: float = 10.0,
):
    spans = [
        (row, [x, y0 + i * 16, x + 6 * size * len(row) / 10, y0 + i * 16 + size], size)
        for i, row in enumerate(rows)
    ]
    return make_sheet(
        spans, kind=kind, page_index=page_index, sheet_number=f"A-{page_index}", title=kind.upper()
    )


def _facts(sheets, project_type=None):
    return {
        f.key: f
        for f in extract_facts(
            make_ds(sheets), backend=BACKEND, thresholds=TH, project_type=project_type
        )
    }


COVER_ROWS = [
    "PROJECT DATA",
    "LOT AREA: 39,005 SF",
    "BUILDING FOOTPRINT: 4,120 SF",
    "LOT COVERAGE: 10.6 %",
    "FIRST FLOOR: 3,900 SF",
    "SECOND FLOOR: 2,950 SF",
    "TOTAL RFA: 6,850 SF",
    "STORIES: 2",
    "ROOF SLOPE: 33 %",
    "UNITS: 1",
    "PARKING: 2 COVERED, 1 UNCOVERED",
    "HEIGHT: 34'-6\"",
    "HEIGHTS MEASURED FROM EXISTING GRADE",
]


def test_text_table_facts_on_title_sheet_are_0_9() -> None:
    facts = _facts([_rows(COVER_ROWS)], "single_family")
    expected = {
        "lot_area_sqft": 39005.0,
        "building_footprint_sqft": 4120.0,
        "lot_coverage_pct": 10.6,
        "proposed_rfa_sqft": 6850.0,
        "floor_area_by_level": {"1": 3900.0, "2": 2950.0},
        "stories": 2,
        "roof_slope_pct": 33.0,
        "proposed_units": 1,
        "parking_spaces": 3,
        "parking_covered": 2,
        "parking_uncovered": 1,
        "proposed_height_ft": 34.5,
        "height_datum": "grade",
    }
    for key, value in expected.items():
        fact = facts[key]
        assert fact.status == "ok" and fact.value == value, key
        assert fact.confidence == 0.9 and fact.method == "text_table", key
        assert fact.sources and fact.sources[0].page_index == 0 and fact.sources[0].bbox
        assert fact.label and (fact.unit is None or isinstance(fact.unit, str))


def test_text_table_on_other_sheet_is_0_75() -> None:
    facts = _facts([_rows(["LOT AREA: 6,000 SF"], kind="floor_plan")])
    assert facts["lot_area_sqft"].confidence == 0.75 and facts["lot_area_sqft"].status == "ok"


def test_label_and_value_in_adjacent_spans() -> None:
    sheet = make_sheet(
        [
            ("LOT AREA", [60, 80, 110, 90], 10.0),
            ("6,000 SF", [300, 80, 350, 90], 10.0),
            ("REAR SETBACK", [60, 120, 130, 130], 10.0),
            ("15'-0\"", [60, 132, 95, 142], 10.0),
        ],
        kind="title",
    )
    facts = _facts([sheet])
    assert facts["lot_area_sqft"].value == 6000.0 and facts["lot_area_sqft"].confidence == 0.9
    assert facts["rear_setback_ft"].value == 15.0
    assert "LOT AREA / 6,000 SF" in facts["lot_area_sqft"].sources[0].raw_text


def test_labels_without_values_do_not_steal_next_rows_value() -> None:
    facts = _facts([_rows(["BUILDING FOOTPRINT:", "LOT AREA: 6,000 SF"])])
    assert facts["building_footprint_sqft"].status == "needs_info"
    assert facts["lot_area_sqft"].value == 6000.0


def test_limit_rows_are_ignored() -> None:
    facts = _facts(
        [
            _rows(
                [
                    "MAX RESIDENTIAL FLOOR AREA ALLOWED: 17,552 SF",
                    "LOT AREA PER UNIT REQUIRED: 5,000 SF",
                    "FRONT SETBACK REQUIRED: 20'-0\"",
                ]
            )
        ]
    )
    assert facts["proposed_rfa_sqft"].status == "needs_info"
    assert facts["lot_area_sqft"].status == "needs_info"
    assert facts["front_setback_ft"].status == "needs_info"


@pytest.mark.parametrize(
    ("row", "stories"),
    [
        ("STORIES: 3", 3),
        ("NEW 2-STORY DWELLING", 2),
        ("TWO STORY RESIDENCE", 2),
        ("SINGLE STORY", 1),
        ("THREE-STORY BUILDING", 3),
    ],
)
def test_stories_forms(row: str, stories: int) -> None:
    assert _facts([_rows([row])])["stories"].value == stories


@pytest.mark.parametrize(
    ("row", "units"),
    [
        ("UNITS: 6", 6),
        ("DWELLING UNITS: 2", 2),
        ("(4) UNITS", 4),
        ("6 DWELLING UNITS", 6),
        ("NEW DUPLEX", 2),
        ("SINGLE-FAMILY DWELLING", 1),
    ],
)
def test_units_forms(row: str, units: int) -> None:
    assert _facts([_rows([row])])["proposed_units"].value == units


def test_keyword_units_are_weak_and_yield_to_explicit() -> None:
    facts = _facts(
        [
            _rows(
                [
                    "NEW SINGLE-FAMILY DWELLING WITH GARAGE (2 CARS)",
                    "UNITS: 1",
                    "PARKING: 2 COVERED, 1 UNCOVERED",
                ]
            )
        ]
    )
    assert facts["proposed_units"].value == 1 and facts["proposed_units"].note is None
    assert facts["parking_spaces"].value == 3 and facts["parking_spaces"].note is None
    assert facts["parking_covered"].value == 2


@pytest.mark.parametrize(
    ("row", "total", "covered"),
    [
        ("GARAGE (2 CARS)", 2, 2),
        ("2-CAR GARAGE", 2, 2),
        ("PARKING: 3 SPACES", 3, None),
        ("PARKING PROVIDED: 4 COVERED", 4, 4),
        ("8 PARKING STALLS", 8, None),
    ],
)
def test_parking_forms(row: str, total: int, covered: int | None) -> None:
    facts = _facts([_rows([row])])
    assert facts["parking_spaces"].value == total
    if covered is not None:
        assert facts["parking_covered"].value == covered
    else:
        assert "parking_covered" not in facts


def test_roof_pitch_converted_to_percent() -> None:
    assert _facts([_rows(["ROOF PITCH 4:12"])])["roof_slope_pct"].value == pytest.approx(
        33.33, abs=0.01
    )


def test_height_dimension_near_label_on_elevation() -> None:
    sheet = make_sheet(
        [("T.O. ROOF", [400, 120, 450, 130], 9.0), ("34'-6\"", [400, 134, 440, 144], 9.0)],
        kind="elevation",
        page_index=3,
    )
    facts = _facts([sheet])
    h = facts["proposed_height_ft"]
    assert (h.value, h.confidence, h.method, h.status) == (34.5, 0.85, "dimension_string", "ok")
    assert h.sources[0].page_index == 3
    d = facts["height_datum"]
    assert (d.value, d.method, d.status, d.confidence) == ("unknown", "computed", "ok", 0.8)
    assert d.sources == h.sources


def test_height_dimension_far_from_label_is_0_6() -> None:
    sheet = make_sheet(
        [("RIDGE", [100, 100, 130, 110], 9.0), ("30'-0\"", [250, 160, 290, 170], 9.0)],
        kind="elevation",
    )
    h = _facts([sheet])["proposed_height_ft"]
    assert (h.value, h.confidence, h.status) == (30.0, 0.6, "ok")


def test_height_dimension_too_far_is_absent() -> None:
    sheet = make_sheet(
        [("RIDGE", [100, 100, 130, 110], 9.0), ("30'-0\"", [700, 500, 740, 510], 9.0)],
        kind="elevation",
    )
    assert _facts([sheet])["proposed_height_ft"].status == "needs_info"


def test_height_not_read_from_non_elevation_dimension_strings() -> None:
    sheet = make_sheet([("T.O. ROOF 34'-6\"", [400, 120, 480, 130], 9.0)], kind="site_plan")
    assert _facts([sheet])["proposed_height_ft"].status == "needs_info"


def test_scale_note_in_title_block_is_not_a_height() -> None:
    sheet = make_sheet(
        [
            ("T.O. ROOF", [100, 100, 150, 110], 9.0),
            ('SCALE: 1/8" = 1\'-0"', [600, 560, 700, 570], 7.0),
        ],
        kind="elevation",
        title_block_bbox=[560, 500, 790, 610],
    )
    assert _facts([sheet])["proposed_height_ft"].status == "needs_info"


def test_height_datum_variants() -> None:
    assert (
        _facts([_rows(["HEIGHT: 30'-0\"", "ALL HEIGHTS ARE MEASURED FROM NATURAL GRADE"])])[
            "height_datum"
        ].value
        == "grade"
    )
    assert (
        _facts([_rows(["HEIGHT: 30'-0\"", "HEIGHT MEASURED FROM DATUM ELEV. 100.00"])])[
            "height_datum"
        ].value
        == "datum"
    )
    assert "height_datum" not in _facts([_rows(["LOT AREA: 6,000 SF"])])


def test_setbacks_on_site_plan_side_minimum_and_sources() -> None:
    sheet = make_sheet(
        [
            ("20'-0\" F.Y.", [300, 80, 350, 90], 9.0),
            ("6'-0\" S.Y.", [100, 300, 150, 310], 9.0),
            ("5'-0\" S.Y.", [560, 300, 610, 310], 9.0),
            ("15'-0\" R.Y.", [300, 500, 350, 510], 9.0),
        ],
        kind="site_plan",
        page_index=1,
    )
    facts = _facts([sheet])
    assert facts["front_setback_ft"].value == 20.0 and facts["front_setback_ft"].confidence == 0.85
    assert facts["side_setback_ft"].value == 5.0 and len(facts["side_setback_ft"].sources) == 2
    assert facts["rear_setback_ft"].value == 15.0
    assert all(
        f.method == "dimension_string"
        for f in (facts["front_setback_ft"], facts["side_setback_ft"])
    )


def test_setback_label_with_separate_dimension_span() -> None:
    sheet = make_sheet(
        [("FRONT YARD", [300, 80, 350, 90], 9.0), ("22'-0\"", [300, 100, 340, 110], 9.0)],
        kind="site_plan",
    )
    assert _facts([sheet])["front_setback_ft"].value == 22.0


def test_illegible_dimension_is_needs_info_with_source() -> None:
    sheet = make_sheet(
        [("1?'-0\" R.Y.", [300, 500, 350, 510], 9.0)], kind="site_plan", page_index=1
    )
    rear = _facts([sheet])["rear_setback_ft"]
    assert rear.status == "needs_info" and rear.value is None
    assert rear.confidence == 0.4 and rear.method == "dimension_string"
    assert rear.sources and rear.sources[0].raw_text == "1?'-0\" R.Y."
    assert "0.40" in rear.note and "0.60 threshold" in rear.note and "illegible" in rear.note


def test_below_threshold_candidate_keeps_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    sheet = make_sheet([("20'-0\" F.Y.", [300, 80, 350, 90], 9.0)], kind="site_plan")
    strict = {**TH, "front_setback_ft": 0.9}
    fact = {f.key: f for f in extract_facts(make_ds([sheet]), backend=BACKEND, thresholds=strict)}[
        "front_setback_ft"
    ]
    assert fact.status == "needs_info" and fact.value is None and fact.sources
    assert "0.85" in fact.note and "0.90 threshold" in fact.note


def test_absent_relevant_facts_are_needs_info_with_empty_sources() -> None:
    facts = _facts([_rows(["GENERAL NOTES"])], "single_family")
    for key in ALWAYS_RELEVANT:
        assert (
            facts[key].status == "needs_info"
            and facts[key].value is None
            and facts[key].sources == []
        ), key
        assert facts[key].confidence == 0.0 and facts[key].note
    assert "open_space_sqft" not in facts and "adu_type" not in facts


def test_project_type_relevance() -> None:
    sheets = [_rows(["GENERAL NOTES"])]
    mf = _facts(sheets, "small_multifamily")
    assert (
        mf["open_space_sqft"].status == "needs_info"
        and mf["units_by_habitable_rooms"].status == "needs_info"
    )
    adu = _facts(sheets, "adu")
    for key in (
        "adu_type",
        "adu_floor_area_sqft",
        "adu_height_ft",
        "adu_side_setback_ft",
        "adu_rear_setback_ft",
    ):
        assert adu[key].status == "needs_info"
    sf = _facts(sheets, "single_family")
    assert not any(k.startswith("adu_") and k != "adu_present" for k in sf)
    assert relevant_keys(None, adu_present=True)[-1] == "adu_rear_setback_ft"


def test_conflicting_values_lower_confidence_and_keep_both_sources() -> None:
    cover = _rows(["TOTAL RFA: 6,850 SF"], kind="title", page_index=0)
    plan = _rows(["TOTAL FLOOR AREA 7,400 SF"], kind="floor_plan", page_index=2)
    rfa = _facts([cover, plan])["proposed_rfa_sqft"]
    assert rfa.value == 6850.0 and rfa.confidence == pytest.approx(0.7)
    assert rfa.status == "ok" and "Conflicting" in rfa.note
    assert sorted(s.page_index for s in rfa.sources) == [0, 2]


def test_agreeing_values_merge_sources_and_keep_max_confidence() -> None:
    cover = _rows(["TOTAL RFA: 6,850 SF"], kind="title", page_index=0)
    plan = _rows(["TOTAL FLOOR AREA 6,900 SF"], kind="floor_plan", page_index=2)  # within 5 %
    rfa = _facts([cover, plan])["proposed_rfa_sqft"]
    assert (
        rfa.value == 6850.0 and rfa.confidence == 0.9 and rfa.note is None and len(rfa.sources) == 2
    )


def test_computed_fallbacks() -> None:
    facts = _facts(
        [
            _rows(
                [
                    "LOT AREA: 10,000 SF",
                    "LOT COVERAGE: 25 %",
                    "FIRST FLOOR 1,500 SF",
                    "SECOND FLOOR 1,000 SF",
                ]
            )
        ]
    )
    fp = facts["building_footprint_sqft"]
    assert (fp.value, fp.method, fp.confidence) == (2500.0, "computed", 0.85)
    assert len(fp.sources) == 2
    assert (
        facts["proposed_rfa_sqft"].value == 2500.0
        and facts["proposed_rfa_sqft"].method == "computed"
    )
    assert facts["stories"].value == 2 and facts["stories"].method == "computed"
    facts = _facts([_rows(["LOT AREA: 10,000 SF", "BUILDING FOOTPRINT: 2,500 SF"])])
    assert (
        facts["lot_coverage_pct"].value == 25.0 and facts["lot_coverage_pct"].method == "computed"
    )


def test_adu_present_always_emitted_false_with_units_source() -> None:
    facts = _facts([_rows(["UNITS: 1"])])
    adu = facts["adu_present"]
    assert (adu.value, adu.method, adu.confidence, adu.status) == (False, "computed", 0.85, "ok")
    assert adu.sources == facts["proposed_units"].sources
    assert adu.note == "No sheet, schedule or note mentions an ADU/JADU."
    assert _facts([_rows(["GENERAL NOTES"])])["adu_present"].sources == []


def test_adu_facts_found() -> None:
    rows = [
        "UNITS: 1",
        "ADU TYPE: DETACHED",
        "ADU FLOOR AREA: 800 SF",
        "ADU HEIGHT: 16'-0\"",
        "ADU SIDE SETBACK: 4'-0\"",
        "ADU REAR SETBACK: 5'-0\"",
    ]
    facts = _facts([_rows(rows, kind="floor_plan")])
    assert facts["adu_present"].value is True and facts["adu_present"].method == "text_table"
    assert facts["adu_type"].value == "detached"
    assert facts["adu_floor_area_sqft"].value == 800.0
    assert facts["adu_height_ft"].value == 16.0
    assert facts["adu_side_setback_ft"].value == 4.0 and facts["adu_rear_setback_ft"].value == 5.0
    assert facts["proposed_units"].value == 1  # the ADU is not counted as a dwelling unit
    assert (
        facts["proposed_rfa_sqft"].status == "needs_info"
    )  # ADU area never leaks into the main RFA


def test_adu_mentions_do_not_pollute_main_facts_and_negations_are_ignored() -> None:
    facts = _facts([_rows(["NO ADU PROPOSED", "HEIGHT: 30'-0\""])])
    assert facts["adu_present"].value is False
    facts = _facts([_rows(["JADU: 450 SF", "ADU HEIGHT: 16'-0\"", "HEIGHT: 30'-0\""])])
    assert facts["adu_type"].value == "jadu" and facts["adu_floor_area_sqft"].value == 450.0
    assert facts["proposed_height_ft"].value == 30.0


def test_units_by_habitable_rooms_and_open_space() -> None:
    rows = [
        "UNITS: 6",
        "UNIT MIX: 4 UNITS W/ <3 HABITABLE ROOMS; 2 UNITS W/ 3 HABITABLE ROOMS; 0 UNITS W/ >3 HABITABLE ROOMS",
        "USABLE OPEN SPACE PROVIDED: 850 SF",
    ]
    facts = _facts([_rows(rows)], "small_multifamily")
    assert facts["units_by_habitable_rooms"].value == {"lt3": 4.0, "eq3": 2.0, "gt3": 0.0}
    assert facts["open_space_sqft"].value == 850.0
    assert facts["proposed_units"].value == 6


def test_property_line_second_source_markup_only() -> None:
    border = VectorPath(
        kind="rect", points=[[5, 5], [787, 5], [787, 607], [5, 607]], width=1, closed=True
    )
    lot = VectorPath(
        kind="rect", points=[[80, 60], [640, 60], [640, 540], [80, 540]], width=1.5, closed=True
    )
    small = VectorPath(
        kind="rect", points=[[200, 160], [520, 160], [520, 420], [200, 420]], width=1, closed=True
    )
    site = make_sheet(
        [("20'-0\" F.Y.", [300, 80, 350, 90], 9.0)],
        kind="site_plan",
        page_index=1,
        paths=[border, lot, small],
        sheet_number="A-1",
        title="SITE PLAN",
    )
    cover = _rows(["LOT AREA: 39,005 SF"])
    facts = _facts([cover, site])
    lot_fact = facts["lot_area_sqft"]
    assert lot_fact.value == 39005.0 and len(lot_fact.sources) == 2
    second = lot_fact.sources[1]
    assert second == SheetRef(
        sheet_number="A-1",
        sheet_title="SITE PLAN",
        page_index=1,
        bbox=[80.0, 60.0, 640.0, 540.0],
        coord_space="pdf_points",
        raw_text="property line",
    )
    # also attached when the lot area itself is needs_info; never a value source
    facts = _facts([site])
    assert (
        facts["lot_area_sqft"].status == "needs_info"
        and facts["lot_area_sqft"].sources[0].raw_text == "property line"
    )
    assert property_line_source(make_ds([make_sheet([], kind="site_plan", paths=[border])])) is None


def test_output_keys_subset_and_ordered() -> None:
    facts = extract_facts(
        make_ds([_rows(COVER_ROWS)]), backend=BACKEND, thresholds=TH, project_type="single_family"
    )
    keys = [f.key for f in facts]
    assert set(keys) <= set(FACT_KEYS)
    assert keys == sorted(keys, key=FACT_KEYS.index)


def test_sheet_candidates_and_merge_helpers() -> None:
    cands = sheet_candidates(_rows(["LOT AREA: 6,000 SF"]))
    assert any(c.key == "lot_area_sqft" and c.value == 6000.0 for c in cands)
    assert merge_candidates([]) is None
    merged = merge_candidates(
        [
            Candidate("stories", 2, 0.9, "text_table", page_index=0),
            Candidate("stories", 3, 0.75, "text_table", page_index=1),
        ]
    )
    assert merged is not None and merged.value == 2 and merged.confidence == pytest.approx(0.7)


def test_resolve_thresholds_env_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAPC_EXTRACT_THRESHOLDS", raising=False)
    assert resolve_thresholds() == DEFAULT_THRESHOLDS
    monkeypatch.setenv(
        "LAPC_EXTRACT_THRESHOLDS", json.dumps({"default": 0.5, "lot_area_sqft": 0.8})
    )
    th = resolve_thresholds({"stories": 0.7})
    assert th["default"] == 0.5 and th["lot_area_sqft"] == 0.8 and th["stories"] == 0.7
    assert th["proposed_rfa_sqft"] == DEFAULT_THRESHOLDS["proposed_rfa_sqft"]
    assert threshold_for("unknown_key", th) == 0.5
    monkeypatch.setenv("LAPC_EXTRACT_THRESHOLDS", "not json")
    with pytest.raises(ValueError):
        resolve_thresholds()
    monkeypatch.delenv("LAPC_EXTRACT_THRESHOLDS")
    with pytest.raises(ValueError):
        resolve_thresholds({"stories": 1.5})
    assert resolve_thresholds('{"stories": 0.2}')["stories"] == 0.2
