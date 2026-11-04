"""Printable PDFs: disclaimer on every page, markups page per sheet, ``GET /feasibility/report.pdf``."""

from __future__ import annotations

import io
from typing import Any

import pypdf
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE
from PIL import Image, ImageDraw

from lapc_api.agent.summary import TemplateSummaryWriter
from lapc_api.pdf import (
    markdown_flowables,
    render_feasibility_pdf,
    render_plancheck_pdf,
    split_disclaimer,
)
from lapc_api.schemas import DISCLAIMER, PLANCHECK_DISCLAIMER, FeasibilityReport, PlanCheckReport


def _pages(pdf: bytes) -> list[str]:
    reader = pypdf.PdfReader(io.BytesIO(pdf))
    return [page.extract_text() for page in reader.pages]


def _blank_png(width: int = 792, height: int = 612) -> bytes:
    image = Image.new("RGB", (width, height), "white")
    ImageDraw.Draw(image).rectangle([90, 70, 520, 600], outline="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_split_disclaimer() -> None:
    first, rest = split_disclaimer(PLANCHECK_DISCLAIMER)
    assert first == "Pre-check, not approval." and rest.startswith("Facts were extracted")
    assert split_disclaimer("No period") == ("No period", "")


async def test_feasibility_pdf_has_disclaimer_on_every_page(
    getty_report: FeasibilityReport,
) -> None:
    report = getty_report.model_copy(deep=True)
    report.summary = await TemplateSummaryWriter().write(report)
    pdf = render_feasibility_pdf(report)
    assert pdf.startswith(b"%PDF-")
    pages = _pages(pdf)
    assert len(pages) >= 2
    for index, text in enumerate(pages):
        assert "Pre-check, not approval" in text, index
        assert f"page {index + 1} of {len(pages)}" in text
    assert "R1-1" in pages[0] and "5503-016-001" in pages[0]
    assert "approved" not in "\n".join(pages).lower()


def test_plancheck_pdf_from_sample(sample_report: dict[str, Any]) -> None:
    report = PlanCheckReport.model_validate(sample_report)
    calls: list[int] = []

    def sheet_png(page_index: int) -> bytes:
        calls.append(page_index)
        return _blank_png()

    pdf = render_plancheck_pdf(report, sheet_png)
    pages = _pages(pdf)
    assert len(pages) >= 2
    for text in pages:
        assert "Pre-check, not approval" in text
    joined = "\n".join(pages)
    assert "Commonly cited for projects like this" in joined
    assert "zon.height.datum" not in joined  # ids stay internal; the text and citation are printed
    assert "LAMC 12.03" in joined
    assert "f-004" in joined and "A-1" in joined
    pages_with_markups = sorted({m.page_index for m in report.markups})
    assert sorted(calls) == pages_with_markups == [0, 1, 3]
    assert "Sheet A-1 - SITE PLAN" in joined and "m-009" in joined


def test_plancheck_pdf_without_summary_or_markups(sample_report: dict[str, Any]) -> None:
    report = PlanCheckReport.model_validate(sample_report)
    report.summary = None
    report.markups = []
    report.commonly_cited = []
    pdf = render_plancheck_pdf(report, lambda n: _blank_png())
    pages = _pages(pdf)
    assert all("Pre-check, not approval" in t for t in pages)
    assert "Sheet A-1" not in "\n".join(pages)


def test_markdown_flowables_cover_headings_bullets_steps() -> None:
    flows = markdown_flowables(
        "## Heading\n\n- bullet **bold**\n1. step one\n2. step two\n\nplain `code` text\nmore"
    )
    assert len(flows) == 5
    assert "<b>bold</b>" in flows[1].text and flows[1].bulletText == "•"
    assert flows[2].bulletText == "1." and flows[3].bulletText == "2."
    assert "plain" in flows[4].text and "more" in flows[4].text


def test_feasibility_pdf_endpoint(client: TestClient) -> None:
    response = client.get("/feasibility/report.pdf", params={"address": GETTY_HOUSE})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert (
        response.headers["content-disposition"] == 'inline; filename="feasibility-5503-016-001.pdf"'
    )
    pages = _pages(response.content)
    assert pages and all("Pre-check, not approval" in t for t in pages)
    assert "What you can build" in "\n".join(pages)

    no_summary = client.get(
        "/feasibility/report.pdf", params={"apn": "5503016001", "include_summary": "false"}
    )
    assert no_summary.status_code == 200
    assert "What you can build" not in "\n".join(_pages(no_summary.content))

    missing = client.get("/feasibility/report.pdf", params={"address": "1 Nowhere St, Los Angeles"})
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "geocode_failed"
    assert client.get("/feasibility/report.pdf", params={"apn": "0000-000-000"}).status_code == 404
    assert client.get("/feasibility/report.pdf").status_code == 422
    assert (
        client.get("/feasibility/report.pdf", params={"address": "a", "apn": "b"}).status_code
        == 422
    )
    assert DISCLAIMER.startswith("Pre-check, not approval.")
