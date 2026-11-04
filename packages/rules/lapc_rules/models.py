"""Pydantic v2 models for rule packs, parsed zones, site facts, envelopes and checks.

These are the interfaces pinned in ``docs/dev/PHASE1_CONTRACTS.md`` section 1. The YAML-facing
models (:class:`RulePack`, :class:`ZoneDef`, :class:`Rule`, :class:`Citation`, :class:`AppliesTo`)
forbid unknown fields so that a typo in a rule pack fails loudly at load time.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ReviewStatus = Literal["verified", "needs_verification"]
CheckStatus = Literal["pass", "fail", "not_applicable", "needs_info"]
Sb9Eligibility = Literal["likely", "conditional", "unlikely", "not_applicable"]
RuleCategory = Literal[
    "lot",
    "density",
    "height",
    "setback",
    "floor_area",
    "lot_coverage",
    "open_space",
    "parking",
    "adu",
    "sb9",
    "informational",
]

#: Height-district tokens accepted in ``AppliesTo.height_district`` and zone strings.
HEIGHT_DISTRICTS: tuple[str, ...] = ("1", "1L", "1VL", "1XL", "1SS", "2", "3", "4")


class _YamlModel(BaseModel):
    """Base for models that are authored in YAML: unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")


class Citation(_YamlModel):
    """A pointer into the governing code (LAMC or California Government Code)."""

    code: str = Field(description='Code family, e.g. "LAMC" or "Gov. Code".')
    section: str = Field(description='Section reference, e.g. "12.21.1 A.1".')
    title: str = Field(description="Human-readable title of the cited section.")
    url: str = Field(description="URL of the code text (chapter root when the anchor is unknown).")

    @field_validator("code", "section", "title", "url")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("citation fields must be non-empty")
        return value.strip()

    def short(self) -> str:
        """Return the compact ``"LAMC 12.08 C"`` form used in summaries."""
        return f"{self.code} {self.section}"


class AppliesTo(_YamlModel):
    """Which zones a rule applies to, plus optional site conditions.

    A condition set to ``None`` is ignored. A condition set to a value must match the site
    (or the parsed zone's height district) for the rule to apply.
    """

    zones: list[str] = Field(min_length=1, description="Zone class codes, e.g. R1, RD1.5, RE15.")
    hillside_area: bool | None = None
    hcr: bool | None = None
    height_district: list[str] | None = None
    near_major_transit: bool | None = None

    @field_validator("height_district")
    @classmethod
    def _known_height_districts(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            unknown = sorted(set(value) - set(HEIGHT_DISTRICTS))
            if unknown:
                raise ValueError(f"unknown height district(s): {unknown}")
        return value

    def conditions_text(self) -> str | None:
        """Describe the active conditions as ``"hillside_area=true; hcr=false"`` or ``None``."""
        parts: list[str] = []
        if self.hillside_area is not None:
            parts.append(f"hillside_area={str(self.hillside_area).lower()}")
        if self.hcr is not None:
            parts.append(f"hcr={str(self.hcr).lower()}")
        if self.height_district is not None:
            parts.append("height_district in " + ",".join(self.height_district))
        if self.near_major_transit is not None:
            parts.append(f"near_major_transit={str(self.near_major_transit).lower()}")
        return "; ".join(parts) or None

    def specificity(self) -> int:
        """Number of active conditions; used to pick the most specific rule for a key."""
        return sum(
            1
            for cond in (
                self.hillside_area,
                self.hcr,
                self.height_district,
                self.near_major_transit,
            )
            if cond is not None
        )


class Rule(_YamlModel):
    """One deterministic zoning rule with its citation and homeowner explanation."""

    id: str = Field(pattern=r"^[a-z0-9_.-]+$")
    title: str
    applies_to: AppliesTo
    category: RuleCategory
    check: str = Field(description="Registered check function name, e.g. max_height.")
    params: dict[str, Any] = Field(default_factory=dict)
    citation: Citation
    explanation: str
    effective_date: date
    review_status: ReviewStatus
    notes: str | None = None


class ZoneDef(_YamlModel):
    """A zone class the pack knows about."""

    code: str
    display_name: str
    family: str
    lamc_section: str
    purpose: str
    notes: str | None = None

    def description(self) -> str:
        """Return ``"R1 One-Family Zone (LAMC 12.08)"`` for the API's ``zone_description``."""
        return f"{self.display_name} (LAMC {self.lamc_section})"


class RulePack(_YamlModel):
    """A versioned collection of zones and rules for one jurisdiction."""

    pack_id: str
    jurisdiction: str
    code: str
    code_edition: str
    effective_date: date
    version: str
    source_urls: dict[str, str] = Field(default_factory=dict)
    zone_groups: dict[str, list[str]] = Field(default_factory=dict)
    zones: list[ZoneDef]
    rules: list[Rule]

    def zone_codes(self) -> set[str]:
        """Return every zone code in the zone table."""
        return {z.code for z in self.zones}

    def get_zone(self, code: str) -> ZoneDef | None:
        """Return the zone definition for ``code`` or ``None``."""
        for zone in self.zones:
            if zone.code == code:
                return zone
        return None

    def get_rule(self, rule_id: str) -> Rule:
        """Return the rule with ``rule_id``; raise ``KeyError`` when absent."""
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)

    def rules_for_zone(self, code: str) -> list[Rule]:
        """Return rules whose ``applies_to.zones`` includes ``code`` (conditions ignored)."""
        return [r for r in self.rules if code in r.applies_to.zones]


class ParsedZone(BaseModel):
    """Structured form of a ZIMAS-style zone string such as ``"[Q]R1-1-HCR"``."""

    raw: str
    zone_class: str
    zone_family: str
    height_district: str | None = None
    height_district_raw: str | None = None
    d_limitation: bool = False
    qualifiers: list[str] = Field(default_factory=list)
    overlays: list[str] = Field(default_factory=list)
    is_residential: bool = False
    density_suffix: str | None = None


class SiteFacts(BaseModel):
    """Facts about a site that drive which rules apply and how they are evaluated."""

    lot_area_sqft: float | None = None
    lot_width_ft: float | None = None
    lot_depth_ft: float | None = None
    hillside_area: bool = False
    hcr: bool = False
    vhfhsz: bool = False
    alquist_priolo: bool = False
    liquefaction: bool = False
    flood_zone: bool = False
    hpoz: bool = False
    historic_resource: bool = False
    specific_plan: str | None = None
    coastal_zone: bool = False
    cpio: str | None = None
    ico: str | None = None
    near_major_transit: bool | None = None
    average_slope_pct: float | None = None


class EnvelopeItem(BaseModel):
    """One line of the development envelope, e.g. ``max_height_ft``."""

    key: str
    label: str
    value: int | float | str | None = None
    unit: str | None = None
    value_text: str
    rule_id: str
    citation: Citation
    conditions: str | None = None
    notes: str | None = None
    review_status: ReviewStatus


class Envelope(BaseModel):
    """The development envelope for one zone on one site."""

    zone_class: str
    rules_pack: str
    rules_version: str
    effective_date: date
    items: list[EnvelopeItem] = Field(default_factory=list)

    def get(self, key: str) -> EnvelopeItem | None:
        """Return the item with ``key`` or ``None``."""
        for item in self.items:
            if item.key == key:
                return item
        return None


class CheckResult(BaseModel):
    """Outcome of running one rule's check function against measured facts."""

    status: CheckStatus
    rule_id: str = ""
    measured: int | float | str | None = None
    limit: int | float | str | None = None
    message: str
