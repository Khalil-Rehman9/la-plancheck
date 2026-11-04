"""PDF ingestion with PyMuPDF.

Each page becomes a :class:`~lapc_extract.models.Sheet` in ``pdf_points`` (origin top-left, the
PyMuPDF convention): text spans from ``page.get_text("dict")`` (text, bbox, size, font) and line
work from ``page.get_drawings()`` (rects, lines, polylines, curves). A page without a text layer
(a scanned sheet) adds ``"page N has no text layer; scanned sets need the vision backend"`` to
``DrawingSet.warnings``; OCR is out of scope.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf

from .models import DrawingSet, ExtractionError, PageText, Sheet, TextSpan, VectorPath

NO_TEXT_LAYER = "page {n} has no text layer; scanned sets need the vision backend"


def file_sha256(path: str | Path) -> str:
    """Hex SHA-256 of the file at ``path``."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _point(value: object) -> list[float]:
    return [round(float(value[0]), 3), round(float(value[1]), 3)]  # type: ignore[index]


def _rect(value: object) -> list[float]:
    rect = pymupdf.Rect(value)
    return [round(rect.x0, 3), round(rect.y0, 3), round(rect.x1, 3), round(rect.y1, 3)]


def page_spans(page: pymupdf.Page) -> PageText:
    """Extract positioned spans and the plain text of ``page``."""
    spans: list[TextSpan] = []
    data = page.get_text("dict")
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if not text.strip():
                    continue
                spans.append(
                    TextSpan(
                        text=text,
                        bbox=_rect(span["bbox"]),
                        size=round(float(span.get("size", 0.0)), 3),
                        font=span.get("font") or None,
                    )
                )
    return PageText(spans=spans, full_text=page.get_text("text"))


def _flush_lines(
    points: list[list[float]], width: float, close_path: bool, out: list[VectorPath]
) -> None:
    """Append the pending run of connected line segments as a line or polyline."""
    if len(points) < 2:
        return
    closed = close_path or (len(points) >= 4 and points[0] == points[-1])
    out.append(
        VectorPath(
            kind="line" if len(points) == 2 else "polyline",
            points=points,
            width=width,
            closed=closed,
        )
    )


def page_paths(page: pymupdf.Page) -> list[VectorPath]:
    """Convert ``page.get_drawings()`` into :class:`VectorPath` primitives."""
    paths: list[VectorPath] = []
    for drawing in page.get_drawings():
        width = float(drawing.get("width") or 0.0)
        close_path = bool(drawing.get("closePath"))
        line_points: list[list[float]] = []
        for item in drawing.get("items", []):
            op = item[0]
            if op == "l":
                start, end = _point(item[1]), _point(item[2])
                if line_points and line_points[-1] == start:
                    line_points.append(end)
                else:
                    _flush_lines(line_points, width, close_path, paths)
                    line_points = [start, end]
                continue
            _flush_lines(line_points, width, close_path, paths)
            line_points = []
            if op == "re":
                x0, y0, x1, y1 = _rect(item[1])
                paths.append(
                    VectorPath(
                        kind="rect",
                        points=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                        width=width,
                        closed=True,
                    )
                )
            elif op == "qu":
                quad = pymupdf.Quad(item[1])
                paths.append(
                    VectorPath(
                        kind="polyline",
                        points=[_point(quad.ul), _point(quad.ur), _point(quad.lr), _point(quad.ll)],
                        width=width,
                        closed=True,
                    )
                )
            elif op == "c":
                paths.append(
                    VectorPath(
                        kind="curve",
                        points=[_point(p) for p in item[1:5]],
                        width=width,
                        closed=False,
                    )
                )
        _flush_lines(line_points, width, close_path, paths)
    return paths


def ingest_pdf(path: str | Path) -> DrawingSet:
    """Read ``path`` with PyMuPDF and return a :class:`DrawingSet` (one sheet per page)."""
    path = Path(path)
    if not path.is_file():
        raise ExtractionError(f"file not found: {path}")
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # PyMuPDF raises several concrete types for corrupt input
        raise ExtractionError(f"cannot open PDF {path.name}: {exc}") from exc
    sheets: list[Sheet] = []
    warnings: list[str] = []
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ExtractionError(f"PDF {path.name} is password protected")
        for index, page in enumerate(doc):
            text = page_spans(page)
            if not text.spans:
                warnings.append(NO_TEXT_LAYER.format(n=index + 1))
            rect = page.rect
            sheets.append(
                Sheet(
                    page_index=index,
                    width=round(rect.width, 3),
                    height=round(rect.height, 3),
                    coord_space="pdf_points",
                    text=text,
                    paths=page_paths(page),
                )
            )
    finally:
        doc.close()
    if not sheets:
        raise ExtractionError(f"PDF {path.name} has no pages")
    return DrawingSet(
        format="pdf",
        path=str(path),
        page_count=len(sheets),
        sheets=sheets,
        sha256=file_sha256(path),
        warnings=warnings,
    )


__all__ = ["NO_TEXT_LAYER", "file_sha256", "ingest_pdf", "page_paths", "page_spans"]
