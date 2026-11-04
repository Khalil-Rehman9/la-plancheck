"""parse_zone_string over every example pinned in the Phase 1 contract."""

from __future__ import annotations

import pytest

from lapc_rules import RulePack, parse_zone_string, zone_family
from lapc_rules.zones import SUPPORTED_ZONE_CODES, density_suffix

# (input, zone_class, family, height_district, height_district_raw, d_limitation, qualifiers,
#  overlays, is_residential, density_suffix)
CONTRACT_EXAMPLES = [
    ("R1-1", "R1", "R1", "1", "1", False, [], [], True, None),
    ("RS-1", "RS", "RS", "1", "1", False, [], [], True, None),
    ("RE15-1-H", "RE15", "RE", "1", "1", False, [], ["H"], True, "15"),
    ("RA-1", "RA", "RA", "1", "1", False, [], [], True, None),
    ("RD1.5-1", "RD1.5", "RD", "1", "1", False, [], [], True, "1.5"),
    ("R2-1VL", "R2", "R2", "1VL", "1VL", False, [], [], True, None),
    ("R3-1-O", "R3", "R3", "1", "1", False, [], ["O"], True, None),
    ("[Q]R3-1-CDO", "R3", "R3", "1", "1", False, ["Q"], ["CDO"], True, None),
    ("(T)(Q)R4-2", "R4", "R4", "2", "2", False, ["Q", "T"], [], False, None),
    ("R1-1-HCR", "R1", "R1", "1", "1", False, [], ["HCR"], True, None),
    ("R1V2-1-RIO", "R1V2", "R1", "1", "1", False, [], ["RIO"], True, None),
    ("RE40-1-H", "RE40", "RE", "1", "1", False, [], ["H"], True, "40"),
    ("R1-1D", "R1", "R1", "1", "1D", True, [], [], True, None),
    ("R1F1-1", "R1F1", "R1", "1", "1", False, [], [], True, None),
    ("R1R3-1", "R1R3", "R1", "1", "1", False, [], [], True, None),
    ("R1H1-1", "R1H1", "R1", "1", "1", False, [], [], True, None),
    ("[Q]R1-1-HCR", "R1", "R1", "1", "1", False, ["Q"], ["HCR"], True, None),
]


@pytest.mark.parametrize(
    "raw,zone_class,family,hd,hd_raw,d_lim,qualifiers,overlays,residential,suffix",
    CONTRACT_EXAMPLES,
    ids=[e[0] for e in CONTRACT_EXAMPLES],
)
def test_contract_examples(
    raw, zone_class, family, hd, hd_raw, d_lim, qualifiers, overlays, residential, suffix
):
    parsed = parse_zone_string(raw)
    assert parsed.raw == raw
    assert parsed.zone_class == zone_class
    assert parsed.zone_family == family
    assert parsed.height_district == hd
    assert parsed.height_district_raw == hd_raw
    assert parsed.d_limitation is d_lim
    assert parsed.qualifiers == qualifiers
    assert parsed.overlays == overlays
    assert parsed.is_residential is residential
    assert parsed.density_suffix == suffix


def test_unknown_zone_does_not_raise():
    parsed = parse_zone_string("C2-1VL-CDO")
    assert parsed.zone_class == "C2"
    assert parsed.zone_family == "C2"
    assert parsed.is_residential is False
    assert parsed.height_district == "1VL"
    assert parsed.overlays == ["CDO"]


@pytest.mark.parametrize("raw", ["", "   ", "-", "[Q]"])
def test_degenerate_strings(raw):
    parsed = parse_zone_string(raw)
    assert parsed.is_residential is False
    assert parsed.height_district is None


def test_lowercase_and_spaces_are_normalised():
    parsed = parse_zone_string(" r1 - 1 - hcr ")
    assert parsed.zone_class == "R1"
    assert parsed.height_district == "1"
    assert parsed.overlays == ["HCR"]


def test_d_limitation_as_separate_token():
    parsed = parse_zone_string("R3-1VL-D")
    assert parsed.height_district == "1VL"
    assert parsed.d_limitation is True
    assert parsed.overlays == []


def test_known_zones_from_pack(pack: RulePack):
    assert parse_zone_string("R4-2", pack.zone_codes()).is_residential is False
    assert parse_zone_string("RD1.5-1-O", pack.zone_codes()).is_residential is True


def test_supported_zone_codes_match_yaml(pack: RulePack):
    assert set(SUPPORTED_ZONE_CODES) == pack.zone_codes()


@pytest.mark.parametrize(
    "zone_class,family,suffix",
    [
        ("R1", "R1", None),
        ("R1V3", "R1", None),
        ("RE11", "RE", "11"),
        ("RD6", "RD", "6"),
        ("RD1.5", "RD", "1.5"),
        ("RAS3", "RAS", "3"),
        ("RW2", "RW", "2"),
        ("M1", "M1", None),
    ],
)
def test_zone_family_and_suffix(zone_class, family, suffix):
    assert zone_family(zone_class) == family
    assert density_suffix(zone_class) == suffix
