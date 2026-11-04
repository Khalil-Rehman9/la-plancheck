"""Plan-check job service (section 6.2): uploads, job rows, report assembly, status views.

HTTP-free so the router, the inline CLI and the tests share one code path. :class:`PlanCheckError`
carries the status code and error code the router returns (``400 unsupported_file_type``,
``413 upload_too_large``, ``422 validation_error``, ``402 payment_required``, ``404 job_not_found``,
``403 job_forbidden``, ``409 job_not_done``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from lapc_corrections import Correction, TriggerFlags, commonly_cited, merge, model_predictions
from lapc_extract import ExtractionResult
from lapc_rules import FactStatus, Finding, FindingStatus, ProjectType, ProposalFact

from ..auth import CurrentUser
from ..db import AccountsRepo, JobRecord, JobsRepo
from ..schemas import (
    PLANCHECK_SCHEMA_VERSION,
    ExtractionInfo,
    FeasibilityReport,
    JobError,
    JobProgress,
    JobStatus,
    PlanCheckInput,
    PlanCheckReport,
    ReportStats,
    SheetInfo,
    SourceInfo,
    UsageInfo,
)
from ..settings import Settings
from ..storage import source_key
from .feasibility import ReportContext

log = logging.getLogger(__name__)

UploadFormat = Literal["pdf", "dxf"]
CONTENT_TYPES: dict[str, str] = {"pdf": "application/pdf", "dxf": "image/vnd.dxf"}
THUMBNAIL_WIDTH = 240
COMMONLY_CITED_LIMIT = 12
LOT_AREA_GAP_FRACTION = 0.10

_DXF_HEAD_RE = re.compile(rb"\s*(0|999)\r?\n")
_SITE_FLAG_KEYS: tuple[str, ...] = (
    "hillside_area",
    "hcr",
    "hpoz",
    "historic_resource",
    "coastal_zone",
    "specific_plan",
    "vhfhsz",
)


class PlanCheckError(Exception):
    """An error the router turns into ``{status_code, {"detail": {"code", "message"}}}``."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message

    def detail(self) -> dict[str, str]:
        """The ``detail`` body."""
        return {"code": self.code, "message": self.message}


# --------------------------------------------------------------------------- upload validation


def sniff_format(head: bytes) -> UploadFormat | None:
    """``pdf`` for ``%PDF-``, ``dxf`` for a leading group code ``0``/``999`` line, else ``None``.

    ezdxf writes group codes right-justified (``b"  0\\nSECTION"``), hence the leading whitespace.
    """
    if head.startswith(b"%PDF-"):
        return "pdf"
    if _DXF_HEAD_RE.match(head):
        return "dxf"
    return None


def detect_format(filename: str, head: bytes) -> UploadFormat:
    """The upload format when the extension and the sniffed header agree; else ``400``."""
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    sniffed = sniff_format(head[:64])
    if suffix == "dwg":
        raise PlanCheckError(
            400, "unsupported_file_type", "DWG is not supported; export the drawing set to DXF."
        )
    if suffix not in CONTENT_TYPES:
        raise PlanCheckError(
            400,
            "unsupported_file_type",
            f"unsupported extension .{suffix or '(none)'}; upload a .pdf or .dxf",
        )
    if sniffed is None:
        raise PlanCheckError(
            400,
            "unsupported_file_type",
            f"the file content is not a {suffix.upper()} (header not recognised)",
        )
    if sniffed != suffix:
        raise PlanCheckError(
            400,
            "unsupported_file_type",
            f"the file is named .{suffix} but its content looks like {sniffed.upper()}",
        )
    return sniffed


def validate_site(address: str | None, apn: str | None) -> tuple[str | None, str | None]:
    """Exactly one of ``address`` / ``apn`` (stripped); else ``422 validation_error``."""
    address = (address or "").strip() or None
    apn = (apn or "").strip() or None
    if address is None and apn is None:
        raise PlanCheckError(422, "validation_error", "provide either 'address' or 'apn'")
    if address is not None and apn is not None:
        raise PlanCheckError(422, "validation_error", "provide 'address' or 'apn', not both")
    return address, apn


@dataclass
class UploadSpec:
    """What the client sent."""

    filename: str
    data: bytes
    address: str | None = None
    apn: str | None = None
    project_type: ProjectType | None = None
    include_summary: bool = True


# --------------------------------------------------------------------------- links


