"""``/plancheck/jobs`` routes (section 6.2).

Every error body is ``{"detail": {"code": ..., "message": ...}}`` with the codes of the contract:
``400 unsupported_file_type``, ``413 upload_too_large``, ``422 validation_error``,
``401 unauthorized``, ``402 payment_required``, ``404 job_not_found`` / ``sheet_not_found``,
``403 job_forbidden``, ``409 job_not_done``.
"""

from __future__ import annotations

import io
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from PIL import Image
from starlette.concurrency import run_in_threadpool

from lapc_rules import ProjectType

from ..auth import CurrentUser, get_current_user
from ..db import JobRecord
from ..pdf import render_plancheck_pdf
from ..schemas import JobCreated, JobList, JobStatus, PlanCheckErrorResponse, PlanCheckReport
from ..services.feasibility import ReportContext
from ..services.plancheck import (
    CONTENT_TYPES,
    PlanCheckError,
    UploadSpec,
    create_job,
    get_job,
    job_links,
    job_status,
    list_jobs,
    load_report,
)
from ..storage import StorageKeyError, report_pdf_key, sheet_key
from .feasibility import Context

router = APIRouter(prefix="/plancheck", tags=["plancheck"])

User = Annotated[CurrentUser, Depends(get_current_user)]

MAX_SHEET_WIDTH = 2400
MIN_SHEET_WIDTH = 16
READ_CHUNK = 1024 * 1024

_ERRORS = {
    400: {"model": PlanCheckErrorResponse, "description": "Unsupported file type"},
    401: {"model": PlanCheckErrorResponse, "description": "Missing or invalid bearer token"},
    402: {"model": PlanCheckErrorResponse, "description": "No credit available"},
    403: {"model": PlanCheckErrorResponse, "description": "Another user's job"},
    404: {"model": PlanCheckErrorResponse, "description": "Unknown job or sheet"},
    409: {"model": PlanCheckErrorResponse, "description": "Job not done"},
    413: {"model": PlanCheckErrorResponse, "description": "Upload too large"},
}


def _http(exc: PlanCheckError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail())


def _job(ctx: ReportContext, job_id: str, user: CurrentUser) -> JobRecord:
    try:
        return get_job(ctx, job_id, user)
    except PlanCheckError as exc:
        raise _http(exc) from exc


def _report(ctx: ReportContext, job: JobRecord) -> PlanCheckReport:
    try:
        return load_report(ctx, job)
    except PlanCheckError as exc:
        raise _http(exc) from exc


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes so an oversized upload is rejected without buffering it all."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        chunks.append(chunk)
        if total > limit:
            break
    return b"".join(chunks)


@router.post("/jobs", status_code=202, response_model=JobCreated, responses=_ERRORS)
async def create_plancheck_job(
    ctx: Context,
    user: User,
    file: Annotated[UploadFile, File(description="The drawing set (.pdf or .dxf)")],
    address: Annotated[str | None, Form(max_length=300)] = None,
    apn: Annotated[str | None, Form(max_length=20)] = None,
    project_type: Annotated[ProjectType | None, Form()] = None,
    include_summary: Annotated[bool, Form()] = True,
) -> JobCreated:
    """Upload a drawing set and queue the plan pre-check (address **or** APN, exactly one)."""
    data = await _read_upload(file, ctx.settings.upload_max_bytes)
    spec = UploadSpec(
        filename=file.filename or "upload",
        data=data,
        address=address,
        apn=apn,
        project_type=project_type,
        include_summary=include_summary,
    )
    try:
        job = await run_in_threadpool(create_job, ctx, user, spec)
    except PlanCheckError as exc:
        raise _http(exc) from exc
    return JobCreated(
        job_id=job.job_id,
        status="queued",
        links={"self": job_links(ctx.settings, job.job_id)["self"]},
    )


