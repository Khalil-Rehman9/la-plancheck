"""Shared reportlab plumbing for the printable reports (section 6.5).

:class:`NumberedCanvas` is the two-pass canvas that draws the report's disclaimer (first sentence
in bold) and ``page N of M`` in the footer of **every** page. :func:`build_pdf` wraps a platypus
story in a letter-portrait ``SimpleDocTemplate`` using it. :func:`markdown_flowables` renders the
summary Markdown (``##`` headings, ``-`` bullets, ``1.`` steps, ``**bold**``) as paragraphs.
"""

from __future__ import annotations

import io
import re
from collections.abc import Sequence
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PAGE_SIZE = letter
MARGIN = 0.75 * inch
FOOTER_HEIGHT = 0.9 * inch
FOOTER_FONT_SIZE = 7.5
BODY_FONT = "Helvetica"
BOLD_FONT = "Helvetica-Bold"

_styles = getSampleStyleSheet()
STYLE_TITLE = ParagraphStyle("lapc-title", parent=_styles["Title"], fontSize=18, leading=22)
STYLE_H2 = ParagraphStyle(
    "lapc-h2", parent=_styles["Heading2"], fontSize=12.5, leading=15, spaceBefore=10, spaceAfter=4
)
STYLE_H3 = ParagraphStyle(
    "lapc-h3", parent=_styles["Heading3"], fontSize=10.5, leading=13, spaceBefore=6, spaceAfter=2
)
STYLE_BODY = ParagraphStyle("lapc-body", parent=_styles["BodyText"], fontSize=9, leading=12)
STYLE_SMALL = ParagraphStyle("lapc-small", parent=STYLE_BODY, fontSize=7.5, leading=9.5)
STYLE_CELL = ParagraphStyle("lapc-cell", parent=STYLE_BODY, fontSize=7.5, leading=9.5)
STYLE_BULLET = ParagraphStyle(
    "lapc-bullet", parent=STYLE_BODY, leftIndent=12, bulletIndent=2, alignment=TA_LEFT
)
STYLE_BANNER = ParagraphStyle(
    "lapc-banner",
    parent=STYLE_BODY,
    fontName=BOLD_FONT,
    fontSize=9.5,
    leading=12,
    textColor=colors.HexColor("#7c2d12"),
    backColor=colors.HexColor("#ffedd5"),
    borderPadding=5,
    spaceAfter=10,
)

TABLE_STYLE = TableStyle(
    [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
        ("FONTNAME", (0, 0), (-1, 0), BOLD_FONT),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9ca3af")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
)


def split_disclaimer(disclaimer: str) -> tuple[str, str]:
    """``("Pre-check, not approval.", "<the rest>")``."""
    first, sep, rest = disclaimer.partition(". ")
    return (first + ".", rest.strip()) if sep else (disclaimer, "")


def make_numbered_canvas(disclaimer: str) -> type[canvas.Canvas]:
    """A ``NumberedCanvas`` class bound to ``disclaimer`` (the footer text of every page)."""
    first, rest = split_disclaimer(disclaimer)

    class NumberedCanvas(canvas.Canvas):
        """Two-pass canvas: pages are buffered so the footer can say ``page N of M``."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict[str, Any]] = []

        def showPage(self) -> None:  # noqa: N802 - reportlab API
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.draw_footer(total)
                super().showPage()
            super().save()

        def draw_footer(self, total: int) -> None:
            """The disclaimer (first sentence bold) and the page counter."""
            width, _ = PAGE_SIZE
            text_width = width - 2 * MARGIN
            y = FOOTER_HEIGHT - 10
            self.setStrokeColor(colors.HexColor("#9ca3af"))
            self.setLineWidth(0.4)
            self.line(MARGIN, y + 4, width - MARGIN, y + 4)
            self.setFillColor(colors.black)
            self.setFont(BOLD_FONT, FOOTER_FONT_SIZE)
            self.drawString(MARGIN, y - 6, first)
            self.setFont(BODY_FONT, FOOTER_FONT_SIZE)
            lines = simpleSplit(rest, BODY_FONT, FOOTER_FONT_SIZE, text_width)
            for index, line in enumerate(lines):
                self.drawString(MARGIN, y - 6 - (index + 1) * (FOOTER_FONT_SIZE + 1.5), line)
            self.setFont(BODY_FONT, FOOTER_FONT_SIZE)
            self.drawRightString(
                width - MARGIN, y - 6, f"page {self._pageNumber} of {total}"
            )

    return NumberedCanvas


def build_pdf(story: Sequence[Flowable], *, disclaimer: str, title: str) -> bytes:
    """Lay ``story`` out on letter portrait pages with the disclaimer footer on every page."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=PAGE_SIZE,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=FOOTER_HEIGHT + 0.25 * inch,
        title=title,
        author="la-plancheck",
        subject="Pre-check, not approval",
    )
    doc.build(list(story), canvasmaker=make_numbered_canvas(disclaimer))
    return buffer.getvalue()


