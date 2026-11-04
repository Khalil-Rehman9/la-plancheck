"""build_envelope / applicable_rules / run_check behaviour on the shipped pack."""

from __future__ import annotations

from datetime import date

import pytest

from lapc_rules import (
    AppliesTo,
    Citation,
    Rule,
    RulePack,
    SiteFacts,
    applicable_rules,
    build_envelope,
    parse_zone_string,
    run_check,
)
from lapc_rules.envelope import KEY_ORDER, conditions_met

CIT = Citation(
    code="LAMC",
    section="12.21.1 A.1",
    title="Height",
    url="https://codelibrary.amlegal.com/codes/los_angeles/latest/lamc/0-0-0-129640",
)


def _rule(rule_id: str, **applies) -> Rule:
    return Rule(
        id=rule_id,
        title=rule_id,
        applies_to=AppliesTo(zones=["R1"], **applies),
        category="height",
        check="max_height",
        params={"height_ft": 33},
        citation=CIT,
        explanation="x",
        effective_date=date(2025, 1, 1),
        review_status="needs_verification",
    )


def test_r1_flat_envelope(pack: RulePack):
    env = build_envelope(
        pack, parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=6000, lot_depth_ft=120)
    )
    assert env.zone_class == "R1"
    assert env.rules_pack == pack.pack_id
    assert env.rules_version == "2025.1"
    assert env.effective_date == date(2025, 1, 1)
    assert env.get("max_height_ft").value == 33
    assert "28 ft" in env.get("max_height_ft").value_text
    assert env.get("max_height_ft").rule_id == "bmo.height.single_family"
    assert env.get("max_far").value == 0.45
    assert env.get("max_rfa_sqft").value == 2700
    assert env.get("max_rfa_sqft").rule_id == "bmo.rfa.r1"
    assert env.get("front_setback_ft").value == 20  # 20% of 120 = 24 -> capped at 20
    assert env.get("side_setback_ft").value == 5
    assert env.get("rear_setback_ft").value == 15
    assert env.get("max_density_units").value == 1
    assert env.get("parking_spaces").value == 2
    assert env.get("adu_max_sqft").value == 1200
    assert env.get("jadu_max_sqft").value == 500
    assert env.get("max_lot_coverage_pct") is None  # plain R1 has no coverage rule
    assert env.get("hcr_regulations") is None
    for item in env.items:
        assert item.citation.section
        assert item.review_status in {"verified", "needs_verification"}


def test_r1_hillside_substitutes_bho_rules(pack: RulePack):
    env = build_envelope(
        pack,
        parse_zone_string("R1-1"),
        SiteFacts(lot_area_sqft=6000, hillside_area=True, average_slope_pct=35),
    )
    height = env.get("max_height_ft")
    assert height.rule_id == "bho.height.single_family"
    assert height.citation.section.startswith("12.21 C.10")
    assert height.conditions == "hillside_area=true"
    rfa = env.get("max_rfa_sqft")
    assert rfa.rule_id == "bho.rfa.r1"
    assert rfa.value == 2400  # 0.40 band x 6,000
    assert env.get("max_far").value == 0.4
    assert all(i.rule_id not in {"bmo.rfa.r1", "bmo.height.single_family"} for i in env.items)


def test_r1_hillside_without_slope_reports_band_table(pack: RulePack):
    env = build_envelope(
        pack, parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=6000, hillside_area=True)
    )
    far = env.get("max_far")
    assert far.value is None
    assert "0-15% slope: 0.5" in far.value_text
    assert "100%+ slope: 0.25" in far.value_text
    rfa = env.get("max_rfa_sqft")
    assert rfa.value is None
    assert "3,000 sq ft" in rfa.value_text  # 0.5 x 6000 listed for the first band


def test_hcr_adds_informational_item(pack: RulePack):
    env = build_envelope(
        pack,
        parse_zone_string("R1-1-HCR"),
        SiteFacts(lot_area_sqft=6000, hillside_area=True, hcr=True),
    )
    item = env.get("hcr_regulations")
    assert item is not None
    assert item.citation.section == "13.20"
    assert item.value is None


