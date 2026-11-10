"""The plan-check pipeline (section 6.2), one function called by both runners.

Steps (``progress(step, pct, message)`` is called at each): ``ingest`` (storage -> local file ->
``lapc_extract.extract_drawing_set``, which classifies and extracts), ``classify`` / ``extract``
(reporting what came back), ``feasibility`` (Phase 1 ``assemble_report`` with the extracted
proposal; its findings are the report's findings), ``checks`` (lot-area gap and
"decided from site data only" warnings), ``markups``, ``summary`` (unless the upload said
``include_summary=false``), ``render`` (sheet rasters + printable PDF into storage) and ``done``
(``report.json`` to storage and ``app.reports``, usage rows).

:func:`execute_job` wraps the pipeline with the job-row state machine (claim, progress,
error mapping, credit refund) and is what the inline runner and the Celery task call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

import psycopg

from lapc_extract import (
    ExtractionError,
    UnsupportedFormat,
    extract_drawing_set,
    get_backend,
    render_sheet_png,
)
from lapc_geo import GeocodeFailed, OutsideCityOfLA, OutsideFixtureCoverage, ParcelNotFound

from ..db import AccountsRepo, AppDbError, JobRecord, JobsRepo, UsageRepo
from ..pdf import render_plancheck_pdf
from ..schemas import PLANCHECK_SCHEMA_VERSION, FeasibilityRequest, PlanCheckReport, UsageInfo
from ..services.feasibility import ReportContext, assemble_report
from ..services.markups import build_markups
from ..services.plancheck import (
    assemble_plancheck_report,
    commonly_cited_for,
    lot_area_gap_warning,
    sheet_infos,
    site_only_warnings,
    trigger_flags,
)
from ..services.proposal import proposal_from_extraction, rebuild_fact
from ..settings import Settings
from ..storage import report_json_key, report_pdf_key, sheet_key

log = logging.getLogger(__name__)

ProgressFn = Callable[[str, int, str], None]

_TRANSIENT_DB_ERRORS: tuple[type[Exception], ...] = (
    sqlite3.OperationalError,
    psycopg.OperationalError,
    AppDbError,
)


class TransientJobError(RuntimeError):
    """A retryable condition (database not reachable, job row not visible yet)."""


class PipelineError(RuntimeError):
    """A pipeline failure with a :class:`~lapc_api.schemas.JobError` code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def map_error(exc: BaseException) -> tuple[str, str]:
    """``(JobError.code, message)`` for an exception raised by the pipeline."""
    if isinstance(exc, PipelineError):
        return exc.code, str(exc)
    if isinstance(exc, ParcelNotFound):
        return "parcel_not_found", str(exc)
    if isinstance(exc, GeocodeFailed):
        return "geocode_failed", str(exc)
    if isinstance(exc, OutsideFixtureCoverage):
        return "outside_fixture_coverage", str(exc)
    if isinstance(exc, OutsideCityOfLA):
        return "outside_city_of_la", str(exc)
    if isinstance(exc, ExtractionError | UnsupportedFormat):
        return "extraction_failed", str(exc)
    return "internal_error", f"{type(exc).__name__}: {exc}"


