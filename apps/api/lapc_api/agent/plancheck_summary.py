"""Plan-check summary writers: Claude Agent SDK writer and the deterministic template (section 6.4).

Same pattern as Phase 1: ``ANTHROPIC_API_KEY`` set -> :class:`ClaudeAgentPlanCheckSummaryWriter`
(falls back to the template with a warning on any error, timeout or content problem), otherwise
:class:`TemplatePlanCheckSummaryWriter`. Both write the sections ``What the drawings show``,
``Findings`` and ``Next steps`` and end with :data:`PLANCHECK_DISCLAIMER`. The Claude writer
returns the ``ResultMessage`` usage (``input_tokens``, ``output_tokens``, ``total_cost_usd``) with
the text so the pipeline can record it (``usage_events`` kind ``summary``, ``PlanCheckReport.usage``).

The live Claude path is unverified here (no Anthropic access); tests monkeypatch
``claude_agent_sdk.query``. Developer check: ``LAPC_LIVE=1 ANTHROPIC_API_KEY=... pytest apps/api -m live``.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import claude_agent_sdk
from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, ToolUseBlock

from lapc_rules import Finding, ProposalFact, RulePack

from ..schemas import PLANCHECK_DISCLAIMER, PlanCheckReport, SummarySection, UsageInfo
from ..settings import Settings
from .plancheck_prompts import (
    PLANCHECK_SECTION_HEADINGS,
    PLANCHECK_SYSTEM_PROMPT,
    build_plancheck_prompt,
)
from .plancheck_tools import (
    ALLOWED_TOOLS,
    SERVER_NAME,
    PlanCheckToolContext,
    create_plancheck_server,
)
from .summary import SummaryError, extract_citations, forbidden_words_in

log = logging.getLogger(__name__)

STATUS_WORD: dict[str, str] = {
    "pass": "within the limit",
    "fail": "exceeds or falls short of the limit",
    "needs_info": "could not be decided (fact not read)",
    "not_applicable": "not applicable",
}


@dataclass
class SummaryOutcome:
    """What a writer returns: the section plus the model usage it cost."""

    section: SummarySection
    usage: UsageInfo


@runtime_checkable
class PlanCheckSummaryWriter(Protocol):
    """Anything that writes the summary of a plan-check report."""

    name: str

    async def write(self, report: PlanCheckReport) -> SummaryOutcome:
        """Return the summary for ``report`` (may append to ``report.warnings``)."""
        ...


# --------------------------------------------------------------------------- shared helpers


def missing_plancheck_sections(text: str) -> list[str]:
    """Section headings the summary should contain but does not."""
    return [
        h
        for h in PLANCHECK_SECTION_HEADINGS
        if not re.search(rf"^#+\s*{re.escape(h)}", text, re.MULTILINE)
    ]


def check_plancheck_summary(text: str) -> list[str]:
    """Content problems that make a model summary unusable (empty list when it is fine)."""
    problems: list[str] = []
    if not text.strip():
        problems.append("empty summary")
    words = forbidden_words_in(text)
    if words:
        problems.append("uses forbidden wording: " + ", ".join(words))
    missing = missing_plancheck_sections(text)
    if missing:
        problems.append("missing section(s): " + ", ".join(missing))
    return problems


def ensure_plancheck_disclaimer(text: str) -> str:
    """Append the plan-check disclaimer when the model left it out."""
    if PLANCHECK_DISCLAIMER in text:
        return text
    return text.rstrip() + "\n\n" + PLANCHECK_DISCLAIMER


def usage_from_result(message: ResultMessage | None, model: str | None) -> UsageInfo:
    """``ResultMessage.usage`` / ``total_cost_usd`` as :class:`UsageInfo` (zeros when absent)."""
    if message is None:
        return UsageInfo(model=model)
    usage: dict[str, Any] = message.usage or {}
    return UsageInfo(
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cost_usd=float(message.total_cost_usd or 0.0),
        model=model,
    )


def _fmt(value: Any, unit: str | None = None) -> str:
    if value is None:
        return "not read"
    if isinstance(value, bool):
        text = "yes" if value else "no"
    elif isinstance(value, int):
        text = f"{value:,}"
    elif isinstance(value, float):
        text = f"{value:,.2f}".rstrip("0").rstrip(".") or "0"
    elif isinstance(value, dict):
        text = ", ".join(f"{k}: {_fmt(v)}" for k, v in value.items())
    else:
        text = str(value)
    return f"{text} {unit}" if unit and value is not None else text


def _sheets_of(refs: list[Any]) -> str:
    labels: list[str] = []
    for ref in refs:
        label = ref.sheet_number or f"page {ref.page_index + 1}"
        if label not in labels:
            labels.append(label)
    return ", ".join(labels)


# --------------------------------------------------------------------------- template writer


class TemplatePlanCheckSummaryWriter:
    """Deterministic Markdown summary built from the report (no model involved)."""

    name = "template"

    async def write(self, report: PlanCheckReport) -> SummaryOutcome:
        """Render the three sections and the disclaimer from the report's own values."""
        text = self.render(report)
        section = SummarySection(
            text=text,
            generated_by="template",
            model=None,
            citations=extract_citations(text),
            tool_calls=[],
        )
        return SummaryOutcome(section=section, usage=UsageInfo())

    def render(self, report: PlanCheckReport) -> str:
        """Return the Markdown text."""
        parts = [
            f"## {PLANCHECK_SECTION_HEADINGS[0]}",
            self._drawings(report),
            f"## {PLANCHECK_SECTION_HEADINGS[1]}",
            self._findings(report),
            f"## {PLANCHECK_SECTION_HEADINGS[2]}",
            self._next_steps(report),
            PLANCHECK_DISCLAIMER,
        ]
        return "\n\n".join(parts)

    @staticmethod
    def _fact(report: PlanCheckReport, key: str) -> ProposalFact | None:
        return report.fact(key)

    def _drawings(self, report: PlanCheckReport) -> str:
        feas = report.feasibility
        where = feas.location.matched_address or report.input.address or f"APN {feas.parcel.apn}"
        sheets = ", ".join(
            f"{s.sheet_number or 'p.' + str(s.page_index + 1)} ({s.kind.replace('_', ' ')})"
            for s in report.sheets
        )
        lines = [
            f"**{where}** (APN {feas.parcel.apn}, zone **{feas.zoning.zone_string}**) - "
            f"{report.source.page_count}-sheet {report.source.format.upper()} set: {sheets}."
        ]
        bullets: list[str] = []
        units = self._fact(report, "proposed_units")
        stories = self._fact(report, "stories")
        ptype = (report.input.project_type or "residential").replace("_", " ")
        if units is not None or stories is not None:
            bullets.append(
                f"- Project: {ptype}, {_fmt(units.value if units else None, 'dwelling unit(s)')}, "
                f"{_fmt(stories.value if stories else None, 'stories')} "
                f"({_sheets_of((units or stories).sources) or 'no sheet reference'})."
            )
        lot = self._fact(report, "lot_area_sqft")
        lot_text = _fmt(lot.value if lot else None, "sq ft")
        bullets.append(
            f"- Lot area on the drawings: {lot_text}; Assessor lot area "
            f"{feas.parcel.lot_area_sqft:,.0f} sq ft (the Assessor value is used by the checks)."
        )
        rfa = self._fact(report, "proposed_rfa_sqft")
        if rfa is not None:
            bullets.append(
                f"- Residential floor area: {_fmt(rfa.value, 'sq ft')} "
                f"({_sheets_of(rfa.sources) or 'not stated'})."
            )
        height = self._fact(report, "proposed_height_ft")
        datum = self._fact(report, "height_datum")
        if height is not None:
            datum_text = f", measured from {datum.value}" if datum and datum.value else ""
            bullets.append(
                f"- Building height: {_fmt(height.value, 'ft')}{datum_text} "
                f"({_sheets_of(height.sources) or 'not stated'})."
            )
        setbacks = [
            self._fact(report, k) for k in ("front_setback_ft", "side_setback_ft", "rear_setback_ft")
        ]
        present = [s for s in setbacks if s is not None]
        if present:
            bullets.append(
                "- Yards: "
                + "; ".join(f"{s.label.lower()} {_fmt(s.value, 'ft')}" for s in present)
                + f" ({_sheets_of([src for s in present for src in s.sources]) or 'not stated'})."
            )
        parking = self._fact(report, "parking_spaces")
        if parking is not None:
            bullets.append(f"- Parking: {_fmt(parking.value, 'space(s)')}.")
        adu = self._fact(report, "adu_present")
        if adu is not None:
            bullets.append(
                "- ADU: shown on the plans." if adu.value else "- ADU: none shown on the plans."
            )
        unread = [f.label for f in report.facts if f.status == "needs_info"]
        if unread:
            bullets.append(
                "- Not read (needs info, not guessed): " + ", ".join(unread) + "."
            )
        lines.append("\n".join(bullets))
        return "\n\n".join(lines)

    def _finding_line(self, finding: Finding) -> str:
        where = _sheets_of(finding.sheet_refs)
        where_text = f" - see {where}" if where else " - decided from site data"
        measured = _fmt(finding.measured, finding.unit)
        limit = _fmt(finding.limit, finding.unit)
        numbers = ""
        if finding.measured is not None or finding.limit is not None:
            numbers = f" ({measured} vs limit {limit})"
        return (
            f"- **{finding.title}**: {STATUS_WORD[finding.status]}{numbers}. "
            f"{finding.message} ({finding.citation.short()}){where_text}."
        )

    def _findings(self, report: PlanCheckReport) -> str:
        findings = report.findings
        if not findings:
            return "- No zoning rule could be evaluated for this site."
        ordered = sorted(
            findings,
            key=lambda f: {"fail": 0, "needs_info": 1, "pass": 2, "not_applicable": 3}[f.status],
        )
        lines = [self._finding_line(f) for f in ordered if f.status in ("fail", "needs_info")]
        passes = [f for f in ordered if f.status == "pass"]
        if passes:
            lines.append(
                "- Within their limits: "
                + "; ".join(f"{f.title} ({f.citation.short()})" for f in passes)
                + "."
            )
        skipped = [f for f in ordered if f.status == "not_applicable"]
        if skipped:
            lines.append(
                "- Not applicable: " + "; ".join(f"{f.title}: {f.message}" for f in skipped)
            )
        counts = report.stats.findings
        lines.append(
            f"- Totals: {counts.get('fail', 0)} fail, {counts.get('needs_info', 0)} needs info, "
            f"{counts.get('pass', 0)} pass, {counts.get('not_applicable', 0)} not applicable."
        )
        return "\n".join(lines)

    def _next_steps(self, report: PlanCheckReport) -> str:
        steps: list[str] = []
        for finding in report.findings:
            if finding.status == "needs_info":
                where = _sheets_of(finding.sheet_refs) or "the drawings"
                steps.append(
                    f"Dimension or state {', '.join(finding.fact_keys[:1]).replace('_', ' ')} "
                    f"on {where} so the {finding.title.lower()} check can be decided "
                    f"({finding.citation.short()})."
                )
            elif finding.status == "fail":
                steps.append(
                    f"Revise the design or document the exception for {finding.title.lower()}: "
                    f"{finding.message} ({finding.citation.short()})."
                )
        if report.commonly_cited:
            cited = "; ".join(
                f"{c.text.split('. ')[0].rstrip('.')} ({c.citation.short()})"
                for c in report.commonly_cited[:3]
            )
            steps.append(
                f"Expect LADBS to ask for items commonly cited for projects like this: {cited}. "
                "These are not findings."
            )
        for flag in report.feasibility.flags:
            if flag.status == "yes" and flag.key in ("hpoz", "historic_resource", "coastal_zone"):
                cite = f" ({flag.citation.short()})" if flag.citation else ""
                steps.append(f"{flag.label}{cite}: {flag.impact.split('. ')[0].rstrip('.')}.")
        steps.append(
            "Confirm the zone string and lot dimensions on ZIMAS, then book an LADBS plan-check "
            "appointment; the City makes every determination."
        )
        return "\n".join(f"{i}. {step}" for i, step in enumerate(steps, start=1))


