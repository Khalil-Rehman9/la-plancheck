"""Every registered check: pass, fail, boundary and needs_info cases."""

from __future__ import annotations

import pytest

from lapc_rules import CheckResult, get_check, known_checks
from lapc_rules.registry import UnknownCheckError, register_check

CONTRACT_CHECKS = {
    "max_height",
    "min_setback",
    "max_rfa_ratio",
    "max_rfa_hillside_slope_band",
    "min_lot_area",
    "max_density",
    "max_lot_coverage",
    "min_open_space",
    "min_parking",
    "adu_allowance",
    "informational",
}


def test_every_contract_check_is_registered():
    assert CONTRACT_CHECKS <= set(known_checks())


def test_unknown_check_raises():
    with pytest.raises(UnknownCheckError):
        get_check("does_not_exist")


def test_double_registration_of_different_function_raises():
    @register_check("_test_dup")
    def first(params, facts):  # pragma: no cover - never called
        return CheckResult(status="pass", message="")

    with pytest.raises(ValueError):

        @register_check("_test_dup")
        def second(params, facts):  # pragma: no cover - never called
            return CheckResult(status="pass", message="")


# ----------------------------------------------------------------------------- max_height
BMO = {
    "by_height_district": {
        "1": {"height_ft": 33, "flat_roof_height_ft": 28, "flat_roof_slope_threshold_pct": 25},
        "1XL": {"height_ft": 30, "max_stories": 2},
        "2": {"height_ft": None, "note": "FAR governs"},
    }
}


@pytest.mark.parametrize(
    "facts,status,limit",
    [
        ({"height_district": "1", "proposed_height_ft": 32, "roof_slope_pct": 30}, "pass", 33),
        (
            {"height_district": "1", "proposed_height_ft": 33, "roof_slope_pct": 30},
            "pass",
            33,
        ),  # boundary
        ({"height_district": "1", "proposed_height_ft": 33.1, "roof_slope_pct": 30}, "fail", 33),
        (
            {"height_district": "1", "proposed_height_ft": 30, "roof_slope_pct": 10},
            "fail",
            28,
        ),  # flat roof
        (
            {"height_district": "1", "proposed_height_ft": 27},
            "pass",
            28,
        ),  # slope unknown but under flat limit
        (
            {"height_district": "1", "proposed_height_ft": 34},
            "fail",
            33,
        ),  # slope unknown but over pitched limit
        ({"height_district": "1", "proposed_height_ft": 30}, "needs_info", 33),  # slope decides
        ({"height_district": "1"}, "needs_info", 33),
        ({"proposed_height_ft": 20}, "needs_info", None),  # no HD and no default
        ({"height_district": "1XL", "proposed_height_ft": 25, "stories": 3}, "fail", 2),
        ({"height_district": "1XL", "proposed_height_ft": 30, "stories": 2}, "pass", 30),
        ({"height_district": "2", "proposed_height_ft": 90}, "not_applicable", None),
    ],
)
def test_max_height(facts, status, limit):
    result = get_check("max_height")(BMO, facts)
    assert result.status == status
    assert result.limit == limit


def test_max_height_direct_params():
    result = get_check("max_height")({"height_ft": 45}, {"proposed_height_ft": 46})
    assert result.status == "fail"
    assert "exceeds 45 ft" in result.message


# ----------------------------------------------------------------------------- min_setback
R1_FRONT = {"yard": "front", "pct_of_lot_depth": 20, "max_required_ft": 20}
R1_SIDE = {
    "yard": "side",
    "min_ft": 5,
    "narrow_lot_below_width_ft": 50,
    "narrow_lot_pct_of_width": 10,
    "narrow_lot_min_ft": 3,
    "per_story_above_2nd_ft": 1,
    "per_story_cap_ft": 16,
}
RE_SIDE = {"yard": "side", "pct_of_lot_width": 10, "min_ft": 5, "max_required_ft": 10}


