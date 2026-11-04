"""``render_plancheck_pdf(report, sheet_png) -> bytes``: the printable plan pre-check (section 6.5).

Adds to the feasibility PDF: a findings table (status, rule, measured vs limit, citation, sheet
refs), a facts table (value, confidence, method, sheet), one page per sheet that carries markups
with the raster and the markup rectangles / property-line polyline drawn over it (scaled from the
sheet's coordinate space), the "Commonly cited" list and the summary.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Flowable, KeepTogether, PageBreak

from ..schemas import Markup, PlanCheckReport, SheetInfo
from .base import (
    STYLE_BODY,
    STYLE_H2,
    STYLE_H3,
    STYLE_SMALL,
    STYLE_TITLE,
    banner,
    build_pdf,
    frame_height,
    frame_width,
    markdown_flowables,
    para,
    spacer,
    table,
)
from .feasibility_pdf import envelope_table, flags_table, site_table


def _fmt(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, dict):
        return ", ".join(f"{k}: {_fmt(v)}" for k, v in value.items())
    return str(value)


class SheetWithMarkups(Flowable):
    """A sheet raster scaled into the frame with its markups drawn over it."""

    def __init__(
        self,
        png: bytes,
        sheet: SheetInfo,
        markups: Sequence[Markup],
        max_width: float,
        max_height: float,
    ) -> None:
        super().__init__()
        self.png = png
        self.sheet = sheet
        self.markups = list(markups)
        with Image.open(io.BytesIO(png)) as image:
            self.px_width, self.px_height = image.size
        scale = min(max_width / self.px_width, max_height / self.px_height)
        self.draw_width = self.px_width * scale
        self.draw_height = self.px_height * scale

    def wrap(self, available_width: float, available_height: float) -> tuple[float, float]:
        """The drawn size."""
        return self.draw_width, self.draw_height

    def draw(self) -> None:
        """Image first, then rectangles / polylines in the sheet's coordinate space."""
        canv = self.canv
        canv.drawImage(
            ImageReader(io.BytesIO(self.png)), 0, 0, self.draw_width, self.draw_height
        )
        sx = self.draw_width / max(self.sheet.width, 1e-9)
        sy = self.draw_height / max(self.sheet.height, 1e-9)
        canv.setLineWidth(1.2)
        for markup in self.markups:
            canv.setStrokeColor(colors.HexColor(markup.color))
            if markup.kind == "bbox":
                x0, y0, x1, y1 = (float(v) for v in markup.coords)  # type: ignore[misc]
                canv.rect(
                    x0 * sx,
                    self.draw_height - y1 * sy,
                    max((x1 - x0) * sx, 1),
                    max((y1 - y0) * sy, 1),
                    stroke=1,
                    fill=0,
                )
            else:
                points = [(float(x) * sx, self.draw_height - float(y) * sy) for x, y in markup.coords]  # type: ignore[misc]
                path = canv.beginPath()
                path.moveTo(*points[0])
                for point in points[1:]:
                    path.lineTo(*point)
                canv.drawPath(path, stroke=1, fill=0)


def findings_table(report: PlanCheckReport) -> Flowable:
    """Findings with measured vs limit, citation and sheet refs."""
    rows = [["Id", "Status", "Rule", "Measured", "Limit", "Citation", "Sheets"]]
    for f in report.findings:
        unit = f" {f.unit}" if f.unit else ""
        sheets = ", ".join(
            sorted({r.sheet_number or f"p.{r.page_index + 1}" for r in f.sheet_refs})
        )
        rows.append(
            [
                f.finding_id,
                f.status.replace("_", " "),
                f"**{f.title}** - {f.message}",
                f"{_fmt(f.measured)}{unit if f.measured is not None else ''}",
                f"{_fmt(f.limit)}{unit if f.limit is not None else ''}",
                f.citation.short(),
                sheets or "-",
            ]
        )
    width = frame_width()
    return table(
        rows,
        [
            width * 0.07,
            width * 0.09,
            width * 0.4,
            width * 0.1,
            width * 0.1,
            width * 0.14,
            width * 0.1,
        ],
    )


def facts_table(report: PlanCheckReport) -> Flowable:
    """Extracted facts with confidence, method and sheet."""
    rows = [["Fact", "Value", "Status", "Confidence", "Method", "Sheet(s)"]]
    for fact in report.facts:
        unit = f" {fact.unit}" if fact.unit and fact.value is not None else ""
        sheets = ", ".join(
            sorted({s.sheet_number or f"p.{s.page_index + 1}" for s in fact.sources})
        )
        rows.append(
            [
                fact.label,
                f"{_fmt(fact.value) if fact.value is not None else 'not read'}{unit}",
                fact.status.replace("_", " "),
                f"{fact.confidence:.2f}",
                fact.method.replace("_", " "),
                sheets or "-",
            ]
        )
    width = frame_width()
    return table(
        rows, [width * 0.28, width * 0.2, width * 0.1, width * 0.1, width * 0.14, width * 0.18]
    )


