"""Phase 2 findings layer: proposal facts in, cited findings out.

The LLM (or a hand-entered form) proposes facts about a drawing set with a confidence and the
sheet references they were read from. This module never guesses: it flattens the ``ok`` facts
into the ``facts`` dict that :func:`lapc_rules.envelope.run_check` reads, runs every applicable
rule of the versioned pack and wraps each :class:`~lapc_rules.models.CheckResult` into a
:class:`Finding` that carries the rule id, the LAMC / Gov. Code citation, the facts it read and
the sheet references of those facts. A ``needs_info`` fact is left out of the facts dict so the
check itself reports ``needs_info`` instead of a value.

Everything here is pinned in ``docs/dev/PHASE2_CONTRACTS.md`` section 3; the extraction, API and
web packages import these names. Findings are a pre-check, not an approval.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .envelope import applicable_rules, run_check
from .models import (
    CheckResult,
    Citation,
    ParsedZone,
    ReviewStatus,
    Rule,
    RuleCategory,
    RulePack,
    SiteFacts,
)

ProjectType = Literal["single_family", "duplex", "small_multifamily", "adu"]
FactMethod = Literal["text_table", "dimension_string", "vision", "computed", "manual"]
FactStatus = Literal["ok", "needs_info"]
FindingStatus = Literal["pass", "fail", "needs_info", "not_applicable"]  # == CheckStatus
CoordSpace = Literal["pdf_points", "raster_px"]
Severity = Literal[
    "info", "caution", "blocker"
]  # fail -> blocker, needs_info -> caution, else info

#: Rule categories that never become findings: the SB 9 screen has its own report section.
_EXCLUDED_CATEGORIES: frozenset[str] = frozenset({"sb9"})


class SheetRef(BaseModel):
    """Where on the uploaded drawing set a fact was read from."""

    sheet_number: str | None = None  # "A-1"
    sheet_title: str | None = None  # "SITE PLAN"
    page_index: int  # 0-based page in the uploaded file
    bbox: list[float] | None = None  # [x0, y0, x1, y1] in coord_space, origin top-left
    coord_space: CoordSpace = "pdf_points"
    raw_text: str | None = None  # the text the fact was read from

    def dedup_key(self) -> tuple[int, tuple[float, ...] | None, str | None]:
        """The identity used when sheet references of several facts are merged."""
        return (self.page_index, tuple(self.bbox) if self.bbox is not None else None, self.raw_text)


class ProposalFact(BaseModel):
    """One extracted or hand-entered fact about the proposal, with provenance and confidence."""

    key: str  # one of FACT_KEYS (unknown keys are allowed but ignored by checks)
    label: str
    value: float | int | str | bool | dict[str, float] | None = None  # None when needs_info
    unit: str | None = None  # "ft", "sq ft", "spaces", "units", "stories", None
    confidence: float = Field(ge=0, le=1)
    status: FactStatus = "ok"
    method: FactMethod
    sources: list[SheetRef] = []
    note: str | None = None


class FactSpec(BaseModel):
    """Label, unit and origin (site vs. proposal) of one fact key."""

    label: str
    unit: str | None
    kind: Literal["site", "proposal"]


def _spec(label: str, unit: str | None, kind: Literal["site", "proposal"]) -> FactSpec:
    return FactSpec(label=label, unit=unit, kind=kind)


#: The one shared fact vocabulary (labels and units pinned by the Phase 2 contract).
FACT_SPECS: dict[str, FactSpec] = {
    # Site facts: from SiteFacts / the parsed zone, filled by the API, never extracted
    # (lot_area_sqft is also extractable; the Assessor value wins).
    "lot_area_sqft": _spec("Lot area", "sq ft", "site"),
    "lot_width_ft": _spec("Lot width", "ft", "site"),
    "lot_depth_ft": _spec("Lot depth", "ft", "site"),
    "average_slope_pct": _spec("Average slope", "%", "site"),
    "height_district": _spec("Height district", None, "site"),
    "near_major_transit": _spec("Near major transit", None, "site"),
    "buildable_area_sqft": _spec("Buildable area", "sq ft", "site"),
    # Proposal facts: extracted from the drawings or hand-entered.
    "building_footprint_sqft": _spec("Building footprint", "sq ft", "proposal"),
    "lot_coverage_pct": _spec("Lot coverage", "%", "proposal"),
    "proposed_rfa_sqft": _spec("Residential floor area (total)", "sq ft", "proposal"),
    "floor_area_by_level": _spec("Floor area by level", "sq ft", "proposal"),
    "proposed_height_ft": _spec("Building height", "ft", "proposal"),
    "height_datum": _spec("Height measured from", None, "proposal"),
    "roof_slope_pct": _spec("Roof slope", "%", "proposal"),
    "stories": _spec("Stories", "stories", "proposal"),
    "front_setback_ft": _spec("Front setback", "ft", "proposal"),
    "side_setback_ft": _spec("Side setback (smallest)", "ft", "proposal"),
    "rear_setback_ft": _spec("Rear setback", "ft", "proposal"),
    "parking_spaces": _spec("Parking spaces (total)", "spaces", "proposal"),
    "parking_covered": _spec("Covered parking spaces", "spaces", "proposal"),
    "parking_uncovered": _spec("Uncovered parking spaces", "spaces", "proposal"),
    "open_space_sqft": _spec("Usable open space", "sq ft", "proposal"),
    "proposed_units": _spec("Dwelling units", "units", "proposal"),
    "units_by_habitable_rooms": _spec("Units by habitable rooms", "units", "proposal"),
    "adu_present": _spec("ADU on the plans", None, "proposal"),
    "adu_type": _spec("ADU type", None, "proposal"),
    "adu_floor_area_sqft": _spec("ADU floor area", "sq ft", "proposal"),
    "adu_height_ft": _spec("ADU height", "ft", "proposal"),
    "adu_side_setback_ft": _spec("ADU side setback", "ft", "proposal"),
    "adu_rear_setback_ft": _spec("ADU rear setback", "ft", "proposal"),
}

FACT_KEYS: tuple[str, ...] = tuple(FACT_SPECS)

#: Per registered check: the fact keys it reads, primary (measured) key first. ``{yard}`` is
#: resolved from ``rule.params["yard"]`` (default ``front``) by :func:`fact_keys_for_rule`.
CHECK_FACT_KEYS: dict[str, list[str]] = {
    "max_height": [
        "proposed_height_ft",
        "height_datum",
        "roof_slope_pct",
        "stories",
        "height_district",
    ],
    "min_setback": ["{yard}_setback_ft", "lot_depth_ft", "lot_width_ft", "stories"],
    "max_rfa_ratio": ["proposed_rfa_sqft", "lot_area_sqft", "height_district"],
    "max_rfa_hillside_slope_band": ["proposed_rfa_sqft", "lot_area_sqft", "average_slope_pct"],
    "min_lot_area": ["lot_area_sqft", "lot_width_ft"],
    "max_density": ["proposed_units", "lot_area_sqft"],
    "max_lot_coverage": ["lot_coverage_pct", "building_footprint_sqft", "lot_area_sqft"],
    "min_open_space": ["open_space_sqft", "proposed_units", "units_by_habitable_rooms"],
    "min_parking": [
        "parking_spaces",
        "parking_covered",
        "proposed_units",
        "units_by_habitable_rooms",
        "near_major_transit",
    ],
    "adu_allowance": [
        "adu_present",
        "adu_type",
        "adu_floor_area_sqft",
        "adu_height_ft",
        "adu_side_setback_ft",
        "adu_rear_setback_ft",
        "near_major_transit",
    ],
    "informational": [],
}

#: Unit of ``measured`` / ``limit`` per check (``None`` for text-only checks).
CHECK_UNITS: dict[str, str | None] = {
    "max_height": "ft",
    "min_setback": "ft",
    "max_rfa_ratio": "sq ft",
    "max_rfa_hillside_slope_band": "sq ft",
    "min_lot_area": "sq ft",
    "max_density": "units",
    "max_lot_coverage": "%",
    "min_open_space": "sq ft",
    "min_parking": "spaces",
    "adu_allowance": "sq ft",
    "informational": None,
}

SEVERITY_BY_STATUS: dict[str, Severity] = {
    "fail": "blocker",
    "needs_info": "caution",
    "pass": "info",
    "not_applicable": "info",
}


class Proposal(BaseModel):
    """The facts a drawing set (or a form) states about the project, keyed by fact key."""

    project_type: ProjectType | None = None
    source: Literal["manual", "extraction"] = "manual"
    facts: dict[str, ProposalFact]  # keyed by ProposalFact.key

    @classmethod
    def from_simple(
        cls, values: dict[str, Any], *, project_type: ProjectType | None = None
    ) -> Proposal:
        """Build a manual proposal from ``{"proposed_height_ft": 30, "stories": 2}``.

        Each plain value becomes a fact with ``method="manual"``, ``confidence=1.0`` and
        ``status="ok"`` (``needs_info`` when the value is ``None``), labelled and unit-tagged from
        :data:`FACT_SPECS` when the key is known. A value may also be a dict
        ``{"value", "unit", "confidence", "status", "note"}`` (all optional but ``value``); a
        dict without a ``"value"`` key, such as ``units_by_habitable_rooms``, is a dict value.
        """
        facts: dict[str, ProposalFact] = {}
        for key, raw in values.items():
            spec = FACT_SPECS.get(key)
            label = spec.label if spec else key
            unit = spec.unit if spec else None
            detail: dict[str, Any] = {}
            value: Any = raw
            if isinstance(raw, dict) and "value" in raw:
                detail = raw
                value = raw["value"]
            status = detail.get("status", "ok" if value is not None else "needs_info")
            facts[key] = ProposalFact(
                key=key,
                label=detail.get("label", label),
                value=value,
                unit=detail.get("unit", unit),
                confidence=detail.get("confidence", 1.0),
                status=status,
                method=detail.get("method", "manual"),
                sources=detail.get("sources", []),
                note=detail.get("note"),
            )
        return cls(project_type=project_type, source="manual", facts=facts)


class Finding(BaseModel):
    """One rule's outcome for the proposal, with citation, provenance and severity."""

    finding_id: str  # "f-001" ... stable within one report (ordinal of the applicable rule list)
    rule_id: str
    title: str  # rule.title
    category: RuleCategory
    check: str
    status: FindingStatus
    measured: int | float | str | None = None
    limit: int | float | str | None = None
    unit: str | None = None  # from CHECK_UNITS
    message: str  # CheckResult.message
    explanation: str  # rule.explanation
    citation: Citation
    sheet_refs: list[SheetRef] = []  # union of sources of the facts in fact_keys that were present
    fact_keys: list[str]  # the facts this check reads (from CHECK_FACT_KEYS, yard-resolved)
    review_status: ReviewStatus
    severity: Severity