@pytest.mark.parametrize(
    "params,facts,status,limit",
    [
        (R1_FRONT, {"front_setback_ft": 20, "lot_depth_ft": 150}, "pass", 20),
        (
            R1_FRONT,
            {"front_setback_ft": 15, "lot_depth_ft": 75},
            "pass",
            15,
        ),  # 20% of 75 = 15, boundary
        (R1_FRONT, {"front_setback_ft": 14.9, "lot_depth_ft": 75}, "fail", 15),
        (R1_FRONT, {"front_setback_ft": 20}, "pass", 20),  # depth unknown but meets the cap
        (R1_FRONT, {"front_setback_ft": 12}, "needs_info", None),  # depth needed
        (R1_FRONT, {"lot_depth_ft": 100}, "needs_info", 20),
        (R1_SIDE, {"side_setback_ft": 5, "stories": 2}, "pass", 5),
        (R1_SIDE, {"side_setback_ft": 5, "stories": 3, "lot_width_ft": 60}, "fail", 6),
        (R1_SIDE, {"side_setback_ft": 5, "stories": 3}, "needs_info", 6),  # 40 ft lot: 4 + 1 ok
        (R1_SIDE, {"side_setback_ft": 6, "stories": 3}, "pass", 6),
        (R1_SIDE, {"side_setback_ft": 16, "stories": 20}, "pass", 16),  # per-story cap
        (R1_SIDE, {"side_setback_ft": 5}, "needs_info", None),  # stories needed
        (
            R1_SIDE,
            {"side_setback_ft": 4, "lot_width_ft": 40, "stories": 2},
            "pass",
            4,
        ),  # narrow lot
        (
            R1_SIDE,
            {"side_setback_ft": 3, "lot_width_ft": 25, "stories": 2},
            "pass",
            3,
        ),  # 3 ft floor
        (R1_SIDE, {"side_setback_ft": 3.9, "lot_width_ft": 40, "stories": 2}, "fail", 4),
        (R1_SIDE, {"side_setback_ft": 5, "lot_width_ft": 40, "stories": 3}, "pass", 5),  # 4 + 1
        (
            R1_SIDE,
            {"side_setback_ft": 4, "lot_width_ft": 50, "stories": 2},
            "fail",
            5,
        ),  # not narrow
        (R1_SIDE, {"side_setback_ft": 4, "stories": 2}, "needs_info", 5),  # width decides
        (R1_SIDE, {"side_setback_ft": 2, "stories": 2}, "fail", 5),  # below the 3 ft floor anyway
        ({"yard": "rear", "min_ft": 15}, {"rear_setback_ft": 15}, "pass", 15),
        ({"yard": "rear", "min_ft": 15}, {"rear_setback_ft": 10}, "fail", 15),
        (RE_SIDE, {"side_setback_ft": 7, "lot_width_ft": 70}, "pass", 7),
        (RE_SIDE, {"side_setback_ft": 5, "lot_width_ft": 30}, "pass", 5),  # min floor
        (RE_SIDE, {"side_setback_ft": 9, "lot_width_ft": 200}, "fail", 10),  # cap
    ],
)
def test_min_setback(params, facts, status, limit):
    result = get_check("min_setback")(params, facts)
    assert result.status == status, result.message
    assert result.limit == limit


