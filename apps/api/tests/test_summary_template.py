"""TemplateSummaryWriter: sections, citations, disclaimer, wording."""

from __future__ import annotations

import re

import pytest

from lapc_api.agent.prompts import SECTION_HEADINGS
from lapc_api.agent.summary import (
    TemplateSummaryWriter,
    _first_sentence,
    check_summary,
    ensure_disclaimer,
    extract_citations,
    forbidden_words_in,
    write_summary,
)
from lapc_api.schemas import DISCLAIMER, FeasibilityReport
from lapc_api.settings import Settings


@pytest.fixture(params=["getty_report", "ennis_report", "venice_report"])
def report(request: pytest.FixtureRequest) -> FeasibilityReport:
    return request.getfixturevalue(request.param)


async def test_template_has_three_sections_in_order(report: FeasibilityReport) -> None:
    section = await TemplateSummaryWriter().write(report)
    headings = re.findall(r"^## (.+)$", section.text, re.M)
    assert headings == list(SECTION_HEADINGS)
    assert section.generated_by == "template"
    assert section.model is None
    assert section.tool_calls == []


async def test_template_ends_with_disclaimer_and_avoids_forbidden_words(
    report: FeasibilityReport,
) -> None:
    section = await TemplateSummaryWriter().write(report)
    assert section.text.rstrip().endswith(DISCLAIMER)
    assert forbidden_words_in(section.text) == []
    assert "approved" not in section.text.lower()
    assert check_summary(section.text) == []


async def test_template_cites_lamc_for_numbers(report: FeasibilityReport) -> None:
    section = await TemplateSummaryWriter().write(report)
    assert section.citations, "template must carry LAMC citations"
    assert any(c.startswith("LAMC 12.") for c in section.citations)
    for item_key in ("max_height_ft", "front_setback_ft"):
        item = report.envelope.get(item_key)
        if item is not None:
            assert item.citation.short() in section.text
    assert report.sb9.citation.short() in section.text
    assert report.zoning.zone_string in section.text
    assert f"{report.parcel.lot_area_sqft:,.0f} sq ft" in section.text


async def test_template_mentions_yes_flags_not_no_flags(ennis_report: FeasibilityReport) -> None:
    text = (await TemplateSummaryWriter().write(ennis_report)).text
    assert "Hillside Area" in text and "Very High Fire Hazard" in text and "Ennis House" in text
    assert "Coastal Zone" not in text
    assert "slope analysis" in text  # next step for hillside
    assert "Office of Historic Resources" in text
    getty_text = (
        await TemplateSummaryWriter().write(
            ennis_report.model_copy(
                update={"flags": [f for f in ennis_report.flags if f.source_dataset == "computed"]}
            )
        )
    ).text
    assert "No mapped hillside" in getty_text


async def test_write_summary_selects_template_without_key(
    getty_report: FeasibilityReport, settings: Settings
) -> None:
    section = await write_summary(getty_report, settings=settings)
    assert section.generated_by == "template"


def test_extract_citations() -> None:
    text = "Height 33 ft (LAMC 12.21.1 A.1); yards (LAMC 12.08 C.1, LAMC 12.08 C.2). SB 9 (Gov. Code 65852.21 / 66411.7). Again LAMC 12.08 C.1."
    assert extract_citations(text) == [
        "LAMC 12.21.1 A.1",
        "LAMC 12.08 C.1",
        "LAMC 12.08 C.2",
        "Gov. Code 65852.21 / 66411.7",
    ]


def test_forbidden_words_and_disclaimer_helpers() -> None:
    assert forbidden_words_in("The project is Approved and compliant.") == ["approved", "compliant"]
    assert (
        forbidden_words_in("Pre-check, not approval. Non-compliance is not a word we test.") == []
    )
    assert ensure_disclaimer("## a\n\ntext").endswith(DISCLAIMER)
    assert ensure_disclaimer(DISCLAIMER).count(DISCLAIMER) == 1
    assert check_summary("")[0] == "empty summary"
    assert "missing section(s)" in check_summary("## What you can build\n\nx")[0]


def test_first_sentence_keeps_abbreviations() -> None:
    text = "Parcel is a designated historic resource (e.g. Historic-Cultural Monument), which SB 9 excludes. Second sentence."
    assert _first_sentence(text) == (
        "Parcel is a designated historic resource (e.g. Historic-Cultural Monument), which SB 9 excludes."
    )
    assert _first_sentence("Short one. Second.") == "Short one."
    assert _first_sentence("No terminator") == "No terminator"