def api_base(settings: Settings) -> str:
    """``LAPC_PUBLIC_API_URL`` (no trailing slash) or ``""`` for root-relative links."""
    return settings.public_api_url or ""


def job_links(settings: Settings, job_id: str) -> dict[str, str]:
    """``self`` / ``json`` / ``pdf`` / ``file`` links of a job."""
    base = f"{api_base(settings)}/plancheck/jobs/{job_id}"
    return {
        "self": base,
        "json": f"{base}/report.json",
        "pdf": f"{base}/report.pdf",
        "file": f"{base}/file",
    }


def report_links(settings: Settings, job_id: str) -> dict[str, str]:
    """``json`` / ``pdf`` / ``file`` links as the report carries them."""
    links = job_links(settings, job_id)
    return {"json": links["json"], "pdf": links["pdf"], "file": links["file"]}


def sheet_url(settings: Settings, job_id: str, page_index: int, width: int | None = None) -> str:
    """``/plancheck/jobs/{id}/sheets/{n}.png[?w=]``."""
    url = f"{api_base(settings)}/plancheck/jobs/{job_id}/sheets/{page_index}.png"
    return f"{url}?w={width}" if width else url


# --------------------------------------------------------------------------- job creation


def create_job(ctx: ReportContext, user: CurrentUser, upload: UploadSpec) -> JobRecord:
    """Validate the upload, store it, insert the job row (consuming a credit in Stripe mode)
    and hand the job to the runner."""
    settings = ctx.settings
    address, apn = validate_site(upload.address, upload.apn)
    fmt = detect_format(upload.filename, upload.data[:64])
    size = len(upload.data)
    if size > settings.upload_max_bytes:
        raise PlanCheckError(
            413,
            "upload_too_large",
            f"{size} bytes exceeds the {settings.upload_max_mb} MB limit",
        )
    if size == 0:
        raise PlanCheckError(400, "unsupported_file_type", "the uploaded file is empty")
    job_id = str(uuid.uuid4())
    sha256 = hashlib.sha256(upload.data).hexdigest()
    key = source_key(job_id, fmt)
    storage = ctx.require_storage()
    storage.put_bytes(key, upload.data, CONTENT_TYPES[fmt])
    job_input: dict[str, Any] = {
        "filename": upload.filename,
        "content_type": CONTENT_TYPES[fmt],
        "size_bytes": size,
        "address": address,
        "apn": apn,
        "project_type": upload.project_type,
        "include_summary": bool(upload.include_summary),
        "format": fmt,
    }
    db = ctx.require_db()
    jobs = JobsRepo(db)
    accounts = AccountsRepo(db)
    try:
        with db.transaction() as tx:
            accounts.get_or_create(
                user.user_id, email=user.email, auth_mode=user.auth_mode, executor=tx
            )
            consumed = False
            if settings.billing_enabled:
                consumed = accounts.consume_credit(user.user_id, job_id, executor=tx)
                if not consumed:
                    raise PlanCheckError(
                        402,
                        "payment_required",
                        "no plan-check credit available; buy credits at POST /billing/checkout",
                    )
            job = jobs.create(
                job_id,
                user.user_id,
                job_input,
                key,
                sha256,
                credit_consumed=consumed,
                executor=tx,
            )
    except Exception:
        storage.delete_prefix(f"jobs/{job_id}/")
        raise
    if ctx.runner is None:
        raise RuntimeError("ReportContext has no job runner")
    ctx.runner.submit(job_id)
    log.info("job %s queued (%s, %d bytes, %s)", job_id, fmt, size, address or apn)
    return job


# --------------------------------------------------------------------------- lookups


def get_job(ctx: ReportContext, job_id: str, user: CurrentUser) -> JobRecord:
    """The job row; ``404 job_not_found`` / ``403 job_forbidden`` (another user's job, Clerk mode)."""
    job = JobsRepo(ctx.require_db()).get(job_id)
    if job is None:
        raise PlanCheckError(404, "job_not_found", f"no job {job_id}")
    if ctx.settings.auth_enabled and job.user_id != user.user_id:
        raise PlanCheckError(403, "job_forbidden", "this job belongs to another user")
    return job


def list_jobs(ctx: ReportContext, user: CurrentUser, limit: int = 20) -> list[JobRecord]:
    """The user's jobs, newest first."""
    return JobsRepo(ctx.require_db()).list_for_user(user.user_id, limit=limit)