# ----------------------------------------------------------------------------- max_rfa_ratio
@pytest.mark.parametrize(
    "params,facts,status,limit",
    [
        ({"ratio": 0.45}, {"lot_area_sqft": 6000, "proposed_rfa_sqft": 2700}, "pass", 2700),
        ({"ratio": 0.45}, {"lot_area_sqft": 6000, "proposed_rfa_sqft": 2701}, "fail", 2700),
        ({"ratio": 0.45}, {"lot_area_sqft": 6000}, "needs_info", None),
        ({"ratio": 0.45}, {"proposed_rfa_sqft": 100}, "needs_info", None),
        (
            {
                "basis": "buildable_area",
                "by_height_district": {"1": {"far": 3.0}, "2": {"far": 6.0}},
            },
            {"buildable_area_sqft": 1000, "proposed_rfa_sqft": 5000, "height_district": "2"},
            "pass",
            6000,
        ),
        (
            {
                "basis": "buildable_area",
                "by_height_district": {"1": {"far": 3.0}, "2": {"far": 6.0}},
            },
            {"buildable_area_sqft": 1000, "proposed_rfa_sqft": 5000, "height_district": "1"},
            "fail",
            3000,
        ),
        (
            {"basis": "buildable_area", "by_height_district": {"1": {"far": 3.0}}},
            {"buildable_area_sqft": 1000, "proposed_rfa_sqft": 500},
            "needs_info",
            None,
        ),
        (
            {"far": 3.0, "basis": "buildable_area"},
            {"buildable_area_sqft": 3000, "proposed_rfa_sqft": 9000},
            "pass",
            9000,
        ),
        (
            {"far": 3.0, "basis": "buildable_area"},
            {"lot_area_sqft": 5000, "proposed_rfa_sqft": 9000},
            "needs_info",
            None,
        ),
        ({}, {"lot_area_sqft": 1, "proposed_rfa_sqft": 1}, "not_applicable", None),
    ],
)
def test_max_rfa_ratio(params, facts, status, limit):
    result = get_check("max_rfa_ratio")(params, facts)
    assert result.status == status
    assert result.limit == limit


# ----------------------------------------------------------------------------- hillside slope bands
BANDS = {
    "bands": [
        {"min_slope_pct": 0, "max_slope_pct": 15, "ratio": 0.50},
        {"min_slope_pct": 15, "max_slope_pct": 30, "ratio": 0.45},
        {"min_slope_pct": 30, "max_slope_pct": None, "ratio": 0.40},
    ]
}


@pytest.mark.parametrize(
    "facts,status,limit",
    [
        (
            {"average_slope_pct": 10, "lot_area_sqft": 10000, "proposed_rfa_sqft": 5000},
            "pass",
            5000,
        ),
        (
            {"average_slope_pct": 15, "lot_area_sqft": 10000, "proposed_rfa_sqft": 5000},
            "fail",
            4500,
        ),  # boundary: 15 is in 2nd band
        (
            {"average_slope_pct": 14.99, "lot_area_sqft": 10000, "proposed_rfa_sqft": 5000},
            "pass",
            5000,
        ),
        (
            {"average_slope_pct": 150, "lot_area_sqft": 10000, "proposed_rfa_sqft": 4000},
            "pass",
            4000,
        ),  # open-ended band
        ({"lot_area_sqft": 10000, "proposed_rfa_sqft": 4000}, "needs_info", None),
        ({"average_slope_pct": 10, "proposed_rfa_sqft": 4000}, "needs_info", None),
    ],
)
def test_max_rfa_hillside_slope_band(facts, status, limit):
    result = get_check("max_rfa_hillside_slope_band")(BANDS, facts)
    assert result.status == status, result.message
    assert result.limit == limit


def test_slope_band_gap_is_needs_info():
    params = {"bands": [{"min_slope_pct": 0, "max_slope_pct": 10, "ratio": 0.5}]}
    result = get_check("max_rfa_hillside_slope_band")(
        params, {"average_slope_pct": 50, "lot_area_sqft": 1000, "proposed_rfa_sqft": 1}
    )
    assert result.status == "needs_info"


# ----------------------------------------------------------------------------- min_lot_area
LOT = {"min_lot_area_sqft": 5000, "min_lot_width_ft": 50}


@pytest.mark.parametrize(
    "params,facts,status",
    [
        (LOT, {"lot_area_sqft": 5000, "lot_width_ft": 50}, "pass"),
        (LOT, {"lot_area_sqft": 4999, "lot_width_ft": 50}, "fail"),
        (LOT, {"lot_area_sqft": 6000, "lot_width_ft": 49}, "fail"),
        (LOT, {"lot_area_sqft": 6000}, "needs_info"),
        (LOT, {"lot_width_ft": 60}, "needs_info"),
        ({"min_lot_area_sqft": 5000}, {"lot_area_sqft": 6000}, "pass"),
    ],
)
def test_min_lot_area(params, facts, status):
    assert get_check("min_lot_area")(params, facts).status == status


