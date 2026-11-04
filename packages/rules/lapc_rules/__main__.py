"""Command-line entry point: ``python -m lapc_rules envelope "R1-1" --lot-area 6000 [--hillside]``.

Sub-commands: ``envelope`` (print the envelope table), ``check`` (run the rules against proposal
facts and print the findings as JSON), ``zone`` (show how a zone string parses), ``validate``
(load a pack or directory and report problems).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import get_args

from .envelope import adu_allowances, build_envelope, sb9_eligibility
from .findings import ProjectType, Proposal, run_checks
from .loader import RulePackError, default_pack, load_pack, load_packs
from .models import Envelope, EnvelopeItem, SiteFacts
from .zones import parse_zone_string

DISCLAIMER = "Pre-check, not approval. Verify with LADBS and Los Angeles City Planning before relying on these figures."


def _site_from_args(args: argparse.Namespace) -> SiteFacts:
    return SiteFacts(
        lot_area_sqft=args.lot_area,
        lot_width_ft=args.lot_width,
        lot_depth_ft=args.lot_depth,
        hillside_area=args.hillside,
        hcr=args.hcr,
        vhfhsz=args.vhfhsz,
        alquist_priolo=args.alquist_priolo,
        hpoz=args.hpoz,
        historic_resource=args.historic,
        coastal_zone=args.coastal,
        near_major_transit=args.transit,
        average_slope_pct=args.slope,
    )


def format_table(items: list[EnvelopeItem]) -> str:
    """Render envelope items as a fixed-width text table."""
    rows = [
        ("key", "value", "citation", "status"),
        *((i.key, i.value_text, i.citation.short(), i.review_status) for i in items),
    ]
    widths = [min(max(len(r[c]) for r in rows), 70) for c in range(4)]
    lines = []
    for idx, row in enumerate(rows):
        cells = [cell[: widths[c]].ljust(widths[c]) for c, cell in enumerate(row)]
        lines.append("  ".join(cells).rstrip())
        if idx == 0:
            lines.append("  ".join("-" * w for w in widths))
    return "\n".join(lines)


def _cmd_envelope(args: argparse.Namespace) -> int:
    pack = default_pack()
    parsed = parse_zone_string(args.zone, pack.zone_codes())
    site = _site_from_args(args)
    envelope: Envelope = build_envelope(pack, parsed, site)
    eligibility, reasons, citation = sb9_eligibility(parsed, site, pack)
    if args.json:
        payload = {
            "zone": parsed.model_dump(),
            "envelope": envelope.model_dump(mode="json"),
            "sb9": {
                "eligibility": eligibility,
                "reasons": reasons,
                "citation": citation.model_dump(),
            },
            "adu": [i.model_dump(mode="json") for i in adu_allowances(parsed, site, pack)],
            "disclaimer": DISCLAIMER,
        }
        print(json.dumps(payload, indent=2))
        return 0
    zone_def = pack.get_zone(parsed.zone_class)
    print(
        f"Zone {parsed.raw} -> {parsed.zone_class} ({zone_def.description() if zone_def else 'not in pack'}), height district {parsed.height_district or '?'}"
    )
    print(
        f"Pack {pack.pack_id} v{pack.version} (effective {pack.effective_date}); hillside={site.hillside_area}, lot area={site.lot_area_sqft}"
    )
    print()
    if not parsed.is_residential:
        print("No residential rules in this pack for that zone.")
    else:
        print(format_table(envelope.items))
    print()
    print(f"SB 9: {eligibility} ({citation.short()})")
    for reason in reasons:
        print(f"  - {reason}")
    print()
    print(DISCLAIMER)
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    pack = default_pack()
    parsed = parse_zone_string(args.zone, pack.zone_codes())
    site = _site_from_args(args)
    proposal: Proposal | None = None
    if args.facts is not None:
        try:
            values = json.loads(args.facts)
        except json.JSONDecodeError as exc:
            print(f"--facts is not valid JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(values, dict):
            print("--facts must be a JSON object of fact key -> value", file=sys.stderr)
            return 2
        proposal = Proposal.from_simple(values, project_type=args.project_type)
    findings = run_checks(pack, parsed, site, proposal, include_informational=args.informational)
    print(json.dumps([f.model_dump(mode="json") for f in findings], indent=2))
    return 0


def _cmd_zone(args: argparse.Namespace) -> int:
    parsed = parse_zone_string(args.zone)
    print(json.dumps(parsed.model_dump(), indent=2))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    path = Path(args.path) if args.path else None
    try:
        packs = (
            [load_pack(path)]
            if path is not None and path.is_file()
            else list(load_packs(path).values())
        )
    except RulePackError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    for pack in packs:
        statuses = {
            s: sum(1 for r in pack.rules if r.review_status == s)
            for s in ("verified", "needs_verification")
        }
        print(
            f"OK {pack.pack_id} v{pack.version}: {len(pack.zones)} zones, {len(pack.rules)} rules, review status {statuses}"
        )
    return 0


def _add_site_options(parser: argparse.ArgumentParser) -> None:
    """Add the zone argument and the site-fact options read by :func:`_site_from_args`."""
    parser.add_argument("zone", help='ZIMAS zone string, e.g. "R1-1" or "[Q]R3-1-CDO"')
    parser.add_argument("--lot-area", type=float, default=None, help="lot area in sq ft")
    parser.add_argument("--lot-width", type=float, default=None)
    parser.add_argument("--lot-depth", type=float, default=None)
    parser.add_argument(
        "--slope", type=float, default=None, help="average lot slope in percent (hillside RFA)"
    )
    parser.add_argument(
        "--hillside",
        action="store_true",
        help="LAMC 12.03 Hillside Area (Baseline Hillside Ordinance)",
    )
    parser.add_argument(
        "--hcr", action="store_true", help="Hillside Construction Regulation district"
    )
    parser.add_argument("--vhfhsz", action="store_true")
    parser.add_argument("--alquist-priolo", action="store_true")
    parser.add_argument("--hpoz", action="store_true")
    parser.add_argument("--historic", action="store_true", help="designated historic resource")
    parser.add_argument("--coastal", action="store_true")
    transit = parser.add_mutually_exclusive_group()
    transit.add_argument(
        "--transit",
        dest="transit",
        action="store_true",
        default=None,
        help="within 1/2 mile of a major transit stop",
    )
    transit.add_argument("--no-transit", dest="transit", action="store_false")


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser (exposed for tests)."""
    parser = argparse.ArgumentParser(prog="python -m lapc_rules", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    env = sub.add_parser("envelope", help="print the development envelope for a zone string")
    _add_site_options(env)
    env.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    env.set_defaults(func=_cmd_envelope)

    check = sub.add_parser(
        "check", help="run the zoning rules against proposal facts and print findings as JSON"
    )
    _add_site_options(check)
    check.add_argument(
        "--facts",
        default=None,
        help='JSON object of proposal facts, e.g. \'{"proposed_height_ft": 34.5, "stories": 2}\'; '
        "omit to run with no proposal (nothing is guessed)",
    )
    check.add_argument(
        "--project-type",
        dest="project_type",
        choices=get_args(ProjectType),
        default=None,
    )
    check.add_argument(
        "--informational",
        action="store_true",
        help="include informational rules (text only) in the findings",
    )
    check.set_defaults(func=_cmd_check)

    zone = sub.add_parser("zone", help="show how a zone string parses")
    zone.add_argument("zone")
    zone.set_defaults(func=_cmd_zone)

    validate = sub.add_parser("validate", help="validate a rule pack file or directory")
    validate.add_argument("path", nargs="?", default=None)
    validate.set_defaults(func=_cmd_validate)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
