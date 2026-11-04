"""CLI: ``python -m lapc_api.report "605 S Irving Blvd, Los Angeles, CA 90005"`` prints the report JSON.

Honours the same environment as the API (``LAPC_DATA_MODE=fixtures`` for offline use).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from lapc_geo import GeocodeFailed, OutsideCityOfLA, ParcelNotFound

from .schemas import FeasibilityRequest
from .services.feasibility import ReportContext, build_report
from .settings import Settings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lapc_api.report",
        description="Run a feasibility pre-check and print the FeasibilityReport JSON.",
    )
    parser.add_argument("site", help="street address, or an APN with --apn")
    parser.add_argument("--apn", action="store_true", help="treat SITE as an APN")
    parser.add_argument("--no-summary", action="store_true", help="skip the summary section")
    parser.add_argument(
        "--data-mode", choices=("auto", "postgis", "fixtures"), help="override LAPC_DATA_MODE"
    )
    parser.add_argument("--compact", action="store_true", help="single-line JSON")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    overrides = {"data_mode": args.data_mode} if args.data_mode else {}
    settings = Settings(**overrides)
    ctx = ReportContext.from_settings(settings)
    request = (
        FeasibilityRequest(apn=args.site, include_summary=not args.no_summary)
        if args.apn
        else FeasibilityRequest(address=args.site, include_summary=not args.no_summary)
    )
    try:
        report = asyncio.run(build_report(request, ctx))
    except (ParcelNotFound, GeocodeFailed, OutsideCityOfLA) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(report.model_dump_json(indent=None if args.compact else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