# ----------------------------------------------------------------------------- max_density
@pytest.mark.parametrize(
    "params,facts,status,limit",
    [
        ({"lot_area_per_unit_sqft": 1500}, {"lot_area_sqft": 7500, "proposed_units": 5}, "pass", 5),
        ({"lot_area_per_unit_sqft": 1500}, {"lot_area_sqft": 7500, "proposed_units": 6}, "fail", 5),
        (
            {"lot_area_per_unit_sqft": 1500},
            {"lot_area_sqft": 7499, "proposed_units": 5},
            "fail",
            4,
        ),  # floor
        (
            {"lot_area_per_unit_sqft": 800},
            {"lot_area_sqft": 500, "proposed_units": 1},
            "pass",
            1,
        ),  # never below 1
        (
            {"max_units": 1, "lot_area_per_unit_sqft": 5000},
            {"lot_area_sqft": 20000, "proposed_units": 2},
            "fail",
            1,
        ),
        ({"max_units": 1}, {"proposed_units": 1}, "pass", 1),
        ({"lot_area_per_unit_sqft": 800}, {"proposed_units": 3}, "needs_info", None),
        ({"lot_area_per_unit_sqft": 800}, {"lot_area_sqft": 6000}, "needs_info", 7),
    ],
)
def test_max_density(params, facts, status, limit):
    result = get_check("max_density")(params, facts)
    assert result.status == status
    assert result.limit == limit


# ----------------------------------------------------------------------------- max_lot_coverage
@pytest.mark.parametrize(
    "facts,status",
    [
        ({"lot_coverage_pct": 40}, "pass"),
        ({"lot_coverage_pct": 40.01}, "fail"),
        ({"building_footprint_sqft": 2000, "lot_area_sqft": 5000}, "pass"),
        ({"building_footprint_sqft": 2500, "lot_area_sqft": 5000}, "fail"),
        ({"building_footprint_sqft": 2500}, "needs_info"),
        ({}, "needs_info"),
    ],
)
def test_max_lot_coverage(facts, status):
    assert get_check("max_lot_coverage")({"max_pct": 40}, facts).status == status


def test_max_lot_coverage_without_param_is_not_applicable():
    assert get_check("max_lot_coverage")({}, {"lot_coverage_pct": 99}).status == "not_applicable"


# ----------------------------------------------------------------------------- min_open_space
OPEN = {"min_units": 6, "per_unit_sqft": {"lt3": 100, "eq3": 125, "gt3": 175}}