def load_report(ctx: ReportContext, job: JobRecord) -> PlanCheckReport:
    """The stored report; ``409 job_not_done`` while the job is queued/running/failed."""
    if job.status != "done":
        raise PlanCheckError(409, "job_not_done", f"job {job.job_id} is {job.status}")
    payload = JobsRepo(ctx.require_db()).get_report(job.job_id)
    if payload is None:
        raise PlanCheckError(409, "job_not_done", f"job {job.job_id} has no stored report")
    return PlanCheckReport.model_validate(payload)


def plancheck_input(job: JobRecord) -> PlanCheckInput:
    """The :class:`PlanCheckInput` echo from the job row."""
    inp = job.input
    return PlanCheckInput(
        filename=str(inp.get("filename", "")),
        content_type=str(inp.get("content_type", "")),
        size_bytes=int(inp.get("size_bytes", 0)),
        address=inp.get("address"),
        apn=inp.get("apn"),
        project_type=inp.get("project_type"),
    )


def job_status(ctx: ReportContext, job: JobRecord, *, include_report: bool = True) -> JobStatus:
    """The :class:`JobStatus` view (``report`` only when done and requested)."""
    report: PlanCheckReport | None = None
    if include_report and job.status == "done":
        payload = JobsRepo(ctx.require_db()).get_report(job.job_id)
        if payload is not None:
            report = PlanCheckReport.model_validate(payload)
    step = job.progress_step or ("done" if job.status == "done" else "queued")
    return JobStatus(
        job_id=job.job_id,
        status=job.status,  # type: ignore[arg-type]
        created_at=job.created_at,
        updated_at=job.updated_at,
        progress=JobProgress(
            step=step,  # type: ignore[arg-type]
            pct=max(0, min(100, job.progress_pct)),
            message=job.progress_message or "",
        ),
        input=plancheck_input(job),
        error=JobError.model_validate(job.error) if job.error else None,
        report=report,
        links=job_links(ctx.settings, job.job_id),
    )


# --------------------------------------------------------------------------- report assembly


def sheet_infos(settings: Settings, job_id: str, result: ExtractionResult) -> list[SheetInfo]:
    """:class:`SheetInfo` rows with raster / thumbnail links."""
    return [
        SheetInfo(
            page_index=sheet.page_index,
            sheet_number=sheet.sheet_number,
            title=sheet.title,
            kind=sheet.kind,
            width=sheet.width,
            height=sheet.height,
            coord_space=sheet.coord_space,
            thumbnail_url=sheet_url(settings, job_id, sheet.page_index, THUMBNAIL_WIDTH),
            raster_url=sheet_url(settings, job_id, sheet.page_index),
            classification_confidence=sheet.classification_confidence,
            classification_method=sheet.classification_method,
        )
        for sheet in result.drawing_set.sheets
    ]


def build_stats(
    facts: list[ProposalFact], findings: list[Finding], sheets: list[SheetInfo]
) -> ReportStats:
    """Counts by status / kind (every finding and fact status is present, zeros included)."""
    finding_counts: dict[FindingStatus, int] = {
        "pass": 0,
        "fail": 0,
        "needs_info": 0,
        "not_applicable": 0,
    }
    for finding in findings:
        finding_counts[finding.status] += 1
    fact_counts: dict[FactStatus, int] = {"ok": 0, "needs_info": 0}
    for fact in facts:
        fact_counts[fact.status] += 1
    by_kind: dict[str, int] = {}
    for sheet in sheets:
        by_kind[sheet.kind] = by_kind.get(sheet.kind, 0) + 1
    return ReportStats(findings=finding_counts, facts=fact_counts, sheets_by_kind=by_kind)


def extraction_info(result: ExtractionResult) -> ExtractionInfo:
    """The :class:`ExtractionInfo` block."""
    return ExtractionInfo(
        backend=result.backend,
        vision_model=result.vision_model,
        confidence_thresholds=dict(result.thresholds),
        pipeline_version=result.pipeline_version,
        warnings=list(result.warnings),
    )