def commonly_cited_flowables(report: PlanCheckReport) -> list[Flowable]:
    """The "Commonly cited for projects like this" list (never findings)."""
    out: list[Flowable] = [
        para("Commonly cited for projects like this", STYLE_H2),
        para(
            "Items LADBS and City Planning frequently ask for on projects like this one. These "
            "are not findings about these drawings.",
            STYLE_SMALL,
        ),
    ]
    for c in report.commonly_cited:
        out.append(
            para(
                f"- **{c.topic.replace('_', ' ')}**: {c.text} ({c.citation.short()}; "
                f"{c.frequency.replace('_', ' ')}, {c.review_status.replace('_', ' ')})",
                STYLE_SMALL,
            )
        )
    if not report.commonly_cited:
        out.append(para("- none", STYLE_SMALL))
    return out


def sheet_pages(
    report: PlanCheckReport, sheet_png: Callable[[int], bytes]
) -> list[Flowable]:
    """One page per sheet that carries markups."""
    out: list[Flowable] = []
    by_page: dict[int, list[Markup]] = {}
    for markup in report.markups:
        by_page.setdefault(markup.page_index, []).append(markup)
    width = frame_width()
    height = frame_height() - 1.3 * 72
    for sheet in report.sheets:
        markups = by_page.get(sheet.page_index)
        if not markups:
            continue
        out.append(PageBreak())
        heading = f"Sheet {sheet.sheet_number or sheet.page_index + 1}"
        if sheet.title:
            heading += f" - {sheet.title}"
        out.append(para(heading, STYLE_H2))
        out.append(
            para(
                f"Page {sheet.page_index + 1} of the uploaded set, classified {sheet.kind.replace('_', ' ')} "
                f"({sheet.classification_confidence:.2f}, {sheet.classification_method}). "
                f"{len(markups)} markup(s): red = fail, green = pass, amber = needs info, blue = fact.",
                STYLE_SMALL,
            )
        )
        out.append(SheetWithMarkups(sheet_png(sheet.page_index), sheet, markups, width, height))
        legend = [["Id", "Status", "Label"]]
        for m in markups:
            legend.append([m.id, m.status.replace("_", " "), m.label])
        out.append(spacer(4))
        out.append(table(legend, [width * 0.08, width * 0.12, width * 0.8]))
    return out


def render_plancheck_pdf(report: PlanCheckReport, sheet_png: Callable[[int], bytes]) -> bytes:
    """The printable plan pre-check; ``sheet_png(page_index)`` returns the sheet raster."""
    feas = report.feasibility
    stats = report.stats
    story: list[Flowable] = [
        para("Plan pre-check", STYLE_TITLE),
        banner(report.disclaimer),
        para(
            f"Job {report.job_id} - generated {report.generated_at:%Y-%m-%d %H:%M} UTC - "
            f"schema {report.schema_version} - {report.input.filename} "
            f"({report.source.format.upper()}, {report.source.page_count} pages, "
            f"sha256 {report.source.sha256[:16]}...) - extraction {report.extraction.backend}"
            + (f" / {report.extraction.vision_model}" if report.extraction.vision_model else "")
            + f" v{report.extraction.pipeline_version}",
            STYLE_SMALL,
        ),
        spacer(),
        para("Site and zoning", STYLE_H2),
        site_table(feas),
        para(
            f"Findings: {stats.findings.get('fail', 0)} fail, "
            f"{stats.findings.get('needs_info', 0)} needs info, {stats.findings.get('pass', 0)} pass, "
            f"{stats.findings.get('not_applicable', 0)} not applicable. Facts: "
            f"{stats.facts.get('ok', 0)} read, {stats.facts.get('needs_info', 0)} needs info.",
            STYLE_BODY,
        ),
        para("Findings", STYLE_H2),
    ]
    if report.findings:
        story.append(findings_table(report))
    else:
        story.append(para("No zoning rule could be evaluated.", STYLE_BODY))
    story.append(para("Facts read from the drawings", STYLE_H2))
    story.append(facts_table(report))
    if report.summary is not None:
        story.append(para("Summary", STYLE_H2))
        story.append(
            para(
                f"Generated by {report.summary.generated_by}"
                + (f" ({report.summary.model})" if report.summary.model else ""),
                STYLE_SMALL,
            )
        )
        story.extend(markdown_flowables(report.summary.text))
    story.extend(commonly_cited_flowables(report))
    story.append(para("Site feasibility", STYLE_H2))
    story.append(para("Development envelope", STYLE_H3))
    if feas.envelope.items:
        story.append(envelope_table(feas))
    story.append(para("Overlays and hazards", STYLE_H3))
    story.append(flags_table(feas))
    if report.warnings:
        story.append(KeepTogether([para("Warnings", STYLE_H2)]))
        for warning in report.warnings:
            story.append(para(f"- {warning}", STYLE_SMALL))
    story.extend(sheet_pages(report, sheet_png))
    return build_pdf(
        story, disclaimer=report.disclaimer, title=f"Plan pre-check {report.job_id}"
    )
