"""In-process MCP tools the summary agent may call (contract section 4).

The tools read the report that was already computed for the current request; they never hit the
network or the database. ``create_report_tools`` returns the three ``@tool`` functions bound to a
:class:`ReportToolContext`; ``create_report_server`` wraps them in an SDK MCP server named ``lapc``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

from lapc_rules import RulePack, SiteFacts, build_envelope, parse_zone_string

from ..schemas import FeasibilityReport
from .prompts import report_facts

SERVER_NAME = "lapc"
TOOL_NAMES: tuple[str, str, str] = ("lookup_parcel", "get_zoning_rules", "explain_rule")
ALLOWED_TOOLS: list[str] = [f"mcp__{SERVER_NAME}__{name}" for name in TOOL_NAMES]


@dataclass
class ReportToolContext:
    """What the tools can see: the current report and the rule pack it was built from."""

    report: FeasibilityReport
    pack: RulePack


def _text(payload: Any) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=1, default=str)
    return {"content": [{"type": "text", "text": text}]}


def _error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "is_error": True}


def _normalise_apn(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def lookup_parcel_payload(ctx: ReportToolContext, address_or_apn: str) -> dict[str, Any]:
    """The parcel/zoning/flags view of the current report (no new lookup is performed)."""
    report = ctx.report
    requested = address_or_apn.strip()
    matches_apn = _normalise_apn(requested) and _normalise_apn(requested) == _normalise_apn(
        report.parcel.apn
    )
    note = None
    if (
        requested
        and not matches_apn
        and requested.lower()
        not in (
            (report.input.address or "").lower(),
            (report.location.matched_address or "").lower(),
        )
    ):
        note = (
            f"Only the site of the current report ({report.input.address or report.parcel.apn}) is "
            "available; returning it."
        )
    facts = report_facts(report)
    payload: dict[str, Any] = {
        "input": report.input.model_dump(),
        "location": report.location.model_dump(),
        "parcel": {
            k: v for k, v in report.parcel.model_dump().items() if k not in ("geometry", "centroid")
        },
        "zoning": report.zoning.model_dump(),
        "flags": [
            {"key": f.key, "label": f.label, "status": f.status, "severity": f.severity}
            for f in report.flags
        ],
        "flags_yes": facts["flags_yes"],
        "sb9": facts["sb9"],
        "adu": facts["adu"],
        "data": report.data.model_dump(),
        "warnings": report.warnings,
    }
    if note:
        payload["note"] = note
    return payload


def zoning_rules_payload(
    ctx: ReportToolContext, zone_string: str, hillside: bool
) -> dict[str, Any]:
    """Envelope items with citations for ``zone_string``.

    When the request matches the report's own zone and hillside status the report's envelope is
    returned verbatim; otherwise an envelope is built from the pack for the report's lot facts.
    """
    report = ctx.report
    same_zone = zone_string.strip().upper() == report.zoning.zone_string.upper()
    report_hillside = any(f.key == "hillside_area" and f.status == "yes" for f in report.flags)
    if same_zone and hillside == report_hillside:
        items = report.envelope.items
        source = "report"
        meta = report.envelope.model_dump(exclude={"items"})
    else:
        parsed = parse_zone_string(zone_string, known_zones=ctx.pack.zone_codes())
        facts = SiteFacts(
            lot_area_sqft=report.parcel.lot_area_sqft,
            lot_width_ft=report.parcel.lot_width_ft,
            lot_depth_ft=report.parcel.lot_depth_ft,
            hillside_area=hillside,
        )
        envelope = build_envelope(ctx.pack, parsed, facts)
        items = envelope.items
        source = "rule_pack"
        meta = envelope.model_dump(exclude={"items"})
    return {
        **meta,
        "source": source,
        "items": [
            {
                "key": i.key,
                "label": i.label,
                "value": i.value,
                "unit": i.unit,
                "value_text": i.value_text,
                "rule_id": i.rule_id,
                "citation": i.citation.short(),
                "citation_url": i.citation.url,
                "conditions": i.conditions,
                "review_status": i.review_status,
            }
            for i in items
        ],
    }


def explain_rule_payload(ctx: ReportToolContext, rule_id: str) -> dict[str, Any] | None:
    """The rule's explanation, citation and parameters, or ``None`` for an unknown id."""
    try:
        rule = ctx.pack.get_rule(rule_id.strip())
    except KeyError:
        return None
    return {
        "rule_id": rule.id,
        "title": rule.title,
        "category": rule.category,
        "applies_to": rule.applies_to.model_dump(exclude_none=True),
        "explanation": rule.explanation,
        "citation": rule.citation.short(),
        "citation_title": rule.citation.title,
        "citation_url": rule.citation.url,
        "params": rule.params,
        "review_status": rule.review_status,
        "notes": rule.notes,
    }


def create_report_tools(ctx: ReportToolContext) -> list[SdkMcpTool[Any]]:
    """The three ``@tool`` functions bound to ``ctx``."""

    @tool(
        "lookup_parcel",
        "Parcel, zoning, flags, SB 9 and ADU facts of the site in the current report. "
        "Pass the address or APN from the report; no new lookup is made.",
        {"address_or_apn": str},
    )
    async def lookup_parcel(args: dict[str, Any]) -> dict[str, Any]:
        return _text(lookup_parcel_payload(ctx, str(args.get("address_or_apn", ""))))

    @tool(
        "get_zoning_rules",
        "Development envelope (lot, density, height, setbacks, floor area, parking, ADU) for a "
        "zone string, each row with its LAMC citation. hillside=true applies the Baseline "
        "Hillside Ordinance rules.",
        {"zone_string": str, "hillside": bool},
    )
    async def get_zoning_rules(args: dict[str, Any]) -> dict[str, Any]:
        zone_string = str(args.get("zone_string") or ctx.report.zoning.zone_string)
        hillside = bool(args.get("hillside", False))
        return _text(zoning_rules_payload(ctx, zone_string, hillside))

    @tool(
        "explain_rule",
        "Plain-English explanation and citation of one rule by its rule_id (as listed in the "
        "envelope rows).",
        {"rule_id": str},
    )
    async def explain_rule(args: dict[str, Any]) -> dict[str, Any]:
        payload = explain_rule_payload(ctx, str(args.get("rule_id", "")))
        if payload is None:
            return _error(f"unknown rule_id {args.get('rule_id')!r}")
        return _text(payload)

    return [lookup_parcel, get_zoning_rules, explain_rule]


def create_report_server(ctx: ReportToolContext) -> McpSdkServerConfig:
    """The in-process MCP server (``mcp__lapc__*``) exposing the report tools."""
    return create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0", tools=create_report_tools(ctx))
