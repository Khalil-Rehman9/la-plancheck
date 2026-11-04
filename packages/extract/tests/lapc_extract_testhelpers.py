"""Helpers shared by the lapc_extract tests (imported absolutely, like the other packages)."""

from __future__ import annotations

import pymupdf

from lapc_extract.models import DrawingSet, PageText, Sheet, TextSpan, VectorPath

W, H = 792.0, 612.0

#: One drawing op: ("text", x, y, text, size[, rotate]) | ("rect", x0, y0, x1, y1[, width]) |
#: ("line", x0, y0, x1, y1)
Op = tuple


def draw_ops(page: pymupdf.Page, ops: list[Op]) -> None:
    """Apply simple drawing ops to a PyMuPDF page."""
    for op in ops:
        kind = op[0]
        if kind == "text":
            rotate = op[5] if len(op) > 5 else 0
            page.insert_text((op[1], op[2]), op[3], fontsize=op[4], fontname="helv", rotate=rotate)
        elif kind == "rect":
            width = op[5] if len(op) > 5 else 1.0
            page.draw_rect(pymupdf.Rect(op[1], op[2], op[3], op[4]), width=width)
        elif kind == "line":
            page.draw_line((op[1], op[2]), (op[3], op[4]))
        else:  # pragma: no cover - test authoring error
            raise ValueError(kind)


def title_block_ops(number: str, title: str, w: float = W, h: float = H) -> list[Op]:
    """Title block in the bottom-right 30 % x 20 % region."""
    x0, y0 = w * 0.7 + 8, h * 0.8 + 8
    return [
        ("rect", x0, y0, w - 8, h - 8),
        ("text", x0 + 10, y0 + 18, "605 S IRVING BLVD, LOS ANGELES, CA 90005", 7),
        ("text", x0 + 10, y0 + 30, 'ZONE: R1-1   SCALE: 1/8" = 1\'-0"', 7),
        ("text", x0 + 10, y0 + 56, title, 11),
        ("text", x0 + 10, y0 + 80, f"SHEET NO. {number}", 9),
    ]


def make_sheet(
    spans: list[tuple[str, list[float], float]],
    *,
    kind: str = "other",
    page_index: int = 0,
    width: float = W,
    height: float = H,
    paths: list[VectorPath] | None = None,
    sheet_number: str | None = None,
    title: str | None = None,
    title_block_bbox: list[float] | None = None,
) -> Sheet:
    """A Sheet straight from (text, bbox, size) tuples - no PDF needed."""
    text_spans = [TextSpan(text=t, bbox=b, size=s) for t, b, s in spans]
    return Sheet(
        page_index=page_index,
        width=width,
        height=height,
        coord_space="pdf_points",
        text=PageText(spans=text_spans, full_text="\n".join(s.text for s in text_spans)),
        paths=paths or [],
        kind=kind,  # type: ignore[arg-type]
        sheet_number=sheet_number,
        title=title,
        title_block_bbox=title_block_bbox,
    )


def make_ds(sheets: list[Sheet], path: str = "memory.pdf") -> DrawingSet:
    """Wrap sheets into a DrawingSet (sha256 is a placeholder)."""
    return DrawingSet(
        format="pdf", path=path, page_count=len(sheets), sheets=sheets, sha256="0" * 64
    )
