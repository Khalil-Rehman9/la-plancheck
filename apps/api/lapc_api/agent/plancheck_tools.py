"""In-process MCP tools for the plan-check summary agent (section 6.4).

Read-only views over the already computed :class:`~lapc_api.schemas.PlanCheckReport`:
``list_findings(status)``, ``get_finding(finding_id)``, ``get_fact(key)``, ``list_sheets()`` and
``explain_rule(rule_id)`` (reusing the Phase 1 payload). They never hit the network or the
database and never decide anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

from lapc_rules import RulePack

from ..schemas import PlanCheckReport
from .tools import ReportToolContext, explain_rule_payload

SERVER_NAME = "lapc_plancheck"
TOOL_NAMES: tuple[str, ...] = (
    "list_findings",
    "get_finding",
    "get_fact",
    "list_sheets",
    "explain_rule",
)
ALLOWED_TOOLS: list[str] = [f"mcp__{SERVER_NAME}__{name}" for name in TOOL_NAMES]


@dataclass
class PlanCheckToolContext:
    """What the tools can see: the report and the rule pack it was built from."""

    report: PlanCheckReport
    pack: RulePack


def _text(payload: Any) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=1, default=str)
    return {"content": [{"type": "text", "text": text}]}


def _error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "is_error": True}


def _sheet_ref(ref: Any) -> dict[str, Any]:
    return {
        "sheet_number": ref.sheet_number,
        "sheet_title": ref.sheet_title,
        "page_index": ref.page_index,
        "raw_text": ref.raw_text,
    }


def finding_payload(finding: Any) -> dict[str, Any]:
    """One finding without the geometry of its sheet refs."""
    return {
        "finding_id": finding.finding_id,
        "rule_id": finding.rule_id,
        "title": finding.title,
        "category": finding.category,
        "status": finding.status,
        "severity": finding.severity,
        "measured": finding.measured,
        "limit": finding.limit,
        "unit": finding.unit,
        "message": finding.message,
        "explanation": finding.explanation,
        "citation": finding.citation.short(),
        "citation_url": finding.citation.url,
        "fact_keys": finding.fact_keys,
        "sheet_refs": [_sheet_ref(ref) for ref in finding.sheet_refs],
        "review_status": finding.review_status,
    }


def list_findings_payload(ctx: PlanCheckToolContext, status: str | None) -> dict[str, Any]:
    """Every finding, optionally filtered by status."""
    wanted = (status or "").strip().lower() or None
    findings = [f for f in ctx.report.findings if wanted is None or f.status == wanted]
    return {
        "status_filter": wanted,
        "count": len(findings),
        "findings": [finding_payload(f) for f in findings],
    }


def get_finding_payload(ctx: PlanCheckToolContext, finding_id: str) -> dict[str, Any] | None:
    """One finding by id (``None`` when unknown)."""
    finding = ctx.report.finding(finding_id.strip())
    return finding_payload(finding) if finding is not None else None


def get_fact_payload(ctx: PlanCheckToolContext, key: str) -> dict[str, Any] | None:
    """One extracted fact by key with its sources (``None`` when unknown)."""
    fact = ctx.report.fact(key.strip())
    if fact is None:
        return None
    return {
        "key": fact.key,
        "label": fact.label,
        "value": fact.value,
        "unit": fact.unit,
        "status": fact.status,
        "confidence": fact.confidence,
        "method": fact.method,
        "note": fact.note,
        "sources": [_sheet_ref(src) for src in fact.sources],
    }


def list_sheets_payload(ctx: PlanCheckToolContext) -> dict[str, Any]:
    """The sheets of the drawing set with their classification and markup counts."""
    counts: dict[int, int] = {}
    for markup in ctx.report.markups:
        counts[markup.page_index] = counts.get(markup.page_index, 0) + 1
    return {
        "page_count": ctx.report.source.page_count,
        "sheets": [
            {
                "page_index": s.page_index,
                "sheet_number": s.sheet_number,
                "title": s.title,
                "kind": s.kind,
                "classification_confidence": s.classification_confidence,
                "markups": counts.get(s.page_index, 0),
            }
            for s in ctx.report.sheets
        ],
    }


def create_plancheck_tools(ctx: PlanCheckToolContext) -> list[SdkMcpTool[Any]]:
    """The five ``@tool`` functions bound to ``ctx``."""
    rule_ctx = ReportToolContext(report=ctx.report.feasibility, pack=ctx.pack)

    @tool(
        "list_findings",
        "The findings the rules engine decided for the drawing set, each with status, measured "
        "vs limit, message, citation and sheet references. Optional status filter: pass, fail, "
        "needs_info or not_applicable.",
        {"status": str},
    )
    async def list_findings(args: dict[str, Any]) -> dict[str, Any]:
        return _text(list_findings_payload(ctx, args.get("status")))

    @tool("get_finding", "One finding by its finding_id (e.g. f-004).", {"finding_id": str})
    async def get_finding(args: dict[str, Any]) -> dict[str, Any]:
        payload = get_finding_payload(ctx, str(args.get("finding_id", "")))
        if payload is None:
            return _error(f"unknown finding_id {args.get('finding_id')!r}")
        return _text(payload)

    @tool(
        "get_fact",
        "One extracted fact by key (e.g. proposed_height_ft) with value, confidence, method and "
        "the sheets it was read from. status needs_info means the fact was not read.",
        {"key": str},
    )
    async def get_fact(args: dict[str, Any]) -> dict[str, Any]:
        payload = get_fact_payload(ctx, str(args.get("key", "")))
        if payload is None:
            return _error(f"unknown fact key {args.get('key')!r}")
        return _text(payload)

    @tool("list_sheets", "The sheets of the uploaded set with number, title and kind.", {})
    async def list_sheets(args: dict[str, Any]) -> dict[str, Any]:
        return _text(list_sheets_payload(ctx))

    @tool(
        "explain_rule",
        "Plain-English explanation and citation of one rule by its rule_id (as listed on the "
        "findings).",
        {"rule_id": str},
    )
    async def explain_rule(args: dict[str, Any]) -> dict[str, Any]:
        payload = explain_rule_payload(rule_ctx, str(args.get("rule_id", "")))
        if payload is None:
            return _error(f"unknown rule_id {args.get('rule_id')!r}")
        return _text(payload)

    return [list_findings, get_finding, get_fact, list_sheets, explain_rule]


def create_plancheck_server(ctx: PlanCheckToolContext) -> McpSdkServerConfig:
    """The in-process MCP server (``mcp__lapc_plancheck__*``)."""
    return create_sdk_mcp_server(
        name=SERVER_NAME, version="1.0.0", tools=create_plancheck_tools(ctx)
    )