# --------------------------------------------------------------------------- Claude writer


def build_plancheck_options(settings: Settings, server: Any, api_key: str) -> ClaudeAgentOptions:
    """The ``ClaudeAgentOptions`` for the plan-check summary agent."""
    return ClaudeAgentOptions(
        model=settings.summary_model,
        system_prompt=PLANCHECK_SYSTEM_PROMPT,
        mcp_servers={SERVER_NAME: server},
        allowed_tools=list(ALLOWED_TOOLS),
        tools=[],
        permission_mode="bypassPermissions",
        max_turns=8,
        env={"ANTHROPIC_API_KEY": api_key},
    )


def _short_tool_name(name: str) -> str:
    prefix = f"mcp__{SERVER_NAME}__"
    return name[len(prefix) :] if name.startswith(prefix) else name


class ClaudeAgentPlanCheckSummaryWriter:
    """Writes the summary with the Claude Agent SDK and the in-process ``lapc_plancheck`` tools.

    On any SDK error, timeout or content-check failure the template summary is returned instead
    and a warning is appended to ``report.warnings``; usage of the failed run is still reported.
    """

    name = "claude_agent_sdk"

    def __init__(
        self,
        settings: Settings,
        pack: RulePack,
        *,
        fallback: TemplatePlanCheckSummaryWriter | None = None,
        timeout_s: float = 180.0,
    ) -> None:
        if not settings.anthropic_api_key:
            raise ValueError("ClaudeAgentPlanCheckSummaryWriter needs settings.anthropic_api_key")
        self.settings = settings
        self.pack = pack
        self.fallback = fallback or TemplatePlanCheckSummaryWriter()
        self.timeout_s = timeout_s

    async def write(self, report: PlanCheckReport) -> SummaryOutcome:
        """Run the agent; fall back to the template (with a warning) when anything goes wrong."""
        usage = UsageInfo(model=self.settings.summary_model)
        try:
            async with asyncio.timeout(self.timeout_s):
                text, tool_calls, model, usage = await self._run(report)
            problems = check_plancheck_summary(text)
            if problems:
                raise SummaryError("; ".join(problems))
        except Exception as exc:  # noqa: BLE001 - any failure must degrade to the template
            log.warning(
                "Claude plan-check summary failed (%s: %s); using template", type(exc).__name__, exc
            )
            report.warnings.append(
                f"Claude summary unavailable ({type(exc).__name__}: {exc}); the deterministic "
                "template summary is shown instead."
            )
            outcome = await self.fallback.write(report)
            return SummaryOutcome(section=outcome.section, usage=usage)
        text = ensure_plancheck_disclaimer(text)
        section = SummarySection(
            text=text,
            generated_by="claude_agent_sdk",
            model=model,
            citations=extract_citations(text),
            tool_calls=tool_calls,
        )
        return SummaryOutcome(section=section, usage=usage)

    async def _run(self, report: PlanCheckReport) -> tuple[str, list[str], str, UsageInfo]:
        api_key = self.settings.anthropic_api_key or ""
        server = create_plancheck_server(PlanCheckToolContext(report=report, pack=self.pack))
        options = build_plancheck_options(self.settings, server, api_key)
        tool_calls: list[str] = []
        result_text: str | None = None
        result: ResultMessage | None = None
        model = self.settings.summary_model
        async for message in claude_agent_sdk.query(
            prompt=build_plancheck_prompt(report), options=options
        ):
            if isinstance(message, AssistantMessage):
                if message.model:
                    model = message.model
                for block in message.content:
                    if isinstance(block, ToolUseBlock):
                        tool_calls.append(_short_tool_name(block.name))
            elif isinstance(message, ResultMessage):
                result = message
                if message.is_error:
                    errors = "; ".join(message.errors or []) or message.subtype
                    raise SummaryError(f"agent run ended with an error: {errors}")
                result_text = message.result
        if not result_text:
            raise SummaryError("agent run produced no result text")
        return result_text, tool_calls, model, usage_from_result(result, model)


# --------------------------------------------------------------------------- entry point


def select_plancheck_writer(settings: Settings, pack: RulePack) -> PlanCheckSummaryWriter:
    """``ClaudeAgentPlanCheckSummaryWriter`` when an API key is configured, else the template."""
    if settings.anthropic_api_key:
        return ClaudeAgentPlanCheckSummaryWriter(settings, pack)
    return TemplatePlanCheckSummaryWriter()
