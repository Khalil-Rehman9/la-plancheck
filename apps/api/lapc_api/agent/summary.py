"""Summary writers: the Claude Agent SDK writer and the deterministic template fallback.

Backend selection follows the contract: ``ANTHROPIC_API_KEY`` set -> :class:`ClaudeAgentSummaryWriter`
(which still falls back to the template on any SDK error and records a warning on the report);
otherwise :class:`TemplateSummaryWriter`. Both produce the same three Markdown sections and end
with the one-line disclaimer.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Protocol, runtime_checkable

import claude_agent_sdk
from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, ToolUseBlock

from lapc_rules import RulePack

from ..schemas import DISCLAIMER, FeasibilityReport, Flag, SummarySection
from ..settings import Settings
from .prompts import FORBIDDEN_WORDS, SECTION_HEADINGS, SYSTEM_PROMPT, build_user_prompt
from .tools import ALLOWED_TOOLS, SERVER_NAME, ReportToolContext, create_report_server

log = logging.getLogger(__name__)

_CITATION_RE = re.compile(
    r"\b(LAMC|LAAC|Gov\. Code|Pub\. Res\. Code)\s+(\d[\w.\-]*(?:\s*(?:/|,)\s*\d[\w.\-]*)*"
    r"(?:\s+[A-Z](?:\.\d+)*(?:\([a-z0-9]+\))*)?)"
)


class SummaryError(RuntimeError):
    """The Claude summary could not be produced or failed the content checks."""


@runtime_checkable
class SummaryWriter(Protocol):
    """Anything that writes the summary section of a report."""

    name: str

    async def write(self, report: FeasibilityReport) -> SummarySection:
        """Return the summary for ``report`` (may append to ``report.warnings``)."""
        ...


# --------------------------------------------------------------------------- shared helpers


def extract_citations(text: str) -> list[str]:
    """Unique ``"LAMC 12.08 C"``-style citations in the order they appear."""
    found: list[str] = []
    for match in _CITATION_RE.finditer(text):
        citation = re.sub(r"\s+", " ", f"{match.group(1)} {match.group(2)}").strip(" .,;")
        if citation not in found:
            found.append(citation)
    return found


def forbidden_words_in(text: str) -> list[str]:
    """Which of :data:`FORBIDDEN_WORDS` appear as whole words (case-insensitive)."""
    return [w for w in FORBIDDEN_WORDS if re.search(rf"\b{re.escape(w)}\b", text, re.IGNORECASE)]


def missing_sections(text: str) -> list[str]:
    """Section headings the summary should contain but does not."""
    return [h for h in SECTION_HEADINGS if not re.search(rf"^#+\s*{re.escape(h)}", text, re.M)]


def ensure_disclaimer(text: str) -> str:
    """Append the one-line disclaimer when the model left it out."""
    return text if DISCLAIMER in text else text.rstrip() + "\n\n" + DISCLAIMER


def check_summary(text: str) -> list[str]:
    """Content problems that make a model summary unusable (empty list when it is fine)."""
    problems: list[str] = []
    if not text.strip():
        problems.append("empty summary")
    words = forbidden_words_in(text)
    if words:
        problems.append("uses forbidden wording: " + ", ".join(words))
    missing = missing_sections(text)
    if missing:
        problems.append("missing section(s): " + ", ".join(missing))
    return problems


# --------------------------------------------------------------------------- template writer


def _cite(item: Any) -> str:
    return f"({item.citation.short()})"


def _yes_flags(report: FeasibilityReport) -> list[Flag]:
    return [f for f in report.flags if f.status == "yes" and f.source_dataset != "computed"]


_ABBREVIATION_END = re.compile(r"(?:\b(?:e\.g|i\.e|etc|Ord|No|Gov|Pub|Res|Sec|approx|vs))\.$")


def _first_sentence(text: str) -> str:
    """Return the first sentence of ``text`` without splitting on abbreviations like "e.g."."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    taken: list[str] = []
    for part in parts:
        taken.append(part)
        if not _ABBREVIATION_END.search(part):
            break
    return " ".join(taken)