# --------------------------------------------------------------------------- fact key helpers


def fact_keys_for_rule(rule: Rule) -> list[str]:
    """The yard-resolved :data:`CHECK_FACT_KEYS` entry for ``rule`` (empty for unknown checks)."""
    yard = str(rule.params.get("yard", "front"))
    return [key.format(yard=yard) for key in CHECK_FACT_KEYS.get(rule.check, [])]


def primary_fact_key(rule: Rule) -> str:
    """The yard-resolved first (measured) fact key of ``rule``'s check; ``""`` when it reads none."""
    keys = fact_keys_for_rule(rule)
    return keys[0] if keys else ""


# --------------------------------------------------------------------------- functions


def facts_for_checks(
    site: SiteFacts, parsed_zone: ParsedZone, proposal: Proposal | None
) -> dict[str, Any]:
    """Flat facts dict for ``run_check``.

    ``site.model_dump()`` + ``height_district`` from the zone + the value of every proposal fact
    with ``status == "ok"``. ``needs_info`` facts are omitted so the check itself returns
    ``needs_info``. A proposal ``lot_area_sqft`` never overrides a non-``None`` site value (the
    Assessor figure wins) and a proposal ``height_district`` never overrides the parsed zone's.
    """
    facts: dict[str, Any] = site.model_dump()
    facts["height_district"] = parsed_zone.height_district
    if proposal is None:
        return facts
    for key, fact in proposal.facts.items():
        if fact.status != "ok" or fact.value is None:
            continue
        if key in ("lot_area_sqft", "height_district") and facts.get(key) is not None:
            continue
        facts[key] = fact.value
    return facts


