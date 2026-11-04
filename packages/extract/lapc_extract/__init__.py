"""lapc_extract: drawing-set ingestion, sheet classification and fact extraction.

The one entry point is :func:`extract_drawing_set`: PDF/DXF in, :class:`ExtractionResult` out
(sheets, facts with confidences and sheet references, warnings). The LLM-backed
:class:`ClaudeVisionBackend` only *reads* sheets; the deterministic rules in ``lapc_rules``
decide. Every output is a pre-check input, never an approval.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .backends import (
    DEFAULT_VISION_MODEL,
    ClaudeVisionBackend,
    DeterministicBackend,
    SheetUnderstanding,
    get_backend,
)
from .classify import classify_sheets
from .dimensions import DimensionParseError, ParsedDimension, find_dimensions, parse_dimension
from .facts import DEFAULT_THRESHOLDS, extract_facts, resolve_thresholds
from .ingest_dxf import ingest_dxf
from .ingest_pdf import ingest_pdf
from .models import (
    FACT_KEYS,
    FACT_SPECS,
    DrawingSet,
    ExtractedFact,
    ExtractionError,
    ExtractionResult,
    PageText,
    ProjectType,
    Sheet,
    SheetClassification,
    SheetKind,
    SheetRef,
    TextSpan,
    UnsupportedFormat,
    VectorPath,
    VisionFactCandidate,
)
from .raster import render_sheet_png

PIPELINE_VERSION = "2.0.0"
DETERMINISTIC_WARNING = (
    "Sheet understanding backend is 'deterministic' (no vision model); "
    "facts come from text-layer heuristics only."
)


def ingest(path: str | Path) -> DrawingSet:
    """Dispatch on the extension: ``.pdf`` / ``.dxf``; anything else raises :class:`UnsupportedFormat`."""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return ingest_pdf(path)
    if suffix == ".dxf":
        return ingest_dxf(path)
    if suffix == ".dwg":
        raise UnsupportedFormat("DWG is not supported; convert the drawing to DXF first")
    raise UnsupportedFormat(f"unsupported drawing format {suffix or '(none)'}; use .pdf or .dxf")


def _setting(
    overrides: dict[str, Any] | None, key: str, env: str, default: str | None
) -> str | None:
    if overrides and key in overrides and overrides[key] is not None:
        return str(overrides[key])
    value = os.environ.get(env, "").strip()
    return value or default


def extract_drawing_set(
    path: str | Path,
    *,
    backend: SheetUnderstanding | None = None,
    thresholds: dict[str, float] | None = None,
    project_type: ProjectType | None = None,
    settings_overrides: dict[str, Any] | None = None,
) -> ExtractionResult:
    """Ingest, classify and extract facts from one drawing set.

    ``backend`` defaults to :func:`get_backend` with ``settings_overrides`` (keys
    ``vision_backend``, ``vision_model``, ``anthropic_api_key``) or the ``LAPC_VISION_BACKEND`` /
    ``LAPC_VISION_MODEL`` / ``ANTHROPIC_API_KEY`` environment variables. ``thresholds`` are merged
    over ``DEFAULT_THRESHOLDS`` and ``LAPC_EXTRACT_THRESHOLDS``.
    """
    resolved_thresholds = resolve_thresholds(thresholds)
    if backend is None:
        mode = (
            _setting(settings_overrides, "vision_backend", "LAPC_VISION_BACKEND", "auto") or "auto"
        ).lower()
        model = _setting(
            settings_overrides, "vision_model", "LAPC_VISION_MODEL", DEFAULT_VISION_MODEL
        )
        api_key = _setting(settings_overrides, "anthropic_api_key", "ANTHROPIC_API_KEY", None)
        backend = get_backend(mode, api_key=api_key, model=model or DEFAULT_VISION_MODEL)  # type: ignore[arg-type]

    ds = ingest(path)
    warnings: list[str] = list(ds.warnings)
    classify_sheets(ds, backend if backend.name != "deterministic" else None)
    facts = extract_facts(
        ds, backend=backend, thresholds=resolved_thresholds, project_type=project_type
    )
    backend_warnings = getattr(backend, "warnings", None)
    if isinstance(backend_warnings, list):
        for warning in backend_warnings:
            if warning not in warnings:
                warnings.append(warning)
        backend_warnings.clear()
    if backend.name == "deterministic":
        warnings.append(DETERMINISTIC_WARNING)
    for fact in facts:
        if fact.status == "needs_info" and fact.sources and fact.confidence > 0:
            warnings.append(
                f"Extraction confidence for {fact.key} ({fact.confidence:.2f}) is below the "
                f"{resolved_thresholds.get(fact.key, resolved_thresholds['default']):.2f} threshold; "
                "the fact was emitted as needs_info, not guessed."
            )
    return ExtractionResult(
        drawing_set=ds,
        facts=facts,
        backend=backend.name,
        vision_model=backend.model,
        thresholds=resolved_thresholds,
        pipeline_version=PIPELINE_VERSION,
        warnings=warnings,
    )


__all__ = [
    "DEFAULT_THRESHOLDS",
    "DEFAULT_VISION_MODEL",
    "FACT_KEYS",
    "FACT_SPECS",
    "PIPELINE_VERSION",
    "ClaudeVisionBackend",
    "DeterministicBackend",
    "DimensionParseError",
    "DrawingSet",
    "ExtractedFact",
    "ExtractionError",
    "ExtractionResult",
    "PageText",
    "ParsedDimension",
    "ProjectType",
    "Sheet",
    "SheetClassification",
    "SheetKind",
    "SheetRef",
    "SheetUnderstanding",
    "TextSpan",
    "UnsupportedFormat",
    "VectorPath",
    "VisionFactCandidate",
    "classify_sheets",
    "extract_drawing_set",
    "extract_facts",
    "find_dimensions",
    "get_backend",
    "ingest",
    "ingest_dxf",
    "ingest_pdf",
    "parse_dimension",
    "render_sheet_png",
    "resolve_thresholds",
]