def trigger_flags(
    feasibility: FeasibilityReport,
    facts: list[ProposalFact],
    findings: list[Finding],
    project_type: ProjectType | None,
) -> TriggerFlags:
    """``lapc_corrections.TriggerFlags`` from the site flags, the facts and the findings."""
    yes = {f.key for f in feasibility.flags if f.status == "yes"}
    transit = feasibility.flag("major_transit_stop")
    near_transit: bool | None = None
    if transit is not None and transit.status != "unknown":
        near_transit = transit.status == "yes"
    by_key = {f.key: f for f in facts}
    adu = by_key.get("adu_present")
    units = by_key.get("proposed_units")
    unit_count = (
        units.value
        if units and units.status == "ok" and isinstance(units.value, int | float)
        else 0
    )
    multi_family = project_type in ("duplex", "small_multifamily") or (unit_count or 0) > 1
    return TriggerFlags(
        project_type=project_type,
        hillside_area="hillside_area" in yes,
        hcr="hcr" in yes,
        hpoz="hpoz" in yes,
        historic_resource="historic_resource" in yes,
        coastal_zone="coastal_zone" in yes,
        specific_plan="specific_plan" in yes,
        vhfhsz="vhfhsz" in yes,
        near_major_transit=near_transit,
        adu_present=bool(adu.value) if adu and adu.status == "ok" else False,
        multi_family=bool(multi_family),
        finding_categories_failed=sorted({f.category for f in findings if f.status == "fail"}),
        finding_categories_needs_info=sorted(
            {f.category for f in findings if f.status == "needs_info"}
        ),
    )


def commonly_cited_for(settings: Settings, flags: TriggerFlags) -> list[Correction]:
    """Curated rows, merged with model predictions when ``LAPC_CORRECTIONS_MODEL`` is set."""
    curated = commonly_cited(flags, limit=COMMONLY_CITED_LIMIT)
    if not settings.corrections_model:
        return curated
    try:
        predicted = model_predictions(flags, settings.corrections_model, limit=COMMONLY_CITED_LIMIT)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.warning(
            "corrections model %s unusable (%s); curated only", settings.corrections_model, exc
        )
        return curated
    return merge(curated, predicted, limit=COMMONLY_CITED_LIMIT)


def lot_area_gap_warning(feasibility: FeasibilityReport, facts: list[ProposalFact]) -> str | None:
    """Warning when the drawings' lot area differs from the Assessor's by more than 10 %."""
    drawn = next((f for f in facts if f.key == "lot_area_sqft" and f.status == "ok"), None)
    if drawn is None or not isinstance(drawn.value, int | float):
        return None
    assessor = feasibility.parcel.lot_area_sqft
    if assessor <= 0:
        return None
    gap = abs(float(drawn.value) - assessor) / assessor
    if gap <= LOT_AREA_GAP_FRACTION:
        return None
    return (
        f"Lot area on the drawings ({float(drawn.value):,.0f} sq ft) differs from the Assessor lot "
        f"area ({assessor:,.1f} sq ft, {feasibility.parcel.lot_area_source}) by {gap:.0%}; the "
        "Assessor value was used by the checks. Confirm the lot dimensions on the survey."
    )


def site_only_warnings(findings: list[Finding]) -> list[str]:
    """Principle 4: every pass/fail finding without a sheet reference is called out."""
    return [
        f"Finding {f.finding_id} ({f.rule_id}) was decided from site data only; no sheet reference."
        for f in findings
        if f.status in ("pass", "fail") and not f.sheet_refs
    ]


def assemble_plancheck_report(
    *,
    settings: Settings,
    job: JobRecord,
    result: ExtractionResult,
    feasibility: FeasibilityReport,
    facts: list[ProposalFact],
    findings: list[Finding],
    sheets: list[SheetInfo],
    markups: list[Any],
    corrections: list[Correction],
    warnings: list[str],
) -> PlanCheckReport:
    """Put the pieces together (summary and usage are filled by the pipeline afterwards)."""
    fmt = result.drawing_set.format
    return PlanCheckReport(
        job_id=job.job_id,
        schema_version=PLANCHECK_SCHEMA_VERSION,
        input=plancheck_input(job),
        source=SourceInfo(
            format=fmt,
            page_count=result.drawing_set.page_count,
            file_url=job_links(settings, job.job_id)["file"],
            sha256=job.sha256,
        ),
        feasibility=feasibility,
        sheets=sheets,
        facts=facts,
        findings=findings,
        markups=markups,
        commonly_cited=corrections,
        summary=None,
        stats=build_stats(facts, findings, sheets),
        extraction=extraction_info(result),
        usage=UsageInfo(),
        links=report_links(settings, job.job_id),
        warnings=warnings,
    )