_NEXT_STEPS: dict[str, str] = {
    "hillside_area": "Commission a slope analysis (surveyor or civil engineer) to fix the Baseline Hillside Ordinance floor-area band (LAMC 12.21 C.10).",
    "hcr": "Ask City Planning about the Hillside Construction Regulation grading and haul-route limits before sizing the project (LAMC 13.20).",
    "vhfhsz": "Plan for Chapter 7A exterior construction and an LAFD fuel-modification plan (LAMC 91.7A).",
    "alquist_priolo": "Engage a licensed geologist for the fault-rupture investigation LADBS requires (Pub. Res. Code 2621).",
    "fault_rupture_study_area": "Engage a licensed geologist for the City fault investigation (LAMC 91.1803).",
    "liquefaction": "Order a geotechnical report that addresses liquefaction (LAMC 91.1803).",
    "landslide": "Order a geotechnical report that addresses slope stability (LAMC 91.1803).",
    "hpoz": "Meet the Office of Historic Resources early; most exterior work needs a Certificate of Appropriateness (LAMC 12.20.3).",
    "historic_resource": "Consult the Office of Historic Resources about Cultural Heritage Commission review before designing alterations (LAAC 22.171).",
    "specific_plan": "Read the specific plan standards and budget for a Project Permit Compliance case (LAMC 11.5.7).",
    "coastal_zone": "Budget for a Coastal Development Permit and, in the dual-permit area, Coastal Commission review (LAMC 12.20.2).",
    "cpio": "Check the CPIO subarea standards and clearance process with City Planning (LAMC 13.14).",
    "ico": "Read the Interim Control Ordinance text to confirm the project is not restricted (LAMC 12.32).",
    "flood_zone": "Obtain an elevation certificate and design to the flood-hazard regulations.",
    "methane_zone": "Order methane testing and design the Division 71 mitigation system (LAMC 91.7104).",
    "oil_field": "Check CalGEM well records for abandoned wells on the lot (Pub. Res. Code 3208.1).",
}


