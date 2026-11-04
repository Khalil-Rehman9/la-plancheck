"""CLI: ``python -m lapc_api.plancheck <file.pdf|.dxf> --address "..." [--apn] [--project-type ...] [--out report.json]``.

Runs the whole plan-check pipeline inline (no HTTP layer, no Celery): the file is stored, a job
row is created in the application database and :func:`~lapc_api.jobs.pipeline.execute_job` runs
synchronously. Prints the :class:`~lapc_api.schemas.JobStatus` JSON (report included) and exits 0
when the job is ``done``, 2 when it ``failed`` (error on stderr). Honours the same environment as
the API (``LAPC_DATA_MODE=fixtures LAPC_GEOCODER=fixture LAPC_APP_DB=sqlite ...``).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .jobs.pipeline import execute_job
from .schemas import JobStatus
from .services.feasibility import ReportContext
from .services.plancheck import PlanCheckError, UploadSpec, create_job, job_status
from .settings import Settings


class _RecordingRunner:
    """Collects submitted job ids; the CLI then runs them synchronously."""

    name = "cli"

    def __init__(self) -> None:
        self.job_ids: list[str] = []

    def submit(self, job_id: str) -> None:
        self.job_ids.append(job_id)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lapc_api.plancheck",
        description="Run a plan pre-check on a drawing set and print the job status JSON.",
    )
    parser.add_argument("file", help="the drawing set (.pdf or .dxf)")
    site = parser.add_mutually_exclusive_group(required=True)
    site.add_argument("--address", help="street address inside the City of Los Angeles")
    site.add_argument("--apn", help="Assessor parcel number")
    parser.add_argument(
        "--project-type", choices=("single_family", "duplex", "small_multifamily", "adu")
    )
    parser.add_argument("--no-summary", action="store_true", help="skip the summary section")
    parser.add_argument("--out", help="write the PlanCheckReport JSON to this file")
    parser.add_argument("--user", default="cli", help="user id recorded on the job (default cli)")
    parser.add_argument("--compact", action="store_true", help="single-line JSON")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def run(argv: list[str] | None = None) -> tuple[int, JobStatus | None]:
    """Run the CLI; returns ``(exit_code, job_status)``."""
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    path = Path(args.file)
    if not path.is_file():
        print(f"error: {path} is not a file", file=sys.stderr)
        return 2, None
    settings = Settings()
    ctx = ReportContext.from_settings(settings, with_runner=False)
    runner = _RecordingRunner()
    ctx.runner = runner
    from .auth import CurrentUser

    user = CurrentUser(user_id=args.user, email=None, auth_mode="none")
    spec = UploadSpec(
        filename=path.name,
        data=path.read_bytes(),
        address=args.address,
        apn=args.apn,
        project_type=args.project_type,
        include_summary=not args.no_summary,
    )
    try:
        job = create_job(ctx, user, spec)
    except PlanCheckError as exc:
        print(f"error: {exc.code}: {exc.message}", file=sys.stderr)
        return 2, None
    row = execute_job(job.job_id, ctx)
    status = job_status(ctx, row)
    if args.out and status.report is not None:
        Path(args.out).write_text(status.report.model_dump_json(indent=2))
    print(status.model_dump_json(indent=None if args.compact else 2))
    if status.status != "done":
        error = status.error
        print(
            f"error: job {status.job_id} {status.status}"
            + (f": {error.code}: {error.message}" if error else ""),
            file=sys.stderr,
        )
        return 2, status
    return 0, status


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    code, _ = run(argv)
    return code


if __name__ == "__main__":
    sys.exit(main())
