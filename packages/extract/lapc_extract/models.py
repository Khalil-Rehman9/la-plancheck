"""Pydantic models shared by the extraction pipeline.

``SheetRef`` / ``ProposalFact`` and the fact vocabulary (``FACT_SPECS`` / ``FACT_KEYS``) are owned
by :mod:`lapc_rules.findings` (Phase 2 contract, section 3). ``ExtractedFact`` is an alias of
``ProposalFact`` so no translation layer exists between extraction, the checks and the API.

Everything else here (sheets, drawing sets, text spans, vector paths, backend candidates and the
result envelope) is private to extraction and pinned in section 4 of the Phase 2 contract.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

try:
    from lapc_rules.findings import (
        FACT_KEYS,
        FACT_SPECS,
        CoordSpace,
        FactMethod,
        FactSpec,
        FactStatus,
        ProjectType,
        ProposalFact,
        SheetRef,
    )
except ImportError:  # pragma: no cover - exercised only while packages land in parallel
    # TEMPORARY fallback until lapc_rules.findings lands; the integrator deletes this branch
    ProjectType = Literal["single_family", "duplex", "small_multifamily", "adu"]
    FactMethod = Literal["text_table", "dimension_string", "vision", "computed", "manual"]
    FactStatus = Literal["ok", "needs_info"]
    CoordSpace = Literal["pdf_points", "raster_px"]

    class SheetRef(BaseModel):
        sheet_number: str | None = None
        sheet_title: str | None = None
        page_index: int
        bbox: list[float] | None = None
        coord_space: CoordSpace = "pdf_points"
        raw_text: str | None = None

    class ProposalFact(BaseModel):
        key: str
        label: str
        value: float | int | str | bool | dict[str, float] | None = None
        unit: str | None = None
        confidence: float = Field(ge=0, le=1)
        status: FactStatus = "ok"
        method: FactMethod
        sources: list[SheetRef] = []
        note: str | None = None

    class FactSpec(BaseModel):
        label: str
        unit: str | None
        kind: Literal["site", "proposal"]

    FACT_SPECS: dict[str, FactSpec] = {
        "lot_area_sqft": FactSpec(label="Lot area", unit="sq ft", kind="site"),
        "lot_width_ft": FactSpec(label="Lot width", unit="ft", kind="site"),
        "lot_depth_ft": FactSpec(label="Lot depth", unit="ft", kind="site"),
        "average_slope_pct": FactSpec(label="Average slope", unit="%", kind="site"),
        "height_district": FactSpec(label="Height district", unit=None, kind="site"),
        "near_major_transit": FactSpec(label="Near major transit", unit=None, kind="site"),
        "buildable_area_sqft": FactSpec(label="Buildable area", unit="sq ft", kind="site"),
        "building_footprint_sqft": FactSpec(
            label="Building footprint", unit="sq ft", kind="proposal"
        ),
        "lot_coverage_pct": FactSpec(label="Lot coverage", unit="%", kind="proposal"),
        "proposed_rfa_sqft": FactSpec(
            label="Residential floor area (total)", unit="sq ft", kind="proposal"
        ),
        "floor_area_by_level": FactSpec(label="Floor area by level", unit="sq ft", kind="proposal"),
        "proposed_height_ft": FactSpec(label="Building height", unit="ft", kind="proposal"),
        "height_datum": FactSpec(label="Height measured from", unit=None, kind="proposal"),
        "roof_slope_pct": FactSpec(label="Roof slope", unit="%", kind="proposal"),
        "stories": FactSpec(label="Stories", unit="stories", kind="proposal"),
        "front_setback_ft": FactSpec(label="Front setback", unit="ft", kind="proposal"),
        "side_setback_ft": FactSpec(label="Side setback (smallest)", unit="ft", kind="proposal"),
        "rear_setback_ft": FactSpec(label="Rear setback", unit="ft", kind="proposal"),
        "parking_spaces": FactSpec(label="Parking spaces (total)", unit="spaces", kind="proposal"),
        "parking_covered": FactSpec(label="Covered parking spaces", unit="spaces", kind="proposal"),
        "parking_uncovered": FactSpec(
            label="Uncovered parking spaces", unit="spaces", kind="proposal"
        ),
        "open_space_sqft": FactSpec(label="Usable open space", unit="sq ft", kind="proposal"),
        "proposed_units": FactSpec(label="Dwelling units", unit="units", kind="proposal"),
        "units_by_habitable_rooms": FactSpec(
            label="Units by habitable rooms", unit="units", kind="proposal"
        ),
        "adu_present": FactSpec(label="ADU on the plans", unit=None, kind="proposal"),
        "adu_type": FactSpec(label="ADU type", unit=None, kind="proposal"),
        "adu_floor_area_sqft": FactSpec(label="ADU floor area", unit="sq ft", kind="proposal"),
        "adu_height_ft": FactSpec(label="ADU height", unit="ft", kind="proposal"),
        "adu_side_setback_ft": FactSpec(label="ADU side setback", unit="ft", kind="proposal"),
        "adu_rear_setback_ft": FactSpec(label="ADU rear setback", unit="ft", kind="proposal"),
    }
    FACT_KEYS: tuple[str, ...] = tuple(FACT_SPECS)


#: ``ProposalFact`` re-exported under the extraction-side name (identical type).
ExtractedFact = ProposalFact

SheetKind = Literal[
    "site_plan", "floor_plan", "elevation", "section", "title", "area_table", "other"
]
ClassificationMethod = Literal["heuristic", "vision"]
PathKind = Literal["line", "rect", "polyline", "curve"]


class UnsupportedFormat(ValueError):
    """The file extension is not ``.pdf`` or ``.dxf`` (``.dwg`` must be converted to DXF first)."""


class ExtractionError(RuntimeError):
    """The drawing set could not be read (corrupt file, unreadable page, missing input)."""


class TextSpan(BaseModel):
    """One run of text with a bounding box in the sheet's coordinate space (origin top-left)."""

    text: str
    bbox: list[float]
    size: float
    font: str | None = None