class TemplateSummaryWriter:
    """Deterministic Markdown summary built from the report (no model involved)."""

    name = "template"

    async def write(self, report: FeasibilityReport) -> SummarySection:
        """Render the three sections and the disclaimer from the report's own values."""
        text = self.render(report)
        return SummarySection(
            text=text,
            generated_by="template",
            model=None,
            citations=extract_citations(text),
            tool_calls=[],
        )

    def render(self, report: FeasibilityReport) -> str:
        """Return the Markdown text."""
        parts = [
            f"## {SECTION_HEADINGS[0]}",
            self._what_you_can_build(report),
            f"## {SECTION_HEADINGS[1]}",
            self._constraints(report),
            f"## {SECTION_HEADINGS[2]}",
            self._next_steps(report),
            DISCLAIMER,
        ]
        return "\n\n".join(parts)

    def _what_you_can_build(self, report: FeasibilityReport) -> str:
        env = report.envelope
        parcel = report.parcel
        lines: list[str] = []
        where = report.location.matched_address or report.input.address or f"APN {parcel.apn}"
        area = f"{parcel.lot_area_sqft:,.0f} sq ft ({parcel.lot_area_source})"
        lines.append(
            f"**{where}** (APN {parcel.apn}) is zoned **{report.zoning.zone_string}** - "
            f"{report.zoning.zone_description}. The lot measures about {area}."
        )
        if not report.zoning.is_residential:
            lines.append(
                "This zone is not covered by the residential rule pack, so no development "
                "envelope was computed; the overlay flags below still apply."
            )
            return "\n\n".join(lines)
        bullets: list[str] = []
        density = env.get("max_density_units")
        if density is not None:
            bullets.append(f"- Base density: {density.value_text} {_cite(density)}.")
        height = env.get("max_height_ft")
        if height is not None:
            bullets.append(f"- Height limit: {height.value_text} {_cite(height)}.")
        setbacks = [env.get(k) for k in ("front_setback_ft", "side_setback_ft", "rear_setback_ft")]
        setback_items = [s for s in setbacks if s is not None]
        if setback_items:
            text = "; ".join(f"{s.label.lower()} {s.value_text}" for s in setback_items)
            cites = ", ".join(sorted({s.citation.short() for s in setback_items}))
            bullets.append(f"- Yards: {text} ({cites}).")
        rfa = env.get("max_rfa_sqft")
        far = env.get("max_far")
        if rfa is not None and rfa.value is not None:
            bullets.append(f"- Residential floor area: up to {rfa.value_text} {_cite(rfa)}.")
        elif far is not None and far.value is not None:
            bullets.append(f"- Floor area: {far.value_text} {_cite(far)}.")
        elif far is not None:
            bullets.append(
                f"- Floor area: set by the hillside slope-band table once the average slope is "
                f"known {_cite(far)}."
            )
        coverage = env.get("max_lot_coverage_pct")
        if coverage is not None:
            bullets.append(f"- Lot coverage: {coverage.value_text} {_cite(coverage)}.")
        parking = env.get("parking_spaces")
        if parking is not None:
            bullets.append(f"- Parking: {parking.value_text} {_cite(parking)}.")
        adu = report.adu
        if adu.allowed and adu.items:
            size = next((i for i in adu.items if i.key == "adu_max_sqft"), adu.items[0])
            bullets.append(f"- ADU: {size.value_text} {_cite(size)}.")
        sb9 = report.sb9
        reason = _first_sentence(sb9.reasons[0]).rstrip(".") if sb9.reasons else ""
        bullets.append(
            f"- SB 9: eligibility **{sb9.eligibility.replace('_', ' ')}** "
            f"({sb9.citation.short()})" + (f": {reason}." if reason else ".")
        )
        lines.append("\n".join(bullets))
        if report.findings:
            lines.append(self._findings(report))
        return "\n\n".join(lines)

    @staticmethod
    def _findings(report: FeasibilityReport) -> str:
        """Findings for the checked proposal as bullets (kept inside the first section)."""
        bullets = [
            "Checked against the proposal "
            f"({report.proposal.source if report.proposal else 'manual'} facts):"
        ]
        for finding in report.findings:
            bullets.append(
                f"- {finding.finding_id} {finding.title}: **{finding.status.replace('_', ' ')}** - "
                f"{finding.message} ({finding.citation.short()})"
            )
        return "\n".join(bullets)

    def _constraints(self, report: FeasibilityReport) -> str:
        flags = _yes_flags(report)
        informational = {"community_plan_area", "council_district", "city_boundary"}
        constraining = [f for f in flags if f.key not in informational]
        lines: list[str] = []
        if constraining:
            for flag in constraining:
                cite = f" ({flag.citation.short()})" if flag.citation else ""
                lines.append(
                    f"- **{flag.label}**{cite}: {_first_sentence(flag.explanation)} "
                    f"{_first_sentence(flag.impact)}"
                )
        else:
            lines.append(
                "- No mapped hillside, fire, seismic, historic, coastal or specific-plan overlay "
                "intersects this parcel; the base zone rules govern."
            )
        context = [f for f in flags if f.key in ("community_plan_area", "council_district")]
        if context:
            lines.append(
                "- Context: "
                + "; ".join(f"{f.label} {f.attributes.get('name', '')}".strip() for f in context)
                + "."
            )
        unknown = [f.label for f in report.flags if f.status == "unknown"]
        if unknown:
            lines.append("- Not evaluated (layer not loaded): " + ", ".join(unknown) + ".")
        unverified = [i for i in report.envelope.items if i.review_status == "needs_verification"]
        if unverified:
            lines.append(
                f"- {len(unverified)} envelope value(s) are still marked needs_verification "
                "against the current LAMC text."
            )
        return "\n".join(lines)

    def _next_steps(self, report: FeasibilityReport) -> str:
        steps = [
            "1. Confirm the zone string, overlays and lot dimensions on ZIMAS (zimas.lacity.org) "
            "and pull the Assessor map for the exact lot lines."
        ]
        for flag in _yes_flags(report):
            step = _NEXT_STEPS.get(flag.key)
            if step:
                steps.append(f"{len(steps) + 1}. {step}")
        if report.zoning.is_residential:
            steps.append(
                f"{len(steps) + 1}. Have a licensed architect or engineer size the project to the "
                "envelope above, then book an LADBS preliminary plan-check meeting; the City makes "
                "every determination."
            )
        return "\n".join(steps)


