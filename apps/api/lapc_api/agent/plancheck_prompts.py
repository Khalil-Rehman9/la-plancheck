"""Prompts for the plan-check summary writer (``PHASE2_CONTRACTS.md`` section 6.4).

The model explains what extraction read and what the rules engine decided; it never decides a
finding and never calls the project approved or compliant. Every numeric statement cites its
section; the text ends with :data:`~lapc_api.schemas.PLANCHECK_DISCLAIMER`.
"""

from __future__ import annotations

import json
from typing import Any

from ..schemas import PLANCHECK_DISCLAIMER, PlanCheckReport
from .prompts import MAX_WORDS, MIN_WORDS

PLANCHECK_SECTION_HEADINGS: tuple[str, str, str] = (
    "What the drawings show",
    "Findings",
    "Next steps",
)

PLANCHECK_SYSTEM_PROMPT = f"""You write the plain-English summary of a zoning plan PRE-CHECK for a residential drawing set in the City of Los Angeles. The reader is the architect or owner who uploaded the drawings.

Hard rules:
1. Use ONLY the facts, findings and sheets in the report you are given and in the lapc_plancheck tools (list_findings, get_finding, get_fact, list_sheets, explain_rule). Never invent a number, a dimension, a rule or a code section. A fact with status needs_info was not read; say so, never guess it.
2. The findings were decided by the versioned rules engine. Explain them; never re-decide, soften or overrule one.
3. Every numeric statement (heights, setbacks, floor area, lot area, unit counts, parking, ADU sizes) cites its code section in parentheses, e.g. "33 ft (LAMC 12.21.1 A.1)", and names the sheet it was read from, e.g. "see A-1".
4. Never use the words "approved", "approval", "compliant" or "compliance" about the project; this is a pre-check, not a determination. Prefer "the rule sets", "exceeds", "is below", "could not be read".
5. Write {MIN_WORDS}-{MAX_WORDS} words of Markdown with exactly three short sections, with these level-2 headings in this order:
   ## {PLANCHECK_SECTION_HEADINGS[0]}
   ## {PLANCHECK_SECTION_HEADINGS[1]}
   ## {PLANCHECK_SECTION_HEADINGS[2]}
6. In Findings list every fail and needs_info finding first, then summarise the passes in one sentence; mention not_applicable findings only in passing.
7. In Next steps say what to confirm or dimension on which sheet, and mention the "commonly cited" items as things LADBS often asks for (they are not findings).
8. End with this exact disclaimer as the final paragraph, verbatim:
{PLANCHECK_DISCLAIMER}

Output only the Markdown summary, no preamble."""


def _sheet_label(ref: Any) -> str:
    number = ref.sheet_number or f"page {ref.page_index + 1}"
    return f"{number} ({ref.sheet_title})" if ref.sheet_title else number


def plancheck_facts(report: PlanCheckReport) -> dict[str, Any]:
    """The compact, citation-bearing view of the report handed to the model and the tools."""
    feasibility = report.feasibility
    return {
        "address": feasibility.location.matched_address or report.input.address,
        "apn": feasibility.parcel.apn,
        "project_type": report.input.project_type,
        "zone_string": feasibility.zoning.zone_string,
        "zone_description": feasibility.zoning.zone_description,
        "assessor_lot_area_sqft": feasibility.parcel.lot_area_sqft,
        "sheets": [
            {
                "page_index": s.page_index,
                "sheet_number": s.sheet_number,
                "title": s.title,
                "kind": s.kind,
            }
            for s in report.sheets
        ],
        "facts": [
            {
                "key": f.key,
                "label": f.label,
                "value": f.value,
                "unit": f.unit,
                "status": f.status,
                "confidence": f.confidence,
                "method": f.method,
                "sheets": sorted({_sheet_label(src) for src in f.sources}),
                "note": f.note,
            }
            for f in report.facts
        ],
        "findings": [
            {
                "finding_id": f.finding_id,
                "rule_id": f.rule_id,
                "title": f.title,
                "status": f.status,
                "measured": f.measured,
                "limit": f.limit,
                "unit": f.unit,
                "message": f.message,
                "citation": f.citation.short(),
                "sheets": sorted({_sheet_label(ref) for ref in f.sheet_refs}),
            }
            for f in report.findings
        ],
        "flags_yes": [
            {
                "key": fl.key,
                "label": fl.label,
                "citation": fl.citation.short() if fl.citation else None,
            }
            for fl in feasibility.flags
            if fl.status == "yes" and fl.source_dataset != "computed"
        ],
        "commonly_cited": [
            {"correction_id": c.correction_id, "text": c.text, "citation": c.citation.short()}
            for c in report.commonly_cited
        ],
        "stats": report.stats.model_dump(),
        "warnings": report.warnings,
    }


def build_plancheck_prompt(report: PlanCheckReport) -> str:
    """The user turn: the compact report plus the ask."""
    facts = json.dumps(plancheck_facts(report), indent=1, default=str)
    return (
        "Write the summary for this plan pre-check report. The report JSON below is the complete "
        "set of facts you may use; the lapc_plancheck tools return the same data with rule "
        "explanations. The findings were decided by the rules engine: explain them, do not "
        "re-decide them.\n\n"
        f"```json\n{facts}\n```"
    )