class PageText(BaseModel):
    """All text of one sheet: positioned spans plus the plain reading-order text."""

    spans: list[TextSpan]
    full_text: str


class VectorPath(BaseModel):
    """A vector drawing primitive (line work) in the sheet's coordinate space."""

    kind: PathKind
    points: list[list[float]]
    width: float
    closed: bool


class Sheet(BaseModel):
    """One page of a drawing set with its text, line work and classification."""

    page_index: int
    width: float
    height: float
    coord_space: CoordSpace
    text: PageText
    paths: list[VectorPath]
    sheet_number: str | None = None
    title: str | None = None
    kind: SheetKind = "other"
    classification_confidence: float = 0.0
    classification_method: ClassificationMethod = "heuristic"
    title_block_bbox: list[float] | None = None


class DrawingSet(BaseModel):
    """An ingested PDF or DXF file: every page as a :class:`Sheet` plus the file digest.

    ``warnings`` collects ingestion-level notices (for example pages without a text layer); the
    pipeline copies them into :class:`ExtractionResult`.
    """

    format: Literal["pdf", "dxf"]
    path: str
    page_count: int
    sheets: list[Sheet]
    sha256: str
    warnings: list[str] = Field(default_factory=list)


class SheetClassification(BaseModel):
    """What a backend believes a sheet is."""

    kind: SheetKind
    confidence: float = Field(ge=0, le=1)
    title: str | None = None
    sheet_number: str | None = None


class VisionFactCandidate(BaseModel):
    """A fact proposed by a sheet-understanding backend before thresholding."""

    key: str
    value: float | int | str | bool | dict[str, float] | None = None
    unit: str | None = None
    confidence: float = Field(ge=0, le=1)
    bbox: list[float] | None = None
    raw_text: str | None = None


class ExtractionResult(BaseModel):
    """Output of :func:`lapc_extract.extract_drawing_set`."""

    drawing_set: DrawingSet
    facts: list[ExtractedFact]
    backend: str
    vision_model: str | None
    thresholds: dict[str, float]
    pipeline_version: str = "2.0.0"
    warnings: list[str] = Field(default_factory=list)


def fact_label(key: str) -> str:
    """Label for ``key`` from ``FACT_SPECS`` (the key itself for unknown keys)."""
    spec = FACT_SPECS.get(key)
    return spec.label if spec else key


def fact_unit(key: str) -> str | None:
    """Unit for ``key`` from ``FACT_SPECS`` (``None`` for unknown keys)."""
    spec = FACT_SPECS.get(key)
    return spec.unit if spec else None


__all__ = [
    "FACT_KEYS",
    "FACT_SPECS",
    "ClassificationMethod",
    "CoordSpace",
    "DrawingSet",
    "ExtractedFact",
    "ExtractionError",
    "ExtractionResult",
    "FactMethod",
    "FactSpec",
    "FactStatus",
    "PageText",
    "PathKind",
    "ProjectType",
    "ProposalFact",
    "Sheet",
    "SheetClassification",
    "SheetKind",
    "SheetRef",
    "TextSpan",
    "UnsupportedFormat",
    "VectorPath",
    "VisionFactCandidate",
    "fact_label",
    "fact_unit",
]