# --------------------------------------------------------------------------- Claude writer


def build_options(settings: Settings, server: Any, api_key: str) -> ClaudeAgentOptions:
    """The ``ClaudeAgentOptions`` the contract prescribes for the summary agent."""
    return ClaudeAgentOptions(
        model=settings.summary_model,
        system_prompt=SYSTEM_PROMPT,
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


class ClaudeAgentSummaryWriter:
    """Writes the summary with the Claude Agent SDK and the in-process ``lapc`` tools.

    On any SDK error, timeout or content-check failure the template summary is returned instead
    and a warning is appended to ``report.warnings``.
    """

    name = "claude_agent_sdk"

    def __init__(
        self,
        settings: Settings,
        pack: RulePack,
        *,
        fallback: TemplateSummaryWriter | None = None,
        timeout_s: float = 180.0,
    ) -> None:
        if not settings.anthropic_api_key:
            raise ValueError("ClaudeAgentSummaryWriter needs settings.anthropic_api_key")
        self.settings = settings
        self.pack = pack
        self.fallback = fallback or TemplateSummaryWriter()
        self.timeout_s = timeout_s

    async def write(self, report: FeasibilityReport) -> SummarySection:
        """Run the agent; fall back to the template (with a warning) when anything goes wrong."""
        try:
            async with asyncio.timeout(self.timeout_s):
                text, tool_calls, model = await self._run(report)
            problems = check_summary(text)
            if problems:
                raise SummaryError("; ".join(problems))
        except Exception as exc:  # noqa: BLE001 - any failure must degrade to the template
            log.warning("Claude summary failed (%s: %s); using template", type(exc).__name__, exc)
            report.warnings.append(
                f"Claude summary unavailable ({type(exc).__name__}: {exc}); the deterministic "
                "template summary is shown instead."
            )
            return await self.fallback.write(report)
        text = ensure_disclaimer(text)
        return SummarySection(
            text=text,
            generated_by="claude_agent_sdk",
            model=model,
            citations=extract_citations(text),
            tool_calls=tool_calls,
        )

    async def _run(self, report: FeasibilityReport) -> tuple[str, list[str], str]:
        api_key = self.settings.anthropic_api_key or ""
        server = create_report_server(ReportToolContext(report=report, pack=self.pack))
        options = build_options(self.settings, server, api_key)
        tool_calls: list[str] = []
        result_text: str | None = None
        model = self.settings.summary_model
        async for message in claude_agent_sdk.query(
            prompt=build_user_prompt(report), options=options
        ):
            if isinstance(message, AssistantMessage):
                if message.model:
                    model = message.model
                for block in message.content:
                    if isinstance(block, ToolUseBlock):
                        tool_calls.append(_short_tool_name(block.name))
            elif isinstance(message, ResultMessage):
                if message.is_error:
                    errors = "; ".join(message.errors or []) or message.subtype
                    raise SummaryError(f"agent run ended with an error: {errors}")
                result_text = message.result
        if not result_text:
            raise SummaryError("agent run produced no result text")
        return result_text, tool_calls, model


# --------------------------------------------------------------------------- entry points


def select_summary_writer(settings: Settings, pack: RulePack) -> SummaryWriter:
    """``ClaudeAgentSummaryWriter`` when an API key is configured, else the template."""
    if settings.anthropic_api_key:
        return ClaudeAgentSummaryWriter(settings, pack)
    return TemplateSummaryWriter()


async def write_summary(
    report: FeasibilityReport,
    *,
    settings: Settings,
    pack: RulePack | None = None,
    writer: SummaryWriter | None = None,
) -> SummarySection:
    """Contract entry point: write the summary for ``report`` with the selected backend."""
    if writer is None:
        if pack is None:
            from lapc_rules import default_pack

            pack = default_pack()
        writer = select_summary_writer(settings, pack)
    return await writer.write(report)
