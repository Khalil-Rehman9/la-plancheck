"""Content invariants of the shipped YAML pack: citations, review status, coverage."""

from __future__ import annotations

import re

import pytest

from lapc_rules import RulePack, SiteFacts, build_envelope, parse_zone_string
from lapc_rules.zones import SINGLE_FAMILY_FAMILIES

#: docs/RULES_AUTHORING.md: explanations are for homeowners and never say "approved"/"compliant"
#: (the agent prompt rejects summaries that quote these words).
FORBIDDEN_EXPLANATION_WORDS = ("approved", "compliant")

SECTION_RE = re.compile(
    r"^\d{2}\.\d{2}(\.\d+)?( [A-Z](\.\d+)?)?(\([a-z]\))?$|^\d{5}(\.\d+)?( / \d{5}(\.\d+)?)?$"
)


def test_every_rule_cites_lamc_or_gov_code_and_has_review_status(pack: RulePack):
    for rule in pack.rules:
        assert rule.citation.code in {"LAMC", "Gov. Code"}, rule.id
        assert SECTION_RE.match(rule.citation.section), (
            f"{rule.id}: odd section {rule.citation.section!r}"
        )
        assert rule.citation.url.startswith("https://"), rule.id
        assert rule.citation.title, rule.id
        assert rule.review_status in {"verified", "needs_verification"}, rule.id
        assert rule.explanation.strip(), rule.id


def test_no_explanation_or_summary_uses_forbidden_wording(pack: RulePack):
    for rule in pack.rules:
        texts = [rule.explanation, str(rule.params.get("summary", ""))]
        for word in FORBIDDEN_EXPLANATION_WORDS:
            for text in texts:
                assert not re.search(rf"\b{word}\b", text, re.IGNORECASE), (rule.id, word)


def test_no_rule_claims_verified_without_ordinance_note(pack: RulePack):
    """A rule may only be 'verified' when its notes record the ordinance checked against."""
    for rule in pack.rules:
        if rule.review_status == "verified":
            assert rule.notes and re.search(r"Ord(inance|\.)\s*(No\.)?\s*[\d,]+", rule.notes), (
                rule.id
            )


def test_zone_table_has_sections_from_contract(pack: RulePack):
    expected = {
        "RA": "12.07",
        "RE15": "12.07.01",
        "RS": "12.07.1",
        "R1": "12.08",
        "R2": "12.09",
        "RD1.5": "12.09.1",
        "R3": "12.10",
    }
    for code, section in expected.items():
        zone = pack.get_zone(code)
        assert zone is not None, code
        assert zone.lamc_section == section
        assert zone.description().endswith(f"(LAMC {section})")


@pytest.mark.parametrize(
    "code", sorted({"R1", "RS", "RE9", "RE40", "RA", "RD1.5", "RD6", "R2", "R3", "R1V1", "R1H3"})
)
def test_every_zone_has_core_rules(pack: RulePack, code: str):
    categories = {r.category for r in pack.rules_for_zone(code)}
    assert {"lot", "density", "height", "setback", "parking", "adu"} <= categories, (
        code,
        categories,
    )


def test_single_family_zones_have_sb9_and_bmo_bho(pack: RulePack):
    for zone in pack.zones:
        if zone.family in SINGLE_FAMILY_FAMILIES:
            categories = {r.category for r in pack.rules_for_zone(zone.code)}
            assert "sb9" in categories, zone.code
            checks = {r.check for r in pack.rules_for_zone(zone.code)}
            assert "max_rfa_ratio" in checks, zone.code
            if zone.code.startswith("R1H"):
                # The R1H hillside variations carry their own tier instead of the BHO band table.
                assert any(r.id.startswith("r1h.rfa") for r in pack.rules_for_zone(zone.code))
            else:
                assert "max_rfa_hillside_slope_band" in checks, zone.code


def test_multi_family_zones_have_open_space(pack: RulePack):
    for code in ("R2", "RD1.5", "R3"):
        assert any(r.check == "min_open_space" for r in pack.rules_for_zone(code)), code


def test_every_zone_builds_an_envelope_with_contract_keys(pack: RulePack):
    core = {
        "min_lot_area_sqft",
        "max_density_units",
        "max_height_ft",
        "front_setback_ft",
        "side_setback_ft",
        "rear_setback_ft",
        "parking_spaces",
        "adu_max_sqft",
    }
    for zone in pack.zones:
        env = build_envelope(
            pack, parse_zone_string(f"{zone.code}-1"), SiteFacts(lot_area_sqft=10000)
        )
        keys = {i.key for i in env.items}
        assert core <= keys, (zone.code, core - keys)
        assert len(keys) == len(env.items), f"duplicate keys for {zone.code}"


def test_zone_groups_are_consistent(pack: RulePack):
    assert set(pack.zone_groups["all_residential"]) == pack.zone_codes()
    assert (
        set(pack.zone_groups["single_family"]) | set(pack.zone_groups["multi_family"])
        == pack.zone_codes()
    )