def test_r1h_hillside_variation_uses_its_own_tier_on_hillside_lots(pack: RulePack):
    """R1H zones exist for hillside neighbourhoods: their tier governs there, not bho.rfa.r1."""
    hill = build_envelope(
        pack,
        parse_zone_string("R1H1-1"),
        SiteFacts(lot_area_sqft=6000, hillside_area=True, average_slope_pct=20),
    )
    assert hill.get("max_far").rule_id == "r1h.rfa.tier1"
    assert hill.get("max_rfa_sqft").value == 3300
    assert "bho.rfa.r1" not in {i.rule_id for i in hill.items}
    flat = build_envelope(pack, parse_zone_string("R1H3-1"), SiteFacts(lot_area_sqft=6000))
    assert flat.get("max_far").rule_id == "r1h.rfa.tier3"
    assert flat.get("max_rfa_sqft").value == 2100
    # The V/F/R variations still fall back to the BHO slope-band table on hillside lots.
    r1v = build_envelope(
        pack, parse_zone_string("R1V1-1"), SiteFacts(lot_area_sqft=6000, hillside_area=True)
    )
    assert r1v.get("max_far").rule_id == "bho.rfa.r1"


def test_re_zones_emit_lot_area_per_unit_like_other_single_family_zones(pack: RulePack):
    for code, per_unit in (("RE9", 9000), ("RE15", 15000), ("RE40", 40000)):
        env = build_envelope(pack, parse_zone_string(f"{code}-1"), SiteFacts(lot_area_sqft=50000))
        assert env.get("lot_area_per_unit_sqft").value == per_unit, code
        assert env.get("max_density_units").value == 1, code


def test_sb9_summary_is_not_an_envelope_row(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=6000))
    assert env.get("sb9_summary") is None
    assert all(i.key in KEY_ORDER for i in env.items)


def test_r1_side_yard_narrow_lot_clause(pack: RulePack):
    zone = parse_zone_string("R1-1")
    narrow = build_envelope(pack, zone, SiteFacts(lot_area_sqft=4000, lot_width_ft=40)).get(
        "side_setback_ft"
    )
    assert narrow.value == 4
    assert "10% of the 40 ft lot width" in narrow.value_text
    tiny = build_envelope(pack, zone, SiteFacts(lot_area_sqft=2500, lot_width_ft=25)).get(
        "side_setback_ft"
    )
    assert tiny.value == 3
    wide = build_envelope(pack, zone, SiteFacts(lot_area_sqft=6000, lot_width_ft=50)).get(
        "side_setback_ft"
    )
    assert wide.value == 5
    unknown = build_envelope(pack, zone, SiteFacts(lot_area_sqft=6000)).get("side_setback_ft")
    assert unknown.value == 5
    assert "10% of lot width (min 3 ft) on lots under 50 ft wide" in unknown.value_text
    assert "up to 16 ft" in unknown.value_text


def test_rd1_5_density_math(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("RD1.5-1-O"), SiteFacts(lot_area_sqft=7500))
    assert env.get("lot_area_per_unit_sqft").value == 1500
    assert env.get("max_density_units").value == 5
    env2 = build_envelope(pack, parse_zone_string("RD1.5-1"), SiteFacts(lot_area_sqft=7499))
    assert env2.get("max_density_units").value == 4
    env3 = build_envelope(pack, parse_zone_string("RD1.5-1"), SiteFacts())
    assert env3.get("max_density_units").value is None
    assert "lot area unknown" in env3.get("max_density_units").value_text