def frame_width() -> float:
    """Usable width between the margins."""
    return PAGE_SIZE[0] - 2 * MARGIN


def frame_height() -> float:
    """Usable height between the top margin and the footer."""
    return PAGE_SIZE[1] - MARGIN - FOOTER_HEIGHT - 0.25 * inch


# --------------------------------------------------------------------------- flowable helpers


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_RE = re.compile(r"`([^`]+)`")


def inline_markup(text: str) -> str:
    """Escape XML and turn ``**bold**`` / ```code``` into reportlab inline tags."""
    escaped = escape(text)
    escaped = _BOLD_RE.sub(r"<b>\1</b>", escaped)
    return _CODE_RE.sub(r"<font face='Courier'>\1</font>", escaped)


def para(text: str, style: ParagraphStyle = STYLE_BODY) -> Paragraph:
    """A paragraph with inline markup applied."""
    return Paragraph(inline_markup(text), style)


def cell(text: Any) -> Paragraph:
    """A wrapping table cell."""
    return Paragraph(inline_markup("" if text is None else str(text)), STYLE_CELL)


def table(rows: Sequence[Sequence[Any]], col_widths: Sequence[float] | None = None) -> Table:
    """A grid table whose cells wrap (first row is the header)."""
    data = [[cell(v) for v in row] for row in rows]
    out = Table(data, colWidths=list(col_widths) if col_widths else None, repeatRows=1)
    out.setStyle(TABLE_STYLE)
    return out


def banner(text: str) -> Paragraph:
    """The highlighted "pre-check, not approval" banner at the top of a report."""
    return Paragraph(inline_markup(text), STYLE_BANNER)


def markdown_flowables(text: str) -> list[Flowable]:
    """Render summary Markdown: ``##`` headings, ``-`` bullets, ``N.`` steps, paragraphs."""
    flowables: list[Flowable] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            flowables.append(para(" ".join(paragraph)))
            paragraph.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush()
            continue
        if line.startswith("## "):
            flush()
            flowables.append(para(line[3:], STYLE_H2))
        elif line.startswith("# "):
            flush()
            flowables.append(para(line[2:], STYLE_H2))
        elif line.startswith("### "):
            flush()
            flowables.append(para(line[4:], STYLE_H3))
        elif line.lstrip().startswith(("- ", "* ")):
            flush()
            flowables.append(
                Paragraph(inline_markup(line.lstrip()[2:]), STYLE_BULLET, bulletText="•")
            )
        elif re.match(r"^\d+\.\s", line.lstrip()):
            flush()
            number, _, body = line.lstrip().partition(" ")
            flowables.append(Paragraph(inline_markup(body), STYLE_BULLET, bulletText=number))
        else:
            paragraph.append(line.strip())
    flush()
    return flowables


def spacer(height: float = 6) -> Spacer:
    """Vertical space."""
    return Spacer(1, height)