@pytest.mark.parametrize(
    "facts,status,limit",
    [
        ({"proposed_units": 5, "open_space_sqft": 0}, "not_applicable", None),
        (
            {"units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2}, "open_space_sqft": 800},
            "pass",
            800,
        ),  # boundary 200+250+350
        (
            {"units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2}, "open_space_sqft": 799},
            "fail",
            800,
        ),
        (
            {"proposed_units": 7, "units_by_habitable_rooms": {"lt3": 7}, "open_space_sqft": 700},
            "pass",
            700,
        ),
        ({"proposed_units": 7}, "needs_info", None),
        ({"proposed_units": 7, "units_by_habitable_rooms": {"lt3": 7}}, "needs_info", 700),
        ({}, "needs_info", None),
    ],
)
def test_min_open_space(facts, status, limit):
    result = get_check("min_open_space")(OPEN, facts)
    assert result.status == status, result.message
    assert result.limit == limit


# ----------------------------------------------------------------------------- min_parking
SF = {"spaces_per_dwelling": 2, "covered": True, "ab2097_transit_exemption": True}
MF = {
    "per_unit_by_habitable_rooms": {"lt3": 1, "eq3": 1.5, "gt3": 2},
    "ab2097_transit_exemption": True,
}


@pytest.mark.parametrize(
    "params,facts,status,limit",
    [
        (SF, {"parking_spaces": 2}, "pass", 2),
        (SF, {"parking_spaces": 1}, "fail", 2),
        (SF, {"parking_spaces": 0, "near_major_transit": True}, "not_applicable", 0),
        (SF, {"parking_spaces": 1, "near_major_transit": False}, "fail", 2),
        (SF, {}, "needs_info", 2),
        (
            MF,
            {"units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2}, "parking_spaces": 9},
            "pass",
            9,
        ),
        (
            MF,
            {"units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2}, "parking_spaces": 8.5},
            "fail",
            9,
        ),
        (MF, {"parking_spaces": 9}, "needs_info", None),
    ],
)
def test_min_parking(params, facts, status, limit):
    result = get_check("min_parking")(params, facts)
    assert result.status == status, result.message
    assert result.limit == limit


def test_min_parking_unknown_transit_adds_hint():
    result = get_check("min_parking")(SF, {"parking_spaces": 2})
    assert "AB 2097" in result.message


# ----------------------------------------------------------------------------- adu_allowance
ADU = {
    "max_detached_sqft": 1200,
    "by_right_sqft": 800,
    "max_height_ft": 16,
    "max_height_near_transit_ft": 18,
    "max_height_attached_ft": 25,
    "side_rear_setback_ft": 4,
    "jadu_max_sqft": 500,
}


@pytest.mark.parametrize(
    "facts,status",
    [
        (
            {
                "adu_type": "detached",
                "adu_floor_area_sqft": 1200,
                "adu_height_ft": 16,
                "adu_side_setback_ft": 4,
                "adu_rear_setback_ft": 4,
            },
            "pass",
        ),
        ({"adu_type": "detached", "adu_floor_area_sqft": 1201}, "fail"),
        ({"adu_type": "detached", "adu_floor_area_sqft": 800, "adu_height_ft": 17}, "fail"),
        (
            {
                "adu_type": "detached",
                "adu_floor_area_sqft": 800,
                "adu_height_ft": 18,
                "near_major_transit": True,
            },
            "pass",
        ),
        (
            {
                "adu_type": "detached",
                "adu_floor_area_sqft": 800,
                "adu_height_ft": 18,
                "near_major_transit": False,
            },
            "fail",
        ),
        ({"adu_type": "attached", "adu_floor_area_sqft": 800, "adu_height_ft": 25}, "pass"),
        ({"adu_type": "detached", "adu_floor_area_sqft": 800, "adu_side_setback_ft": 3.9}, "fail"),
        ({"adu_type": "jadu", "adu_floor_area_sqft": 500}, "pass"),
        ({"adu_type": "jadu", "adu_floor_area_sqft": 501}, "fail"),
        ({"adu_type": "detached"}, "needs_info"),
    ],
)
def test_adu_allowance(facts, status):
    result = get_check("adu_allowance")(ADU, facts)
    assert result.status == status, result.message


# ----------------------------------------------------------------------------- informational
def test_informational_is_not_applicable():
    result = get_check("informational")({"summary": "just text"}, {})
    assert result.status == "not_applicable"
    assert result.message == "just text"


# ----------------------------------------------------------------------------- Phase 2 branches
@pytest.mark.parametrize(
    "facts,status,limit",
    [
        (
            {
                "height_district": "1",
                "proposed_height_ft": 32,
                "roof_slope_pct": 30,
                "height_datum": "grade",
            },
            "pass",
            33,
        ),
        (
            {"height_district": "1", "proposed_height_ft": 34, "height_datum": "datum"},
            "fail",
            33,
        ),
        (
            {
                "height_district": "1",
                "proposed_height_ft": 32,
                "roof_slope_pct": 30,
                "height_datum": "unknown",
            },
            "needs_info",
            33,
        ),
        ({"height_district": "1", "height_datum": "unknown"}, "needs_info", 33),  # no height either
        (
            {"height_district": "2", "proposed_height_ft": 90, "height_datum": "unknown"},
            "not_applicable",
            None,
        ),  # no numeric limit: the datum does not matter
    ],
)
def test_max_height_datum(facts, status, limit):
    result = get_check("max_height")(BMO, facts)
    assert result.status == status, result.message
    assert result.limit == limit


def test_max_height_unknown_datum_message_asks_for_the_datum():
    result = get_check("max_height")(
        BMO, {"height_district": "1", "proposed_height_ft": 34.5, "height_datum": "unknown"}
    )
    assert result.status == "needs_info"
    assert result.measured == 34.5
    assert "datum" in result.message
    assert "34.5 ft" in result.message
    assert "33 ft" in result.message


UNCOVERED_SF = {"spaces_per_dwelling": 2, "ab2097_transit_exemption": True}


@pytest.mark.parametrize(
    "params,facts,status,measured,limit",
    [
        (SF, {"parking_spaces": 2, "parking_covered": 2}, "pass", 2, 2),
        (SF, {"parking_spaces": 3, "parking_covered": 1}, "fail", 1, 2),  # total ok, covered short
        (SF, {"parking_spaces": 2, "parking_covered": 0}, "fail", 0, 2),
        (SF, {"parking_covered": 2}, "pass", 2, 2),  # covered spaces are spaces
        (SF, {"parking_covered": 1}, "fail", 1, 2),
        (SF, {"parking_spaces": 1, "parking_covered": 2}, "fail", 1, 2),  # total short
        (SF, {"parking_covered": 0, "near_major_transit": True}, "not_applicable", None, 0),
        (
            UNCOVERED_SF,
            {"parking_spaces": 2, "parking_covered": 0},
            "pass",
            2,
            2,
        ),  # rule not covered
        (UNCOVERED_SF, {"parking_covered": 2}, "needs_info", None, 2),  # total still required
    ],
)
def test_min_parking_covered(params, facts, status, measured, limit):
    result = get_check("min_parking")(params, facts)
    assert result.status == status, result.message
    assert result.measured == measured
    assert result.limit == limit


def test_min_parking_covered_shortfall_message_says_covered():
    result = get_check("min_parking")(SF, {"parking_spaces": 2, "parking_covered": 1})
    assert result.status == "fail"
    assert "1 covered parking space(s) is below the required 2 covered" in result.message
    assert "AB 2097" in result.message  # transit still unknown


def test_min_parking_pass_message_unchanged_with_covered_fact():
    with_covered = get_check("min_parking")(SF, {"parking_spaces": 2, "parking_covered": 2})
    without = get_check("min_parking")(SF, {"parking_spaces": 2})
    assert with_covered.message == without.message


@pytest.mark.parametrize(
    "facts,status",
    [
        ({"adu_present": False}, "not_applicable"),
        (
            {"adu_present": False, "adu_type": "detached", "adu_floor_area_sqft": 900},
            "not_applicable",
        ),
        ({}, "not_applicable"),  # nothing about an ADU at all
        ({"stories": 2, "near_major_transit": True}, "not_applicable"),
        ({"adu_present": None, "adu_type": None}, "not_applicable"),
        ({"adu_present": True}, "needs_info"),
        ({"adu_type": "detached"}, "needs_info"),
        ({"adu_present": True, "adu_type": "jadu", "adu_floor_area_sqft": 450}, "pass"),
        ({"adu_present": True, "adu_type": "detached", "adu_floor_area_sqft": 1250}, "fail"),
        ({"adu_floor_area_sqft": 800}, "pass"),  # area alone implies an ADU (detached rules)
    ],
)
def test_adu_allowance_presence(facts, status):
    result = get_check("adu_allowance")(ADU, facts)
    assert result.status == status, result.message


def test_adu_allowance_absent_message():
    result = get_check("adu_allowance")(ADU, {"adu_present": False})
    assert result.message == "No ADU proposed on the drawings."
    assert result.measured is None and result.limit is None