def test_r3_open_space_and_density(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R3-1"), SiteFacts(lot_area_sqft=6000))
    assert env.get("max_density_units").value == 7
    open_space = env.get("open_space_sqft")
    assert open_space.value == 700
    assert "1,225 sq ft" in open_space.value_text
    assert open_space.citation.section == "12.21 G.2"
    assert env.get("max_height_ft").value == 45
    assert env.get("max_far").value == 3.0
    assert env.get("front_setback_ft").value == 15


def test_r3_small_lot_open_space_not_required(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R3-1"), SiteFacts(lot_area_sqft=4000))  # 5 units
    assert env.get("open_space_sqft").value == 0
    assert "Not required below 6 units" in env.get("open_space_sqft").value_text


def test_r2_density(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R2-1"), SiteFacts(lot_area_sqft=5000))
    assert env.get("max_density_units").value == 2
    assert env.get("max_height_ft").value == 45


@pytest.mark.parametrize(
    "zone,height,stories",
    [("R3-1VL", 45, 3), ("R3-1XL", 30, 2), ("RD2-1L", 75, 6), ("R3-1", 45, None)],
)
def test_multi_family_height_districts(pack: RulePack, zone, height, stories):
    env = build_envelope(pack, parse_zone_string(zone), SiteFacts(lot_area_sqft=5000))
    assert env.get("max_height_ft").value == height
    if stories is None:
        assert env.get("max_stories") is None
    else:
        assert env.get("max_stories").value == stories


def test_height_district_2_has_no_numeric_height(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R3-2"), SiteFacts(lot_area_sqft=5000))
    item = env.get("max_height_ft")
    assert item.value is None
    assert "6:1" in item.value_text


@pytest.mark.parametrize(
    "zone,far",
    [
        ("R3-1", 3.0),
        ("R3-1VL", 3.0),
        ("RD1.5-1XL", 3.0),
        ("R3-2", 6.0),
        ("R2-3", 10.0),
        ("R3-4", 13.0),
    ],
)
def test_multi_family_far_follows_the_height_district(pack: RulePack, zone, far):
    """The FAR row must agree with the height row (6:1 governs in HD 2, and so on)."""
    env = build_envelope(pack, parse_zone_string(zone), SiteFacts(lot_area_sqft=5000))
    item = env.get("max_far")
    assert item.value == far
    assert f"{far:g}:1" in item.value_text
    assert item.notes is None or "default entry" not in item.notes


def test_multi_family_far_without_height_district_uses_default(pack: RulePack):
    item = build_envelope(pack, parse_zone_string("R3"), SiteFacts(lot_area_sqft=5000)).get(
        "max_far"
    )
    assert item.value == 3.0
    assert "default entry" in item.notes


def test_missing_height_district_uses_default_with_note(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R1"), SiteFacts(lot_area_sqft=5000))
    item = env.get("max_height_ft")
    assert item.value == 33
    assert "default entry" in item.notes


def test_parking_single_family_cases(pack: RulePack):
    zone = parse_zone_string("R1-1")
    base = build_envelope(pack, zone, SiteFacts(lot_area_sqft=5000)).get("parking_spaces")
    assert base.value == 2
    assert "AB 2097" in base.notes
    near = build_envelope(pack, zone, SiteFacts(lot_area_sqft=5000, near_major_transit=True)).get(
        "parking_spaces"
    )
    assert near.value == 0
    assert "AB 2097" in near.value_text
    far = build_envelope(pack, zone, SiteFacts(lot_area_sqft=5000, near_major_transit=False)).get(
        "parking_spaces"
    )
    assert far.value == 2
    assert far.notes is None or "AB 2097" not in far.notes


def test_parking_multi_family_range(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R3-1"), SiteFacts(lot_area_sqft=6000))
    item = env.get("parking_spaces")
    assert item.value == 7
    assert "7 to 14 spaces for 7 units" in item.value_text


def test_ab2097_informational_only_when_near_transit(pack: RulePack):
    zone = parse_zone_string("R3-1")
    assert (
        build_envelope(pack, zone, SiteFacts(near_major_transit=True)).get("ab2097_parking")
        is not None
    )
    assert (
        build_envelope(pack, zone, SiteFacts(near_major_transit=None)).get("ab2097_parking") is None
    )
    assert (
        build_envelope(pack, zone, SiteFacts(near_major_transit=False)).get("ab2097_parking")
        is None
    )


def test_re_side_yard_uses_lot_width(pack: RulePack):
    zone = parse_zone_string("RE15-1-H")
    assert build_envelope(pack, zone, SiteFacts(lot_width_ft=80)).get("side_setback_ft").value == 8
    assert (
        build_envelope(pack, zone, SiteFacts(lot_width_ft=200)).get("side_setback_ft").value == 10
    )
    unknown = build_envelope(pack, zone, SiteFacts()).get("side_setback_ft")
    assert unknown.value == 10
    assert "maximum required value is shown" in unknown.notes


def test_r1_variation_zone_has_lot_coverage_and_tier_far(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R1V2-1-RIO"), SiteFacts(lot_area_sqft=6000))
    assert env.get("max_lot_coverage_pct").value == 40
    assert env.get("max_far").value == 0.45
    env3 = build_envelope(pack, parse_zone_string("R1R3-1"), SiteFacts(lot_area_sqft=6000))
    assert env3.get("max_far").value == 0.35


def test_small_lot_note(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=4000))
    assert "smaller than the zone minimum" in env.get("min_lot_area_sqft").notes


def test_non_residential_zone_has_empty_envelope(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("C2-1VL"), SiteFacts(lot_area_sqft=5000))
    assert env.items == []
    assert env.zone_class == "C2"


def test_items_follow_contract_key_order(pack: RulePack):
    env = build_envelope(
        pack, parse_zone_string("R3-1XL"), SiteFacts(lot_area_sqft=6000, near_major_transit=True)
    )
    keys = [i.key for i in env.items]
    contract_keys = [k for k in keys if k in KEY_ORDER]
    assert contract_keys == sorted(contract_keys, key=KEY_ORDER.index)
    # Informational keys sit at the end of KEY_ORDER, after every numeric contract key.
    assert keys.index("ab2097_parking") > max(
        keys.index(k) for k in contract_keys if k != "ab2097_parking"
    )


def test_applicable_rules_honour_conditions(pack: RulePack):
    zone = parse_zone_string("R1-1")
    flat_ids = {r.id for r in applicable_rules(pack, zone, SiteFacts())}
    hill_ids = {r.id for r in applicable_rules(pack, zone, SiteFacts(hillside_area=True, hcr=True))}
    assert "bmo.rfa.r1" in flat_ids and "bho.rfa.r1" not in flat_ids
    assert "bho.rfa.r1" in hill_ids and "bmo.rfa.r1" not in hill_ids
    assert "hcr.informational" in hill_ids and "hcr.informational" not in flat_ids
    assert "r1.lot_area" in flat_ids and "r1.lot_area" in hill_ids


def test_conditions_met_height_district_and_transit():
    zone = parse_zone_string("R1-1VL")
    assert conditions_met(
        AppliesTo(zones=["R1"], height_district=["1VL", "1XL"]), zone, SiteFacts()
    )
    assert not conditions_met(AppliesTo(zones=["R1"], height_district=["1"]), zone, SiteFacts())
    assert not conditions_met(
        AppliesTo(zones=["R1"], near_major_transit=True), zone, SiteFacts(near_major_transit=None)
    )
    assert conditions_met(
        AppliesTo(zones=["R1"], near_major_transit=False), zone, SiteFacts(near_major_transit=False)
    )


def test_more_specific_rule_wins_and_notes_superseded(pack: RulePack):
    generic = _rule("test.generic")
    specific = _rule("test.specific", hillside_area=True)
    specific = specific.model_copy(update={"params": {"height_ft": 30}})
    mini = pack.model_copy(update={"rules": [generic, specific]})
    env = build_envelope(mini, parse_zone_string("R1-1"), SiteFacts(hillside_area=True))
    item = env.get("max_height_ft")
    assert item.rule_id == "test.specific"
    assert item.value == 30
    assert "Supersedes test.generic" in item.notes
    flat = build_envelope(mini, parse_zone_string("R1-1"), SiteFacts())
    assert flat.get("max_height_ft").rule_id == "test.generic"


def test_run_check_stamps_rule_id(pack: RulePack):
    rule = pack.get_rule("r1.rear_yard")
    result = run_check(rule, {"rear_setback_ft": 10})
    assert result.rule_id == "r1.rear_yard"
    assert result.status == "fail"
    assert result.limit == 15
    assert run_check(rule, {}).status == "needs_info"


def test_run_check_hillside_rfa_from_pack(pack: RulePack):
    rule = pack.get_rule("bho.rfa.r1")
    ok = run_check(
        rule, {"average_slope_pct": 20, "lot_area_sqft": 10000, "proposed_rfa_sqft": 4500}
    )
    assert ok.status == "pass" and ok.limit == 4500
    bad = run_check(
        rule, {"average_slope_pct": 20, "lot_area_sqft": 10000, "proposed_rfa_sqft": 4501}
    )
    assert bad.status == "fail"


def test_envelope_round_trips_through_json(pack: RulePack):
    env = build_envelope(pack, parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=6000))
    payload = env.model_dump_json()
    assert type(env).model_validate_json(payload) == env
