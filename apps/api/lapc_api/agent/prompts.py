"""System and user prompts for the Claude summary writer (contract section 4).

The model only explains what the rules engine computed: every number it writes must already be
in the report, cited to its LAMC / Gov. Code section.
"""

from __future__ import annotations

import json
from typing import Any

from ..schemas import DISCLAIMER, FeasibilityReport

SECTION_HEADINGS: tuple[str, str, str] = (
    "What you can build",
    "Constraints and overlays",
    "Next steps",
)

FORBIDDEN_WORDS: tuple[str, ...] = ("approved", "compliant")

MIN_WORDS = 180
MAX_WORDS = 320

SYSTEM_PROMPT = f"""You write the plain-English summary of a zoning feasibility PRE-CHECK for a parcel in the City of Los Angeles. The reader is an architect or property owner.

Hard rules:
1. Use ONLY facts from the report you are given and from the lapc tools (lookup_parcel, get_zoning_rules, explain_rule). Never invent a number, a rule or a code section. If something is not in the report, say it is not evaluated.
2. Every numeric statement (heights, setbacks, floor area, lot area, unit counts, parking, ADU sizes) cites its code section in parentheses, e.g. "33 ft (LAMC 12.21.1 A.1)". Use the citation that comes with the rule.
3. Never use the words "approved", "approval", "compliant" or "compliance" about the project; this is a pre-check, not a determination. Prefer "appears allowed", "the rule sets", "expect".
4. Write {MIN_WORDS}-{MAX_WORDS} words of Markdown with exactly three short sections, with these level-2 headings in this order:
   ## {SECTION_HEADINGS[0]}
   ## {SECTION_HEADINGS[1]}
   ## {SECTION_HEADINGS[2]}
5. Mention each flag whose status is "yes" and what it changes; do not list flags whose status is "no".
6. Point out SB 9 eligibility and the ADU allowance in one or two sentences each.
7. Call the tools when you need the envelope or a rule's explanation; do not call them repeatedly for the same thing.
8. End with this exact one-line disclaimer as the final paragraph, verbatim:
{DISCLAIMER}

Output only the Markdown summary, no preamble."""


def _compact_item(item: Any) -> dict[str, Any]:
    return {
        "key": item.key,
        "label": item.label,
        "value_text": item.value_text,
        "citation": item.citation.short(),
        "review_status": item.review_status,
    }


def report_facts(report: FeasibilityReport) -> dict[str, Any]:
    """The compact, citation-bearing view of the report the prompt (and tools) hand to the model.

    When the report carries ``findings`` (a proposal was checked) they are added as a
    ``findings`` block so the model can explain them; it never decides them.
    """
    facts: dict[str, Any] = {
        "address": report.location.matched_address or report.input.address,
        "apn": report.parcel.apn,
        "lot_area_sqft": report.parcel.lot_area_sqft,
        "lot_area_source": report.parcel.lot_area_source,
        "lot_width_ft": report.parcel.lot_width_ft,
        "lot_depth_ft": report.parcel.lot_depth_ft,
        "zoning": {
            "zone_string": report.zoning.zone_string,
            "zone_description": report.zoning.zone_description,
            "height_district": report.zoning.height_district,
            "split_zoning": report.zoning.split_zoning,
            "is_residential": report.zoning.is_residential,
        },
        "flags_yes": [
            {
                "key": f.key,
                "label": f.label,
                "explanation": f.explanation,
                "impact": f.impact,
                "citation": f.citation.short() if f.citation else None,
            }
            for f in report.flags
            if f.status == "yes" and f.source_dataset != "computed"
        ],
        "flags_unknown": [f.key for f in report.flags if f.status == "unknown"],
        "envelope": [_compact_item(i) for i in report.envelope.items],
        "sb9": {
            "eligibility": report.sb9.eligibility,
            "reasons": report.sb9.reasons,
            "citation": report.sb9.citation.short(),
        },
        "adu": {
            "allowed": report.adu.allowed,
            "items": [_compact_item(i) for i in report.adu.items],
            "notes": report.adu.notes,
        },
        "warnings": report.warnings,
    }
    if report.findings:
        facts["findings"] = [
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
            }
            for f in report.findings
        ]
    return facts


def build_user_prompt(report: FeasibilityReport) -> str:
    """The user turn: the compact report plus the ask."""
    facts = json.dumps(report_facts(report), indent=1, default=str)
    return (
        "Write the summary for this feasibility pre-check report. The report JSON below is the "
        "complete set of facts you may use; the lapc tools return the same data with rule "
        "explanations."
        + (
            " The 'findings' block lists what the rules engine decided about the proposal; "
            "explain each finding with its citation, never re-decide it."
            if report.findings
            else ""
        )
        + f"\n\n```json\n{facts}\n```"
    )
