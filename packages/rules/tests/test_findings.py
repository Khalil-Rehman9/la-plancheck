"""Phase 2 findings layer: models, fact flattening, finding construction and ``run_checks``.

The value oracle is ``docs/dev/fixtures/plancheck_report.sample.json`` (architect-owned): the
nine findings of the Getty House sample must be reproduced exactly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest

from lapc_rules import (
    CHECK_FACT_KEYS,
    CHECK_UNITS,
    FACT_KEYS,
    FACT_SPECS,
    SEVERITY_BY_STATUS,
    CheckResult,
    Finding,
    FindingStatus,
    ParsedZone,
    Proposal,
    ProposalFact,
    RulePack,
    Severity,
    SheetRef,
    SiteFacts,
    applicable_rules,
    fact_keys_for_rule,
    facts_for_checks,
    finding_from_check,
    known_checks,
    parse_zone_string,
    primary_fact_key,
    run_checks,
)
from lapc_rules.models import CheckStatus

SAMPLE_PATH = Path(__file__).resolve().parents[3] / "docs/dev/fixtures/plancheck_report.sample.json"

GETTY_SITE = SiteFacts(lot_area_sqft=39005.8, lot_width_ft=150.01, lot_depth_ft=260.02, hpoz=True)


@pytest.fixture(scope="module")
def sample() -> dict:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sample_proposal(sample: dict) -> Proposal:
    facts = {f["key"]: ProposalFact.model_validate(f) for f in sample["facts"]}
    return Proposal(source="extraction", project_type="single_family", facts=facts)


@pytest.fixture(scope="module")
def r1() -> ParsedZone:
    return parse_zone_string("R1-1")


def _ref(page: int, text: str, bbox: list[float] | None = None) -> SheetRef:
    return SheetRef(sheet_number=f"A-{page}", page_index=page, bbox=bbox, raw_text=text)


def _fact(
    key: str, value, *, status: str = "ok", sources: list[SheetRef] | None = None
) -> ProposalFact:
    spec = FACT_SPECS[key]
    return ProposalFact(
        key=key,
        label=spec.label,
        value=value,
        unit=spec.unit,
        confidence=0.9 if status == "ok" else 0.3,
        status=status,  # type: ignore[arg-type]
        method="text_table",
        sources=sources or [],
    )


# ----------------------------------------------------------------------------- models


def test_sheet_ref_defaults_and_round_trip():
    ref = SheetRef(page_index=2, bbox=[1, 2, 3, 4], raw_text="20'-0\"")
    assert ref.coord_space == "pdf_points"
    assert ref.sheet_number is None
    again = SheetRef.model_validate_json(ref.model_dump_json())
    assert again == ref
    assert again.dedup_key() == (2, (1.0, 2.0, 3.0, 4.0), "20'-0\"")


def test_sheet_ref_dedup_key_without_bbox():
    assert SheetRef(page_index=0).dedup_key() == (0, None, None)


def test_proposal_fact_round_trip_and_value_types():
    fact = ProposalFact(key="stories", label="Stories", value=2, confidence=0.9, method="vision")
    assert isinstance(fact.value, int)
    assert fact.status == "ok"
    assert fact.sources == []
    assert ProposalFact.model_validate_json(fact.model_dump_json()) == fact
    flag = ProposalFact(
        key="adu_present", label="ADU", value=False, confidence=1, method="computed"
    )
    assert flag.value is False
    table = ProposalFact(
        key="floor_area_by_level",
        label="Floor area by level",
        value={"1": 3900.0, "2": 2950.0},
        confidence=0.95,
        method="text_table",
    )
    assert table.value == {"1": 3900.0, "2": 2950.0}


def test_proposal_fact_confidence_bounds():
    with pytest.raises(ValueError):
        ProposalFact(key="stories", label="Stories", value=2, confidence=1.5, method="manual")
    with pytest.raises(ValueError):
        ProposalFact(key="stories", label="Stories", value=2, confidence=0.5, method="guess")


def test_proposal_round_trip(sample_proposal: Proposal):
    dumped = sample_proposal.model_dump(mode="json")
    again = Proposal.model_validate(dumped)
    assert again == sample_proposal
    assert set(again.facts) == {f.key for f in again.facts.values()}


def test_finding_round_trip(sample: dict):
    for raw in sample["findings"]:
        finding = Finding.model_validate(raw)
        assert finding.model_dump(mode="json") == raw


def test_literals_match_phase1_statuses():
    assert set(get_args(FindingStatus)) == set(get_args(CheckStatus))
    assert set(SEVERITY_BY_STATUS) == set(get_args(FindingStatus))
    assert set(SEVERITY_BY_STATUS.values()) <= set(get_args(Severity))


# ----------------------------------------------------------------------------- from_simple


def test_from_simple_plain_values():
    proposal = Proposal.from_simple(
        {"proposed_height_ft": 30, "stories": 2, "adu_present": False}, project_type="single_family"
    )
    assert proposal.source == "manual"
    assert proposal.project_type == "single_family"
    height = proposal.facts["proposed_height_ft"]
    assert height.key == "proposed_height_ft"
    assert height.label == "Building height"
    assert height.unit == "ft"
    assert height.value == 30
    assert height.confidence == 1.0
    assert height.status == "ok"
    assert height.method == "manual"
    assert height.sources == []
    assert proposal.facts["stories"].unit == "stories"
    assert proposal.facts["adu_present"].value is False
    assert proposal.facts["adu_present"].unit is None


def test_from_simple_dict_values():
    proposal = Proposal.from_simple(
        {
            "side_setback_ft": {"value": 4.5, "unit": "ft", "confidence": 0.8, "note": "smallest"},
            "rear_setback_ft": {"value": None, "status": "needs_info", "note": "illegible"},
            "units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2},
        }
    )
    side = proposal.facts["side_setback_ft"]
    assert (side.value, side.unit, side.confidence, side.note) == (4.5, "ft", 0.8, "smallest")
    assert side.status == "ok"
    rear = proposal.facts["rear_setback_ft"]
    assert rear.status == "needs_info"
    assert rear.value is None
    assert rear.note == "illegible"
    # A dict without "value" is a dict-valued fact, not a fact spec.
    assert proposal.facts["units_by_habitable_rooms"].value == {"lt3": 2, "eq3": 2, "gt3": 2}
    assert proposal.facts["units_by_habitable_rooms"].label == "Units by habitable rooms"


def test_from_simple_none_value_is_needs_info_and_unknown_key_kept():
    proposal = Proposal.from_simple({"proposed_height_ft": None, "mystery_key": 7})
    assert proposal.facts["proposed_height_ft"].status == "needs_info"
    assert proposal.facts["mystery_key"].label == "mystery_key"
    assert proposal.facts["mystery_key"].unit is None
    assert proposal.facts["mystery_key"].value == 7


# ----------------------------------------------------------------------------- vocabulary


def test_fact_specs_pinned_labels_and_units():
    assert FACT_KEYS == tuple(FACT_SPECS)
    assert len(FACT_KEYS) == 30
    assert FACT_SPECS["lot_area_sqft"].model_dump() == {
        "label": "Lot area",
        "unit": "sq ft",
        "kind": "site",
    }
    assert FACT_SPECS["side_setback_ft"].label == "Side setback (smallest)"
    assert FACT_SPECS["proposed_rfa_sqft"].label == "Residential floor area (total)"
    assert FACT_SPECS["parking_spaces"].label == "Parking spaces (total)"
    assert FACT_SPECS["height_datum"].unit is None
    assert FACT_SPECS["units_by_habitable_rooms"].unit == "units"
    assert FACT_SPECS["adu_present"].kind == "proposal"
    site_keys = {k for k, s in FACT_SPECS.items() if s.kind == "site"}
    assert site_keys == {
        "lot_area_sqft",
        "lot_width_ft",
        "lot_depth_ft",
        "average_slope_pct",
        "height_district",
        "near_major_transit",
        "buildable_area_sqft",
    }


def test_sample_fact_labels_and_units_match_fact_specs(sample: dict):
    for raw in sample["facts"]:
        spec = FACT_SPECS[raw["key"]]
        assert raw["label"] == spec.label, raw["key"]
        assert raw["unit"] == spec.unit, raw["key"]


def test_check_fact_keys_cover_every_registered_check():
    for name in known_checks():
        if name.startswith("_test"):
            continue  # registered by another test module
        assert name in CHECK_FACT_KEYS, name
        assert name in CHECK_UNITS, name


def test_every_check_fact_key_is_in_fact_keys():
    for name, keys in CHECK_FACT_KEYS.items():
        for key in keys:
            for yard in ("front", "side", "rear"):
                assert key.format(yard=yard) in FACT_KEYS, (name, key)


def test_check_units_values():
    assert CHECK_UNITS["max_height"] == "ft"
    assert CHECK_UNITS["max_lot_coverage"] == "%"
    assert CHECK_UNITS["informational"] is None
    assert set(CHECK_UNITS) == set(CHECK_FACT_KEYS)


def test_primary_fact_key_resolves_yard(pack: RulePack):
    assert primary_fact_key(pack.get_rule("r1.front_yard")) == "front_setback_ft"
    assert primary_fact_key(pack.get_rule("r1.side_yard")) == "side_setback_ft"
    assert primary_fact_key(pack.get_rule("r1.rear_yard")) == "rear_setback_ft"
    assert primary_fact_key(pack.get_rule("bmo.height.single_family")) == "proposed_height_ft"
    assert primary_fact_key(pack.get_rule("r1.lot_area")) == "lot_area_sqft"
    assert primary_fact_key(pack.get_rule("sb9.single_family")) == ""


def test_fact_keys_for_rule_defaults_to_front_yard(pack: RulePack):
    rule = pack.get_rule("r1.front_yard").model_copy(update={"params": {"min_ft": 10}})
    assert fact_keys_for_rule(rule)[0] == "front_setback_ft"
    assert fact_keys_for_rule(pack.get_rule("r1.rear_yard")) == [
        "rear_setback_ft",
        "lot_depth_ft",
        "lot_width_ft",
        "stories",
    ]


def test_fact_keys_for_rule_unknown_check_is_empty(pack: RulePack):
    rule = pack.get_rule("r1.lot_area").model_copy(update={"check": "custom_check"})
    assert fact_keys_for_rule(rule) == []
    assert primary_fact_key(rule) == ""


# ----------------------------------------------------------------------------- facts_for_checks


def test_facts_for_checks_site_lot_area_wins(r1: ParsedZone):
    proposal = Proposal.from_simple({"lot_area_sqft": 39005, "stories": 2})
    facts = facts_for_checks(GETTY_SITE, r1, proposal)
    assert facts["lot_area_sqft"] == 39005.8
    assert facts["stories"] == 2


def test_facts_for_checks_proposal_lot_area_fills_a_missing_site_value(r1: ParsedZone):
    proposal = Proposal.from_simple({"lot_area_sqft": 6000})
    facts = facts_for_checks(SiteFacts(), r1, proposal)
    assert facts["lot_area_sqft"] == 6000


def test_facts_for_checks_needs_info_facts_omitted(r1: ParsedZone):
    proposal = Proposal.from_simple(
        {"rear_setback_ft": {"value": None, "status": "needs_info"}, "front_setback_ft": 20}
    )
    facts = facts_for_checks(GETTY_SITE, r1, proposal)
    assert "rear_setback_ft" not in facts
    assert facts["front_setback_ft"] == 20


def test_facts_for_checks_needs_info_with_a_value_is_still_omitted(r1: ParsedZone):
    # An extractor may keep the low-confidence reading in ``value``; the status governs.
    proposal = Proposal.from_simple(
        {"rear_setback_ft": {"value": 12, "status": "needs_info", "confidence": 0.3}}
    )
    assert "rear_setback_ft" not in facts_for_checks(GETTY_SITE, r1, proposal)


def test_facts_for_checks_height_district_from_zone():
    facts = facts_for_checks(SiteFacts(), parse_zone_string("R3-2"), None)
    assert facts["height_district"] == "2"
    proposal = Proposal.from_simple({"height_district": "1"})
    assert (
        facts_for_checks(SiteFacts(), parse_zone_string("R3-2"), proposal)["height_district"] == "2"
    )
    assert (
        facts_for_checks(SiteFacts(), parse_zone_string("R1"), proposal)["height_district"] == "1"
    )


def test_facts_for_checks_includes_site_dump_and_no_proposal(r1: ParsedZone):
    site = SiteFacts(lot_area_sqft=6000, hillside_area=True, average_slope_pct=20)
    facts = facts_for_checks(site, r1, None)
    assert facts["lot_area_sqft"] == 6000
    assert facts["hillside_area"] is True
    assert facts["average_slope_pct"] == 20
    assert facts["near_major_transit"] is None
    assert facts["height_district"] == "1"
    assert "proposed_height_ft" not in facts


def test_facts_for_checks_keeps_dict_and_bool_values(r1: ParsedZone):
    proposal = Proposal.from_simple(
        {"units_by_habitable_rooms": {"lt3": 1, "eq3": 2, "gt3": 3}, "adu_present": False}
    )
    facts = facts_for_checks(GETTY_SITE, r1, proposal)
    assert facts["units_by_habitable_rooms"] == {"lt3": 1, "eq3": 2, "gt3": 3}
    assert facts["adu_present"] is False


# ----------------------------------------------------------------------------- finding_from_check


def test_finding_from_check_fields(pack: RulePack):
    rule = pack.get_rule("r1.side_yard")
    result = CheckResult(status="fail", rule_id=rule.id, measured=4.5, limit=5, message="short")
    src = _ref(1, "4'-6\" S.Y.", [120, 300, 150, 314])
    proposal = Proposal(facts={"side_setback_ft": _fact("side_setback_ft", 4.5, sources=[src])})
    finding = finding_from_check(rule, result, proposal, 4)
    assert finding.finding_id == "f-004"
    assert finding.rule_id == "r1.side_yard"
    assert finding.title == rule.title
    assert finding.category == "setback"
    assert finding.check == "min_setback"
    assert finding.status == "fail"
    assert (finding.measured, finding.limit, finding.unit) == (4.5, 5, "ft")
    assert finding.message == "short"
    assert finding.explanation == rule.explanation
    assert finding.citation == rule.citation
    assert finding.sheet_refs == [src]
    assert finding.fact_keys == ["side_setback_ft", "lot_depth_ft", "lot_width_ft", "stories"]
    assert finding.review_status == rule.review_status
    assert finding.severity == "blocker"


@pytest.mark.parametrize(
    "status,severity",
    [("fail", "blocker"), ("needs_info", "caution"), ("pass", "info"), ("not_applicable", "info")],
)
def test_finding_severity_by_status(pack: RulePack, status, severity):
    rule = pack.get_rule("r1.lot_area")
    finding = finding_from_check(rule, CheckResult(status=status, message="m"), None, 1)
    assert finding.severity == severity
    assert finding.finding_id == "f-001"


def test_finding_sheet_refs_union_includes_needs_info_facts_and_dedups(pack: RulePack):
    rule = pack.get_rule("r1.rear_yard")
    rear_src = _ref(1, "1?'-0\" R.Y.", [300, 640, 340, 654])
    stories_src = _ref(0, "STORIES: 2", [72, 552, 310, 566])
    duplicate = SheetRef(
        sheet_number="other", page_index=0, bbox=[72, 552, 310, 566], raw_text="STORIES: 2"
    )
    proposal = Proposal(
        facts={
            "rear_setback_ft": _fact(
                "rear_setback_ft", None, status="needs_info", sources=[rear_src]
            ),
            "stories": _fact("stories", 2, sources=[stories_src, duplicate]),
            "lot_depth_ft": _fact("lot_depth_ft", 260, sources=[_ref(1, "260.02'")]),
            "proposed_height_ft": _fact("proposed_height_ft", 30, sources=[_ref(3, "30'")]),
        }
    )
    result = CheckResult(status="needs_info", message="Missing fact(s): rear_setback_ft.")
    finding = finding_from_check(rule, result, proposal, 5)
    assert [r.raw_text for r in finding.sheet_refs] == ["1?'-0\" R.Y.", "260.02'", "STORIES: 2"]
    assert finding.sheet_refs[2].sheet_number == "A-0"  # first occurrence kept


def test_finding_sheet_refs_empty_without_proposal_or_sources(pack: RulePack):
    rule = pack.get_rule("r1.lot_area")
    result = CheckResult(status="pass", measured=6000, limit=5000, message="ok")
    assert finding_from_check(rule, result, None, 1).sheet_refs == []
    proposal = Proposal.from_simple({"lot_area_sqft": 6000})
    assert finding_from_check(rule, result, proposal, 1).sheet_refs == []


def test_finding_unit_comes_from_check_units_even_when_not_applicable(pack: RulePack):
    rule = pack.get_rule("adu.state_standards")
    finding = finding_from_check(
        rule,
        CheckResult(status="not_applicable", message="No ADU proposed on the drawings."),
        None,
        9,
    )
    assert finding.unit == "sq ft"
    assert finding.measured is None and finding.limit is None


# ----------------------------------------------------------------------------- value oracle


def test_value_oracle_reproduces_the_sample_findings(
    pack: RulePack, r1: ParsedZone, sample: dict, sample_proposal: Proposal
):
    findings = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    expected = sample["findings"]
    assert [f.finding_id for f in findings] == [e["finding_id"] for e in expected]
    assert [f.rule_id for f in findings] == [
        "r1.lot_area",
        "r1.density",
        "r1.front_yard",
        "r1.side_yard",
        "r1.rear_yard",
        "bmo.rfa.r1",
        "bmo.height.single_family",
        "parking.single_family",
        "adu.state_standards",
    ]
    assert [f.status for f in findings] == [
        "pass",
        "pass",
        "pass",
        "fail",
        "needs_info",
        "pass",
        "fail",
        "pass",
        "not_applicable",
    ]
    for got, exp in zip(findings, expected, strict=True):
        for field in ("measured", "limit"):
            value, want = getattr(got, field), exp[field]
            if want is None:
                assert value is None, (got.finding_id, field)
            else:
                assert value == pytest.approx(want), (got.finding_id, field)
        assert got.unit == exp["unit"], got.finding_id
        assert got.fact_keys == exp["fact_keys"], got.finding_id
        assert [r.model_dump(mode="json") for r in got.sheet_refs] == exp["sheet_refs"], (
            got.finding_id
        )
    assert [f.limit for f in findings] == pytest.approx([5000, 1, 20, 5, 15, 17552.6, 33, 2, None])
    assert findings[8].message == "No ADU proposed on the drawings."


def test_value_oracle_sheet_ref_counts(pack: RulePack, r1: ParsedZone, sample_proposal: Proposal):
    # lot_area_sqft carries two sources (the project-data line and the site plan property line),
    # so every finding that reads it has one more ref than the number of facts with sources.
    findings = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    assert [len(f.sheet_refs) for f in findings] == [2, 3, 2, 2, 2, 3, 3, 2, 1]


def test_value_oracle_is_byte_identical_to_the_sample(
    pack: RulePack, r1: ParsedZone, sample: dict, sample_proposal: Proposal
):
    findings = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    assert [f.model_dump(mode="json") for f in findings] == sample["findings"]


def test_every_finding_carries_rule_citation_and_fact_keys(
    pack: RulePack, r1: ParsedZone, sample_proposal: Proposal
):
    for finding in run_checks(pack, r1, GETTY_SITE, sample_proposal):
        assert finding.rule_id
        assert finding.citation.code and finding.citation.section
        assert finding.citation.code in ("LAMC", "Gov. Code")
        assert finding.fact_keys
        assert finding.severity == SEVERITY_BY_STATUS[finding.status]
        assert finding.review_status in ("verified", "needs_verification")
        assert "approv" not in finding.message.lower()


# ----------------------------------------------------------------------------- run_checks


def test_run_checks_without_proposal_guesses_nothing(pack: RulePack, r1: ParsedZone):
    findings = run_checks(pack, r1, GETTY_SITE, None)
    by_rule = {f.rule_id: f for f in findings}
    assert by_rule["r1.lot_area"].status == "pass"  # site facts alone
    assert by_rule["adu.state_standards"].status == "not_applicable"
    for finding in findings:
        if finding.rule_id in ("r1.lot_area", "adu.state_standards"):
            continue
        assert finding.status == "needs_info", finding.rule_id
        assert finding.measured is None, finding.rule_id
        assert finding.sheet_refs == []
    assert "sb9.single_family" not in by_rule
    assert [f.finding_id for f in findings] == [f"f-{i:03d}" for i in range(1, len(findings) + 1)]


def test_run_checks_without_proposal_lot_area_can_fail(pack: RulePack, r1: ParsedZone):
    findings = run_checks(pack, r1, SiteFacts(lot_area_sqft=4000, lot_width_ft=40), None)
    lot = next(f for f in findings if f.rule_id == "r1.lot_area")
    assert lot.status == "fail"
    assert lot.severity == "blocker"
    assert lot.sheet_refs == []


def test_run_checks_without_proposal_and_unknown_lot_is_all_needs_info(
    pack: RulePack, r1: ParsedZone
):
    findings = run_checks(pack, r1, SiteFacts(), None)
    statuses = {f.rule_id: f.status for f in findings}
    assert statuses.pop("adu.state_standards") == "not_applicable"
    assert set(statuses.values()) == {"needs_info"}


def test_run_checks_excludes_sb9_and_informational_by_default(pack: RulePack, r1: ParsedZone):
    site = SiteFacts(lot_area_sqft=6000, hcr=True, near_major_transit=True)
    rules = applicable_rules(pack, r1, site)
    assert any(r.category == "informational" for r in rules)
    assert any(r.category == "sb9" for r in rules)
    findings = run_checks(pack, r1, site, None)
    assert all(f.category not in ("sb9", "informational") for f in findings)
    with_info = run_checks(pack, r1, site, None, include_informational=True)
    assert len(with_info) > len(findings)
    assert all(f.category != "sb9" for f in with_info)
    info = [f for f in with_info if f.category == "informational"]
    assert info and all(f.status == "not_applicable" for f in info)
    assert all(f.fact_keys == [] and f.unit is None for f in info)
    assert [f.finding_id for f in with_info] == [f"f-{i:03d}" for i in range(1, len(with_info) + 1)]


def test_run_checks_follows_pack_order(pack: RulePack, r1: ParsedZone, sample_proposal: Proposal):
    findings = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    pack_index = {rule.id: i for i, rule in enumerate(pack.rules)}
    positions = [pack_index[f.rule_id] for f in findings]
    assert positions == sorted(positions)


def test_run_checks_r3_small_multifamily(pack: RulePack):
    proposal = Proposal.from_simple(
        {
            "proposed_units": 6,
            "units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2},
            "open_space_sqft": 900,
            "parking_spaces": 9,
            "proposed_height_ft": 40,
            "proposed_rfa_sqft": 9000,
            "front_setback_ft": 15,
            "side_setback_ft": 5,
            "rear_setback_ft": 15,
            "stories": 3,
        },
        project_type="small_multifamily",
    )
    site = SiteFacts(
        lot_area_sqft=10000, lot_width_ft=50, lot_depth_ft=200, near_major_transit=False
    )
    findings = run_checks(pack, parse_zone_string("R3-1"), site, proposal)
    by_rule = {f.rule_id: f for f in findings}
    assert by_rule["r3.density"].status == "pass"
    assert by_rule["r3.density"].measured == 6
    open_space = by_rule["open_space.six_plus_units"]
    assert open_space.status == "pass"
    assert open_space.limit == pytest.approx(800)
    assert open_space.unit == "sq ft"
    assert open_space.fact_keys == ["open_space_sqft", "proposed_units", "units_by_habitable_rooms"]
    parking = by_rule["parking.multi_family"]
    assert parking.status == "pass"
    assert parking.limit == pytest.approx(9)
    assert "adu.state_standards" in by_rule
    assert by_rule["adu.state_standards"].status == "not_applicable"


def test_run_checks_r3_open_space_fails_when_short(pack: RulePack):
    proposal = Proposal.from_simple(
        {"units_by_habitable_rooms": {"lt3": 2, "eq3": 2, "gt3": 2}, "open_space_sqft": 700}
    )
    findings = run_checks(pack, parse_zone_string("R3-1"), SiteFacts(lot_area_sqft=10000), proposal)
    open_space = next(f for f in findings if f.rule_id == "open_space.six_plus_units")
    assert open_space.status == "fail"
    assert open_space.severity == "blocker"
    assert open_space.measured == 700


def test_run_checks_hillside_r1_fires_bho_slope_band(pack: RulePack, r1: ParsedZone):
    site = SiteFacts(lot_area_sqft=10000, hillside_area=True, average_slope_pct=20)
    proposal = Proposal.from_simple({"proposed_rfa_sqft": 4600, "proposed_height_ft": 30})
    findings = run_checks(pack, r1, site, proposal)
    by_rule = {f.rule_id: f for f in findings}
    assert "bho.rfa.r1" in by_rule and "bmo.rfa.r1" not in by_rule
    assert "bho.height.single_family" in by_rule and "bmo.height.single_family" not in by_rule
    rfa = by_rule["bho.rfa.r1"]
    assert rfa.check == "max_rfa_hillside_slope_band"
    assert rfa.status == "fail"
    assert rfa.limit == pytest.approx(4500)
    assert rfa.fact_keys == ["proposed_rfa_sqft", "lot_area_sqft", "average_slope_pct"]
    assert rfa.citation.section.startswith("12.21 C.10")


def test_run_checks_hillside_without_slope_is_needs_info(pack: RulePack, r1: ParsedZone):
    site = SiteFacts(lot_area_sqft=10000, hillside_area=True)
    findings = run_checks(pack, r1, site, Proposal.from_simple({"proposed_rfa_sqft": 4600}))
    rfa = next(f for f in findings if f.rule_id == "bho.rfa.r1")
    assert rfa.status == "needs_info"
    assert "average_slope_pct" in rfa.message


def test_run_checks_adu_present_branches(pack: RulePack, r1: ParsedZone):
    present = Proposal.from_simple(
        {
            "adu_present": True,
            "adu_type": "detached",
            "adu_floor_area_sqft": 1000,
            "adu_height_ft": 16,
        }
    )
    finding = next(
        f for f in run_checks(pack, r1, GETTY_SITE, present) if f.rule_id == "adu.state_standards"
    )
    assert finding.status == "pass"
    assert finding.measured == 1000
    assert finding.limit == 1200
    over = Proposal.from_simple(
        {"adu_present": True, "adu_type": "detached", "adu_floor_area_sqft": 1300}
    )
    finding = next(
        f for f in run_checks(pack, r1, GETTY_SITE, over) if f.rule_id == "adu.state_standards"
    )
    assert finding.status == "fail"
    only_flag = Proposal.from_simple({"adu_present": True})
    finding = next(
        f for f in run_checks(pack, r1, GETTY_SITE, only_flag) if f.rule_id == "adu.state_standards"
    )
    assert finding.status == "needs_info"


def test_run_checks_adu_absent_branches(pack: RulePack, r1: ParsedZone):
    absent = Proposal.from_simple({"adu_present": False, "stories": 2})
    finding = next(
        f for f in run_checks(pack, r1, GETTY_SITE, absent) if f.rule_id == "adu.state_standards"
    )
    assert finding.status == "not_applicable"
    assert finding.message == "No ADU proposed on the drawings."
    no_facts = Proposal.from_simple({"stories": 2})
    finding = next(
        f for f in run_checks(pack, r1, GETTY_SITE, no_facts) if f.rule_id == "adu.state_standards"
    )
    assert finding.status == "not_applicable"


def test_run_checks_height_datum_unknown_is_needs_info(pack: RulePack, r1: ParsedZone):
    proposal = Proposal.from_simple({"proposed_height_ft": 34.5, "height_datum": "unknown"})
    height = next(
        f
        for f in run_checks(pack, r1, GETTY_SITE, proposal)
        if f.rule_id == "bmo.height.single_family"
    )
    assert height.status == "needs_info"
    assert height.severity == "caution"
    assert height.measured == 34.5
    assert height.limit == 33
    assert "datum" in height.message.lower()


def test_run_checks_covered_parking_shortfall(pack: RulePack, r1: ParsedZone):
    proposal = Proposal.from_simple(
        {"parking_spaces": 2, "parking_covered": 1, "proposed_units": 1}
    )
    parking = next(
        f
        for f in run_checks(pack, r1, GETTY_SITE, proposal)
        if f.rule_id == "parking.single_family"
    )
    assert parking.status == "fail"
    assert parking.measured == 1
    assert parking.limit == 2
    assert "covered" in parking.message


def test_run_checks_non_residential_zone_has_no_findings(pack: RulePack):
    assert run_checks(pack, parse_zone_string("C2-1"), SiteFacts(lot_area_sqft=6000), None) == []


def test_run_checks_unknown_fact_keys_are_ignored(pack: RulePack, r1: ParsedZone):
    proposal = Proposal.from_simple({"not_a_fact": 1, "proposed_units": 1})
    findings = run_checks(pack, r1, GETTY_SITE, proposal)
    density = next(f for f in findings if f.rule_id == "r1.density")
    assert density.status == "pass"
    assert all("not_a_fact" not in f.fact_keys for f in findings)


def test_run_checks_is_deterministic(pack: RulePack, r1: ParsedZone, sample_proposal: Proposal):
    first = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    second = run_checks(pack, r1, GETTY_SITE, sample_proposal)
    assert first == second
