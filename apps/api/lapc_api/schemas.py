"""Pydantic models for the ``POST /feasibility`` contract (``PHASE1_CONTRACTS.md`` section 3).

Every key of :class:`FeasibilityReport` is always present in the JSON; ``None`` is allowed where
the contract says so. ``EnvelopeItem`` and ``Citation`` are the ``lapc_rules`` models themselves so
the API never drifts from the rules engine.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from lapc_rules import Citation, EnvelopeItem

SCHEMA_VERSION = "1.0"
REPORT_KIND = "pre_check"
DISCLAIMER = (
    "Pre-check, not approval. Zoning and hazard data come from public GIS layers and may be out "
    "of date or generalized. Verify with LADBS and Los Angeles City Planning (ZIMAS) before "
    "relying on this report."
)

FlagStatus = Literal["yes", "no", "unknown"]
Severity = Literal["info", "caution", "blocker"]
Sb9Eligibility = Literal["likely", "conditional", "unlikely", "not_applicable"]
SummaryBackend = Literal["claude_agent_sdk", "template"]
ErrorCode = Literal["parcel_not_found", "geocode_failed", "outside_city_of_la"]


# --------------------------------------------------------------------------- request


class FeasibilityRequest(BaseModel):
    """Body of ``POST /feasibility``: an address or an APN (exactly one)."""

    model_config = ConfigDict(extra="forbid")

    address: str | None = Field(
        None, description="Street address inside the City of Los Angeles.", max_length=300
    )
    apn: str | None = Field(
        None,
        description="Assessor parcel number, e.g. 5503-016-001 (dashes/spaces optional).",
        max_length=20,
    )
    include_summary: bool = Field(True, description="Write the plain-English summary section.")
    proposal: dict[str, Any] | None = Field(
        None, description="Phase 2 proposal facts (ignored in Phase 1)."
    )

    @model_validator(mode="after")
    def _one_of_address_or_apn(self) -> FeasibilityRequest:
        address = (self.address or "").strip() or None
        apn = (self.apn or "").strip() or None
        if address is None and apn is None:
            raise ValueError("provide either 'address' or 'apn'")
        if address is not None and apn is not None:
            raise ValueError("provide 'address' or 'apn', not both")
        self.address, self.apn = address, apn
        return self


# --------------------------------------------------------------------------- report sections


class ReportInput(BaseModel):
    """Echo of the request."""

    address: str | None = None
    apn: str | None = None


class Location(BaseModel):
    """Where the geocoder (or the APN lookup) placed the site."""

    matched_address: str | None = None
    lon: float
    lat: float
    geocoder: str = Field(description="census | nominatim | fixture | apn")


class ParcelInfo(BaseModel):
    """Assessor parcel facts (EPSG:4326 geometry)."""

    apn: str
    ain: str | None = None
    situs_address: str | None = None
    use_type: str | None = None
    use_description: str | None = None
    lot_area_sqft: float
    lot_area_source: Literal["assessor", "geometry"]
    lot_width_ft: float | None = None
    lot_depth_ft: float | None = None
    dimensions_source: Literal["min_rotated_rectangle"] | None = Field(
        default=None,
        description="How lot_width_ft / lot_depth_ft were derived; they are approximations "
        "(the minimum rotated rectangle around the parcel outline), never measured frontage.",
    )
    geometry: dict[str, Any]
    centroid: tuple[float, float]

    @field_validator("geometry", mode="before")
    @classmethod
    def _canonical_geojson(cls, value: Any) -> Any:
        """Shapely hands back coordinate tuples; store plain lists so JSON round-trips compare equal."""
        return _listify(value)


def _listify(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _listify(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_listify(v) for v in value]
    return value


class ZoneShare(BaseModel):
    """One zoning polygon's share of the parcel."""

    zone_string: str
    area_fraction: float


class ZoningInfo(BaseModel):
    """Parsed primary zone plus every zoning polygon the parcel touches."""

    zone_string: str
    zone_class: str
    zone_family: str
    height_district: str | None = None
    qualifiers: list[str] = Field(default_factory=list)
    overlays: list[str] = Field(default_factory=list)
    split_zoning: bool = False
    zones: list[ZoneShare] = Field(default_factory=list)
    zone_description: str
    is_residential: bool


class Flag(BaseModel):
    """One overlay / hazard / computed flag with its plain-English explanation."""

    key: str
    label: str
    status: FlagStatus
    severity: Severity
    explanation: str
    impact: str
    source_dataset: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    citation: Citation | None = None


class EnvelopeSection(BaseModel):
    """The development envelope from ``lapc_rules.build_envelope``."""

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


class Sb9Section(BaseModel):
    """Deterministic SB 9 screen."""

    eligibility: Sb9Eligibility
    reasons: list[str] = Field(default_factory=list)
    citation: Citation
    summary: str | None = Field(
        default=None,
        description="The rule pack's one-paragraph description of what SB 9 allows (site-independent).",
    )


class AduSection(BaseModel):
    """ADU / JADU allowances."""

    allowed: bool
    items: list[EnvelopeItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    citation: Citation | None = None


class SummarySection(BaseModel):
    """The plain-English summary (Claude Agent SDK or deterministic template)."""

    text: str
    generated_by: SummaryBackend
    model: str | None = None
    citations: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)


class DataSection(BaseModel):
    """Which store answered and how fresh its layers are."""

    mode: Literal["postgis", "fixtures"]
    vintage: dict[str, str | None] = Field(default_factory=dict)


class FeasibilityReport(BaseModel):
    """The full ``POST /feasibility`` response."""

    report_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    schema_version: str = SCHEMA_VERSION
    kind: Literal["pre_check"] = REPORT_KIND
    disclaimer: str = DISCLAIMER
    input: ReportInput
    location: Location
    parcel: ParcelInfo
    zoning: ZoningInfo
    flags: list[Flag]
    envelope: EnvelopeSection
    sb9: Sb9Section
    adu: AduSection
    summary: SummarySection | None = None
    data: DataSection
    warnings: list[str] = Field(default_factory=list)

    def flag(self, key: str) -> Flag | None:
        """Return the flag with ``key`` or ``None``."""
        for flag in self.flags:
            if flag.key == key:
                return flag
        return None


# --------------------------------------------------------------------------- other endpoints


class ErrorDetail(BaseModel):
    """``detail`` of a 404 from ``POST /feasibility``."""

    code: ErrorCode
    message: str


class ErrorResponse(BaseModel):
    """Body of a 404 from ``POST /feasibility``."""

    detail: ErrorDetail


class HealthResponse(BaseModel):
    """``GET /health``."""

    status: Literal["ok"] = "ok"
    data_mode: Literal["postgis", "fixtures"]
    rules_version: str
    summary_backend: SummaryBackend


class ParsedZoneInfo(BaseModel):
    """``lapc_rules.ParsedZone`` as returned by ``GET /rules/{zone_string}``."""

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
    zone_description: str


class RulesResponse(BaseModel):
    """``GET /rules/{zone_string}``: the envelope for an arbitrary zone string."""

    zone: ParsedZoneInfo
    site: dict[str, Any] = Field(description="The SiteFacts the envelope was built with.")
    envelope: EnvelopeSection
    sb9: Sb9Section
    adu: AduSection
    disclaimer: str = DISCLAIMER


class DatasetsResponse(BaseModel):
    """``GET /datasets``: the ``lapc_geo`` catalogue plus what the running store has loaded."""

    count: int
    data_mode: Literal["postgis", "fixtures"]
    loaded: list[str] = Field(description="Dataset keys the current store can answer for.")
    datasets: list[dict[str, Any]]
