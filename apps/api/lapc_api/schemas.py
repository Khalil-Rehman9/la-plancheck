"""Pydantic models for the API contracts.

``POST /feasibility`` (``PHASE1_CONTRACTS.md`` section 3, schema 1.1 with the Phase 2 proposal and
findings) and the plan-check jobs of ``PHASE2_CONTRACTS.md`` section 6.2 (:class:`PlanCheckReport`,
:class:`JobStatus` and their sub-models, whose shape is pinned by
``docs/dev/fixtures/plancheck_report.sample.json``).

Every key of :class:`FeasibilityReport` is always present in the JSON; ``None`` is allowed where
the contract says so. ``EnvelopeItem``, ``Citation``, ``ProposalFact`` and ``Finding`` are the
``lapc_rules`` models themselves so the API never drifts from the rules engine. Every report is a
pre-check, not an approval.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from lapc_corrections import Correction
from lapc_rules import (
    Citation,
    EnvelopeItem,
    FactStatus,
    Finding,
    FindingStatus,
    ProjectType,
    Proposal,
    ProposalFact,
)

SCHEMA_VERSION = "1.1"
PLANCHECK_SCHEMA_VERSION = "2.0"
REPORT_KIND = "pre_check"
PLANCHECK_DISCLAIMER = (
    "Pre-check, not approval. Facts were extracted from the uploaded drawings by software and may "
    "be wrong or incomplete; zoning and hazard data come from public GIS layers and may be out of "
    "date. Final determinations are made by LADBS and Los Angeles City Planning. Nothing here is a "
    "permit, a clearance or a compliance finding."
)
DISCLAIMER = (
    "Pre-check, not approval. Zoning and hazard data come from public GIS layers and may be out "
    "of date or generalized. Verify with LADBS and Los Angeles City Planning (ZIMAS) before "
    "relying on this report."
)

FlagStatus = Literal["yes", "no", "unknown"]
Severity = Literal["info", "caution", "blocker"]
Sb9Eligibility = Literal["likely", "conditional", "unlikely", "not_applicable"]
SummaryBackend = Literal["claude_agent_sdk", "template"]
ErrorCode = Literal[
    "parcel_not_found", "geocode_failed", "outside_city_of_la", "outside_fixture_coverage"
]
JobState = Literal["queued", "running", "done", "failed"]
JobStep = Literal[
    "queued",
    "ingest",
    "classify",
    "extract",
    "feasibility",
    "checks",
    "markups",
    "summary",
    "render",
    "done",
    "failed",
]
JobErrorCode = Literal[
    "parcel_not_found",
    "geocode_failed",
    "outside_city_of_la",
    "outside_fixture_coverage",
    "extraction_failed",
    "internal_error",
]
SheetKind = Literal[
    "site_plan", "floor_plan", "elevation", "section", "title", "area_table", "other"
]
CoordSpace = Literal["pdf_points", "raster_px"]
MarkupStatus = Literal["pass", "fail", "needs_info", "not_applicable", "fact"]


# --------------------------------------------------------------------------- request


class ProposalInput(BaseModel):
    """Hand-entered proposal facts for ``POST /feasibility`` (converted with ``Proposal.from_simple``).

    ``facts`` maps a fact key to a plain value (``{"proposed_height_ft": 34.5}``) or to a spec
    ``{"value", "unit", "confidence", "status", "note"}``.
    """

    model_config = ConfigDict(extra="forbid")

    project_type: ProjectType | None = None
    facts: dict[str, Any] = Field(default_factory=dict)

    def to_proposal(self) -> Proposal:
        """The ``lapc_rules.Proposal`` (``source="manual"``) for these facts."""
        return Proposal.from_simple(self.facts, project_type=self.project_type)


class FeasibilityRequest(BaseModel):
    """Body of ``POST /feasibility``: an address or an APN (exactly one), optionally a proposal."""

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
    proposal: ProposalInput | None = Field(
        None, description="Proposal facts to check against the zoning rules (schema 1.1)."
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


class FactSummary(BaseModel):
    """The compact view of one proposal fact carried by ``FeasibilityReport.proposal``."""

    value: float | int | str | bool | dict[str, float] | None = None
    unit: str | None = None
    confidence: float = Field(ge=0, le=1)
    status: FactStatus = "ok"


class ProposalSummary(BaseModel):
    """``FeasibilityReport.proposal``: the proposal the findings were decided from.

    The sample fixture (and therefore the web client) carries the facts in this compact form; the
    full :class:`~lapc_rules.ProposalFact` rows with sources live in ``PlanCheckReport.facts``.
    """

    project_type: ProjectType | None = None
    source: Literal["manual", "extraction"] = "manual"
    facts: dict[str, FactSummary] = Field(default_factory=dict)

    @classmethod
    def from_proposal(cls, proposal: Proposal) -> ProposalSummary:
        """Compact ``proposal`` (every fact, in proposal order)."""
        return cls(
            project_type=proposal.project_type,
            source=proposal.source,
            facts={
                key: FactSummary(
                    value=fact.value,
                    unit=fact.unit,
                    confidence=fact.confidence,
                    status=fact.status,
                )
                for key, fact in proposal.facts.items()
            },
        )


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
    proposal: ProposalSummary | None = None
    findings: list[Finding] = Field(default_factory=list)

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
    jobs_mode: Literal["inline", "celery"]
    app_db: Literal["postgres", "sqlite"]
    storage: Literal["local", "s3"]
    vision_backend: Literal["claude", "deterministic"]
    auth_mode: Literal["none", "clerk"]
    billing_mode: Literal["off", "stripe"]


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


# --------------------------------------------------------------------------- plan-check jobs


class PlanCheckInput(BaseModel):
    """Echo of the upload form."""

    filename: str
    content_type: str
    size_bytes: int
    address: str | None = None
    apn: str | None = None
    project_type: ProjectType | None = None


class SourceInfo(BaseModel):
    """The uploaded drawing set."""

    format: Literal["pdf", "dxf"]
    page_count: int
    file_url: str
    sha256: str


class SheetInfo(BaseModel):
    """One sheet of the drawing set with its classification and raster links."""

    page_index: int
    sheet_number: str | None = None
    title: str | None = None
    kind: SheetKind
    width: float
    height: float
    coord_space: CoordSpace
    thumbnail_url: str
    raster_url: str
    classification_confidence: float
    classification_method: Literal["heuristic", "vision"]


class Markup(BaseModel):
    """A rectangle or closed polyline drawn over a sheet (``coords`` in the sheet's coord space)."""

    id: str
    page_index: int
    kind: Literal["bbox", "polyline"]
    coords: list[float] | list[list[float]]
    coord_space: CoordSpace
    color: str
    label: str = Field(max_length=120)
    finding_id: str | None = None
    fact_key: str | None = None
    status: MarkupStatus


class ReportStats(BaseModel):
    """Counts for the report header."""

    findings: dict[FindingStatus, int]
    facts: dict[FactStatus, int]
    sheets_by_kind: dict[str, int]


class ExtractionInfo(BaseModel):
    """How the facts were extracted."""

    backend: str
    vision_model: str | None = None
    confidence_thresholds: dict[str, float]
    pipeline_version: str
    warnings: list[str] = Field(default_factory=list)


class UsageInfo(BaseModel):
    """LLM usage of the job (vision + summary); zero when no model was called."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str | None = None


class PlanCheckReport(BaseModel):
    """The plan pre-check report (schema 2.0), the exact shape of the sample fixture."""

    job_id: str
    schema_version: str = PLANCHECK_SCHEMA_VERSION
    kind: Literal["pre_check"] = REPORT_KIND
    disclaimer: str = PLANCHECK_DISCLAIMER
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    input: PlanCheckInput
    source: SourceInfo
    feasibility: FeasibilityReport
    sheets: list[SheetInfo]
    facts: list[ProposalFact]
    findings: list[Finding]
    markups: list[Markup]
    commonly_cited: list[Correction]
    summary: SummarySection | None = None
    stats: ReportStats
    extraction: ExtractionInfo
    usage: UsageInfo
    links: dict[str, str] = Field(description="json, pdf and file URLs of the report artefacts.")
    warnings: list[str] = Field(default_factory=list)

    def finding(self, finding_id: str) -> Finding | None:
        """Return the finding with ``finding_id`` or ``None``."""
        for finding in self.findings:
            if finding.finding_id == finding_id:
                return finding
        return None

    def fact(self, key: str) -> ProposalFact | None:
        """Return the fact with ``key`` or ``None``."""
        for fact in self.facts:
            if fact.key == key:
                return fact
        return None


class JobProgress(BaseModel):
    """Where the pipeline is."""

    step: JobStep
    pct: int = Field(ge=0, le=100)
    message: str = ""


class JobError(BaseModel):
    """Why a job failed."""

    code: JobErrorCode
    message: str


class JobStatus(BaseModel):
    """``GET /plancheck/jobs/{id}``."""

    job_id: str
    status: JobState
    created_at: datetime
    updated_at: datetime
    progress: JobProgress
    input: PlanCheckInput
    error: JobError | None = None
    report: PlanCheckReport | None = None
    links: dict[str, str] = Field(description="self, json, pdf and file URLs.")


class JobCreated(BaseModel):
    """``POST /plancheck/jobs`` (202)."""

    job_id: str
    status: JobState = "queued"
    links: dict[str, str]


class JobList(BaseModel):
    """``GET /plancheck/jobs``."""

    jobs: list[JobStatus]


class PlanCheckErrorDetail(BaseModel):
    """``detail`` of a plan-check error response."""

    code: str
    message: str


class PlanCheckErrorResponse(BaseModel):
    """Body of a plan-check error response."""

    detail: PlanCheckErrorDetail


# --------------------------------------------------------------------------- account + billing


class MeResponse(BaseModel):
    """``GET /me``."""

    user_id: str
    email: str | None = None
    auth_mode: Literal["none", "clerk"]
    billing_mode: Literal["off", "stripe"]
    credits: int | None = None


class CheckoutResponse(BaseModel):
    """``POST /billing/checkout``."""

    checkout_url: str
    session_id: str


class WebhookResponse(BaseModel):
    """``POST /billing/webhook``."""

    received: bool = True
    duplicate: bool = False
    credits_granted: int = 0