def _thresholds(settings: Settings) -> dict[str, float] | None:
    if not settings.extract_thresholds:
        return None
    try:
        parsed = json.loads(settings.extract_thresholds)
    except json.JSONDecodeError as exc:
        raise PipelineError(
            "internal_error", f"LAPC_EXTRACT_THRESHOLDS is not valid JSON: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise PipelineError("internal_error", "LAPC_EXTRACT_THRESHOLDS must be a JSON object")
    return {str(k): float(v) for k, v in parsed.items()}


def resolve_backend(ctx: ReportContext) -> Any:
    """The sheet-understanding backend: the injected factory's, else from the settings."""
    settings = ctx.settings
    if ctx.vision_backend_factory is not None:
        injected = ctx.vision_backend_factory(settings)
        if injected is not None:
            return injected
    return get_backend(
        settings.vision_backend,
        api_key=settings.anthropic_api_key,
        model=settings.vision_model,
    )


def _vision_usage(backend: Any) -> UsageInfo | None:
    if getattr(backend, "name", "deterministic") == "deterministic":
        return None
    usage = backend.usage() if hasattr(backend, "usage") else {}
    return UsageInfo(
        input_tokens=int(usage.get("input_tokens", 0) or 0),
        output_tokens=int(usage.get("output_tokens", 0) or 0),
        cost_usd=float(usage.get("cost_usd", 0.0) or 0.0),
        model=getattr(backend, "model", None),
    )


def _write_summary(ctx: ReportContext, report: PlanCheckReport) -> UsageInfo:
    writer = ctx.plancheck_writer
    if writer is None:
        raise PipelineError("internal_error", "no plan-check summary writer configured")
    outcome = asyncio.run(writer.write(report))
    report.summary = outcome.section
    return outcome.usage


def run_pipeline(job_id: str, ctx: ReportContext, *, progress: ProgressFn) -> PlanCheckReport:
    """Run every step for ``job_id`` and return the stored :class:`PlanCheckReport`."""
    settings = ctx.settings
    db = ctx.require_db()
    storage = ctx.require_storage()
    jobs = JobsRepo(db)
    job = jobs.get(job_id)
    if job is None:
        raise PipelineError("internal_error", f"job {job_id} not found")
    inp = job.input
    project_type = inp.get("project_type")

    progress("ingest", 5, "Reading the drawing set")
    local = storage.local_path(job.storage_key)
    backend = resolve_backend(ctx)
    result = extract_drawing_set(
        local,
        backend=backend,
        thresholds=_thresholds(settings),
        project_type=project_type,
        settings_overrides={
            "vision_backend": settings.vision_backend,
            "vision_model": settings.vision_model,
            "anthropic_api_key": settings.anthropic_api_key,
        },
    )
    sheets = sheet_infos(settings, job_id, result)
    progress("classify", 20, f"{len(sheets)} sheet(s) classified")
    facts = [rebuild_fact(f) for f in result.facts]
    progress("extract", 30, f"{len(facts)} fact(s) read with the {result.backend} backend")

    progress("feasibility", 45, "Resolving the site and the zoning rules")
    proposal = proposal_from_extraction(facts, project_type=project_type)
    request = FeasibilityRequest(
        address=inp.get("address"), apn=inp.get("apn"), include_summary=False
    )
    feasibility = assemble_report(request, ctx, proposal=proposal)
    findings = feasibility.findings

    progress("checks", 55, f"{len(findings)} rule(s) evaluated")
    warnings: list[str] = []
    gap = lot_area_gap_warning(feasibility, facts)
    if gap:
        warnings.append(gap)
    warnings.extend(site_only_warnings(findings))
    for warning in result.warnings:
        if warning not in warnings:
            warnings.append(warning)
    for warning in feasibility.warnings:
        if warning not in warnings:
            warnings.append(warning)

    progress("markups", 65, "Placing markups on the sheets")
    markups = build_markups(facts, findings, sheets)
    corrections = commonly_cited_for(
        settings, trigger_flags(feasibility, facts, findings, project_type)
    )
    report = assemble_plancheck_report(
        settings=settings,
        job=job,
        result=result,
        feasibility=feasibility,
        facts=facts,
        findings=findings,
        sheets=sheets,
        markups=markups,
        corrections=corrections,
        warnings=warnings,
    )

    usage_repo = UsageRepo(db)
    vision_usage = _vision_usage(backend)
    if vision_usage is not None:
        usage_repo.record(
            job.user_id,
            job_id,
            "vision",
            model=vision_usage.model,
            input_tokens=vision_usage.input_tokens,
            output_tokens=vision_usage.output_tokens,
            cost_usd=vision_usage.cost_usd,
        )
    summary_usage: UsageInfo | None = None
    if inp.get("include_summary", True):
        progress("summary", 75, "Writing the plain-English summary")
        summary_usage = _write_summary(ctx, report)
        if report.summary is not None and report.summary.generated_by == "claude_agent_sdk":
            usage_repo.record(
                job.user_id,
                job_id,
                "summary",
                model=summary_usage.model,
                input_tokens=summary_usage.input_tokens,
                output_tokens=summary_usage.output_tokens,
                cost_usd=summary_usage.cost_usd,
            )
    report.usage = combine_usage(vision_usage, summary_usage)

    progress("render", 85, "Rendering sheet rasters and the printable report")
    for sheet in result.drawing_set.sheets:
        png = render_sheet_png(result.drawing_set, sheet.page_index, dpi=settings.raster_dpi)
        storage.put_bytes(sheet_key(job_id, sheet.page_index), png, "image/png")

    def sheet_png(page_index: int) -> bytes:
        return storage.get_bytes(sheet_key(job_id, page_index))

    storage.put_bytes(
        report_pdf_key(job_id), render_plancheck_pdf(report, sheet_png), "application/pdf"
    )

    payload = json.loads(report.model_dump_json())
    storage.put_bytes(
        report_json_key(job_id), json.dumps(payload, indent=2).encode("utf-8"), "application/json"
    )
    jobs.save_report(job_id, payload, PLANCHECK_SCHEMA_VERSION)
    progress("done", 100, "Done")
    return report


def combine_usage(*parts: UsageInfo | None) -> UsageInfo:
    """Sum token counts and cost; the model is the last non-empty one (summary over vision)."""
    total = UsageInfo()
    for part in parts:
        if part is None:
            continue
        total.input_tokens += part.input_tokens
        total.output_tokens += part.output_tokens
        total.cost_usd = round(total.cost_usd + part.cost_usd, 6)
        if part.model and (part.input_tokens or part.output_tokens or total.model is None):
            total.model = part.model
    return total


def execute_job(job_id: str, ctx: ReportContext) -> JobRecord:
    """Claim the job, run the pipeline, record success or the mapped error; return the row."""
    db = ctx.require_db()
    jobs = JobsRepo(db)
    try:
        claim = jobs.claim(job_id)
    except _TRANSIENT_DB_ERRORS as exc:
        raise TransientJobError(f"application database unavailable: {exc}") from exc
    if claim == "missing":
        raise TransientJobError(f"job {job_id} is not visible yet")
    if claim in ("done", "running"):
        log.info("job %s already %s; nothing to do", job_id, claim)
        row = jobs.get(job_id)
        assert row is not None
        return row

    def progress(step: str, pct: int, message: str) -> None:
        jobs.set_progress(job_id, step, pct, message)

    try:
        run_pipeline(job_id, ctx, progress=progress)
    except Exception as exc:  # noqa: BLE001 - every failure is stored on the job
        code, message = map_error(exc)
        log.warning(
            "job %s failed: %s %s", job_id, code, message, exc_info=code == "internal_error"
        )
        jobs.set_error(job_id, code, message)
        row = jobs.get(job_id)
        if row is not None and row.credit_consumed:
            AccountsRepo(db).refund_credit(job_id)
            row = jobs.get(job_id)
        assert row is not None
        return row
    row = jobs.get(job_id)
    assert row is not None
    return row