@router.get("/jobs", response_model=JobList)
def list_plancheck_jobs(
    ctx: Context,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> JobList:
    """The current user's jobs, newest first (without the report bodies)."""
    jobs = list_jobs(ctx, user, limit=limit)
    return JobList(jobs=[job_status(ctx, job, include_report=False) for job in jobs])


@router.get("/jobs/{job_id}", response_model=JobStatus, responses=_ERRORS)
def get_plancheck_job(job_id: str, ctx: Context, user: User) -> JobStatus:
    """Status, progress and (when done) the report."""
    return job_status(ctx, _job(ctx, job_id, user))


@router.get("/jobs/{job_id}/report.json", response_model=PlanCheckReport, responses=_ERRORS)
def get_plancheck_report_json(job_id: str, ctx: Context, user: User) -> PlanCheckReport:
    """The :class:`PlanCheckReport` (``409 job_not_done`` until the job is done)."""
    return _report(ctx, _job(ctx, job_id, user))


@router.get(
    "/jobs/{job_id}/report.pdf",
    responses={**_ERRORS, 200: {"content": {"application/pdf": {}}}},
    response_class=Response,
)
def get_plancheck_report_pdf(job_id: str, ctx: Context, user: User) -> Response:
    """The printable report (rendered by the pipeline; re-rendered when missing from storage)."""
    job = _job(ctx, job_id, user)
    report = _report(ctx, job)
    storage = ctx.require_storage()
    try:
        pdf = storage.get_bytes(report_pdf_key(job_id))
    except StorageKeyError:

        def sheet_png(page_index: int) -> bytes:
            return storage.get_bytes(sheet_key(job_id, page_index))

        pdf = render_plancheck_pdf(report, sheet_png)
        storage.put_bytes(report_pdf_key(job_id), pdf, "application/pdf")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="plancheck-{job_id}.pdf"'},
    )


def _resize_png(png: bytes, width: int) -> bytes:
    with Image.open(io.BytesIO(png)) as image:
        if image.width <= width:
            return png
        height = max(1, round(image.height * width / image.width))
        resized = image.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    resized.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


@router.get(
    "/jobs/{job_id}/sheets/{n}.png",
    responses={**_ERRORS, 200: {"content": {"image/png": {}}}},
    response_class=Response,
)
def get_plancheck_sheet_png(
    job_id: str,
    n: int,
    ctx: Context,
    user: User,
    w: Annotated[int | None, Query(ge=MIN_SHEET_WIDTH, le=MAX_SHEET_WIDTH)] = None,
) -> Response:
    """The raster of page ``n`` (0-based); ``w`` resizes it (max 2400 px, cached in storage)."""
    _job(ctx, job_id, user)
    storage = ctx.require_storage()
    try:
        if w is None:
            png = storage.get_bytes(sheet_key(job_id, n))
        else:
            cached = sheet_key(job_id, n, w)
            if storage.exists(cached):
                png = storage.get_bytes(cached)
            else:
                png = _resize_png(storage.get_bytes(sheet_key(job_id, n)), w)
                storage.put_bytes(cached, png, "image/png")
    except StorageKeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "sheet_not_found",
                "message": f"no raster for page {n} of job {job_id}",
            },
        ) from exc
    return Response(
        content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get(
    "/jobs/{job_id}/file",
    responses={**_ERRORS, 200: {"content": {"application/pdf": {}, "image/vnd.dxf": {}}}},
    response_class=Response,
)
def get_plancheck_file(job_id: str, ctx: Context, user: User) -> Response:
    """The uploaded drawing set, ``Content-Disposition: inline``."""
    job = _job(ctx, job_id, user)
    storage = ctx.require_storage()
    try:
        data = storage.get_bytes(job.storage_key)
    except StorageKeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "job_not_found", "message": f"the upload of job {job_id} is gone"},
        ) from exc
    fmt = str(job.input.get("format") or job.storage_key.rsplit(".", 1)[-1])
    filename = str(job.input.get("filename") or f"source.{fmt}").replace('"', "")
    return Response(
        content=data,
        media_type=CONTENT_TYPES.get(fmt, "application/octet-stream"),
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
