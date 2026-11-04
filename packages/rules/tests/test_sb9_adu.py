"""SB 9 eligibility matrix and ADU allowances."""

from __future__ import annotations

import pytest

from lapc_rules import RulePack, SiteFacts, adu_allowances, parse_zone_string, sb9_eligibility


@pytest.mark.parametrize(
    "zone,site,expected",
    [
        ("R1-1", SiteFacts(lot_area_sqft=6000), "likely"),
        ("RS-1", SiteFacts(), "likely"),
        ("RE40-1-H", SiteFacts(), "likely"),
        ("RA-1", SiteFacts(), "likely"),
        ("R1V2-1-RIO", SiteFacts(), "likely"),
        ("R1-1", SiteFacts(hpoz=True), "unlikely"),
        ("R1-1", SiteFacts(historic_resource=True), "unlikely"),
        ("R1-1", SiteFacts(hpoz=True, vhfhsz=True), "unlikely"),
        ("R1-1", SiteFacts(vhfhsz=True), "conditional"),
        ("R1-1", SiteFacts(alquist_priolo=True), "conditional"),
        ("R1-1", SiteFacts(coastal_zone=True), "conditional"),
        ("R1-1", SiteFacts(flood_zone=True), "conditional"),
        ("R1-1", SiteFacts(hpoz=True, flood_zone=True), "unlikely"),
        ("R1-1", SiteFacts(vhfhsz=True, alquist_priolo=True), "conditional"),
        ("R1-1", SiteFacts(liquefaction=True), "likely"),
        ("R3-1", SiteFacts(), "not_applicable"),
        ("RD1.5-1-O", SiteFacts(), "not_applicable"),
        ("R2-1", SiteFacts(), "not_applicable"),
        ("C2-1VL", SiteFacts(), "not_applicable"),
    ],
)
def test_sb9_matrix(pack: RulePack, zone, site, expected):
    eligibility, reasons, citation = sb9_eligibility(parse_zone_string(zone), site, pack)
    assert eligibility == expected
    assert reasons, "every outcome must carry at least one reason"
    assert citation.code == "Gov. Code"
    assert "65852.21" in citation.section


def test_sb9_reasons_name_the_trigger(pack: RulePack):
    _, reasons, _ = sb9_eligibility(
        parse_zone_string("R1-1"), SiteFacts(hpoz=True, vhfhsz=True), pack
    )
    text = " ".join(reasons)
    assert "Historic Preservation Overlay Zone" in text
    assert "Fire Hazard" in text
    _, reasons, _ = sb9_eligibility(parse_zone_string("R1-1"), SiteFacts(flood_zone=True), pack)
    assert any("65913.4(a)(6)(G)" in r for r in reasons)


def test_sb9_likely_reason_names_what_was_screened(pack: RulePack):
    _, reasons, _ = sb9_eligibility(parse_zone_string("R1-1"), SiteFacts(), pack)
    text = " ".join(reasons)
    assert "FEMA flood hazard area" in text and "not screened" in text
    assert "none of the mapped" not in text


def test_sb9_small_lot_notes_lot_split_limit(pack: RulePack):
    _, reasons, _ = sb9_eligibility(parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=2000), pack)
    assert any("urban lot split" in r for r in reasons)


def test_sb9_uses_default_pack_when_none_given():
    eligibility, _, _ = sb9_eligibility(parse_zone_string("R1-1"), SiteFacts())
    assert eligibility == "likely"


def test_adu_allowances_r1(pack: RulePack):
    items = adu_allowances(parse_zone_string("R1-1"), SiteFacts(), pack)
    by_key = {i.key: i for i in items}
    assert set(by_key) == {"adu_max_sqft", "adu_height_ft", "adu_setback_ft", "jadu_max_sqft"}
    assert by_key["adu_max_sqft"].value == 1200
    assert "800 sq ft" in by_key["adu_max_sqft"].value_text
    assert by_key["adu_height_ft"].value == 16
    assert "18 ft" in by_key["adu_height_ft"].value_text
    assert by_key["adu_setback_ft"].value == 4
    assert by_key["jadu_max_sqft"].value == 500
    assert by_key["adu_setback_ft"].citation.section == "12.22 A.33"
    assert "No ADU parking" in by_key["adu_setback_ft"].notes


def test_adu_height_near_transit(pack: RulePack):
    items = {
        i.key: i
        for i in adu_allowances(parse_zone_string("R3-1"), SiteFacts(near_major_transit=True), pack)
    }
    assert items["adu_height_ft"].value == 18
    far = {
        i.key: i
        for i in adu_allowances(
            parse_zone_string("R3-1"), SiteFacts(near_major_transit=False), pack
        )
    }
    assert far["adu_height_ft"].value == 16
    assert "18 ft" not in far["adu_height_ft"].value_text


def test_adu_allowances_available_in_every_residential_zone(pack: RulePack):
    for zone in pack.zones:
        assert len(adu_allowances(parse_zone_string(f"{zone.code}-1"), SiteFacts(), pack)) == 4, (
            zone.code
        )


def test_adu_allowances_empty_for_non_residential(pack: RulePack):
    assert adu_allowances(parse_zone_string("M1-1"), SiteFacts(), pack) == []


def test_adu_allowances_default_pack():
    assert len(adu_allowances(parse_zone_string("R1-1"), SiteFacts())) == 4