def _sheet_refs(fact_keys: list[str], proposal: Proposal | None) -> list[SheetRef]:
    """Union of the sources of the proposal facts in ``fact_keys`` (``ok`` and ``needs_info``)."""
    if proposal is None:
        return []
    seen: set[tuple[int, tuple[float, ...] | None, str | None]] = set()
    refs: list[SheetRef] = []
    for key in fact_keys:
        fact = proposal.facts.get(key)
        if fact is None:
            continue
        for source in fact.sources:
            identity = source.dedup_key()
            if identity in seen:
                continue
            seen.add(identity)
            refs.append(source)
    return refs


def finding_from_check(
    rule: Rule, result: CheckResult, proposal: Proposal | None, ordinal: int
) -> Finding:
    """Wrap one check result into a :class:`Finding` numbered ``f-<ordinal>``."""
    fact_keys = fact_keys_for_rule(rule)
    return Finding(
        finding_id=f"f-{ordinal:03d}",
        rule_id=rule.id,
        title=rule.title,
        category=rule.category,
        check=rule.check,
        status=result.status,
        measured=result.measured,
        limit=result.limit,
        unit=CHECK_UNITS.get(rule.check),
        message=result.message,
        explanation=rule.explanation,
        citation=rule.citation,
        sheet_refs=_sheet_refs(fact_keys, proposal),
        fact_keys=fact_keys,
        review_status=rule.review_status,
        severity=SEVERITY_BY_STATUS[result.status],
    )


def run_checks(
    pack: RulePack,
    parsed_zone: ParsedZone,
    site: SiteFacts,
    proposal: Proposal | None,
    *,
    include_informational: bool = False,
) -> list[Finding]:
    """Run every applicable rule of ``pack`` against the site and the proposal.

    ``applicable_rules(pack, parsed_zone, site)`` minus category ``sb9`` (and minus
    ``informational`` unless ``include_informational``), in pack order, one :class:`Finding` per
    rule numbered ``f-001`` onwards. When ``proposal`` is ``None`` nothing is guessed: only checks
    that read site facts alone (``min_lot_area``) can pass or fail; every other finding is
    ``needs_info`` or ``not_applicable``.
    """
    rules = [
        rule
        for rule in applicable_rules(pack, parsed_zone, site)
        if rule.category not in _EXCLUDED_CATEGORIES
        and (include_informational or rule.category != "informational")
    ]
    facts = facts_for_checks(site, parsed_zone, proposal)
    return [
        finding_from_check(rule, run_check(rule, facts), proposal, ordinal)
        for ordinal, rule in enumerate(rules, start=1)
    ]
