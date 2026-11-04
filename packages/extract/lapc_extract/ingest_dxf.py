"""DXF ingestion with ezdxf.

Text comes from ``TEXT`` / ``MTEXT`` / ``DIMENSION`` entities, line work from ``LINE`` /
``LWPOLYLINE`` / ``POLYLINE`` / ``CIRCLE``. One sheet is produced per paperspace layout that holds
entities; when no paperspace layout has any, the modelspace is the single sheet. Drawing units are
mapped to a ``raster_px`` space **1600 px wide** with the y axis flipped so the origin is top-left
(the same convention as PDF points), which lets the rest of the pipeline treat PDF and DXF sheets
identically. Text bounding boxes are estimated from the insertion point, text height and a 0.6
em average glyph advance (DXF has no measured glyph boxes).

``.dwg`` is a proprietary binary format: callers convert it to DXF first (``ingest`` raises
:class:`UnsupportedFormat`).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.layouts import Layout

from .ingest_pdf import file_sha256
from .models import DrawingSet, ExtractionError, PageText, Sheet, TextSpan, VectorPath

RASTER_WIDTH_PX = 1600.0
GLYPH_ADVANCE_EM = 0.6
CIRCLE_SEGMENTS = 32

_TEXT_TYPES = frozenset({"TEXT", "MTEXT", "DIMENSION"})
_PATH_TYPES = frozenset({"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE"})


class _RawText:
    __slots__ = ("height", "text", "x", "y")

    def __init__(self, text: str, x: float, y: float, height: float) -> None:
        self.text, self.x, self.y, self.height = text, x, y, height


class _RawPath:
    __slots__ = ("closed", "kind", "points", "width")

    def __init__(
        self, kind: str, points: list[tuple[float, float]], width: float, closed: bool
    ) -> None:
        self.kind, self.points, self.width, self.closed = kind, points, width, closed


def _xy(value: Any) -> tuple[float, float]:
    return float(value[0]), float(value[1])


def _entity_text(entity: Any) -> _RawText | None:
    kind = entity.dxftype()
    if kind == "TEXT":
        text = entity.dxf.text
        x, y = _xy(entity.dxf.insert)
        height = float(entity.dxf.height or 1.0)
    elif kind == "MTEXT":
        text = entity.plain_text()
        x, y = _xy(entity.dxf.insert)
        height = float(entity.dxf.char_height or 1.0)
        # MTEXT inserts at the top-left by default; shift the anchor to the baseline like TEXT.
        y -= height * max(1, text.count("\n") + 1)
        text = text.replace("\n", " ")
    elif kind == "DIMENSION":
        override = (entity.dxf.text or "").strip()
        if override and override != "<>":
            text = override
        else:
            try:
                measurement = float(entity.get_measurement())
            except Exception:  # unsupported dimension sub-types have no scalar measurement
                return None
            text = f"{measurement:g}"
        anchor = entity.dxf.get("text_midpoint", None) or entity.dxf.get("defpoint", None)
        if anchor is None:
            return None
        x, y = _xy(anchor)
        try:
            height = float(entity.get_dim_style().dxf.dimtxt or 2.5)
        except Exception:  # no dimension style resolvable: use the DXF default text height
            height = 2.5
    else:
        return None
    text = " ".join(str(text).split())
    if not text:
        return None
    return _RawText(text, x, y, height)


def _entity_path(entity: Any) -> _RawPath | None:
    kind = entity.dxftype()
    width = float(entity.dxf.get("lineweight", 0) or 0) / 100.0  # lineweight is 1/100 mm
    if kind == "LINE":
        return _RawPath("line", [_xy(entity.dxf.start), _xy(entity.dxf.end)], width, False)
    if kind == "LWPOLYLINE":
        points = [_xy(p) for p in entity.get_points("xy")]
        return (
            _RawPath("polyline", points, width, bool(entity.closed)) if len(points) >= 2 else None
        )
    if kind == "POLYLINE":
        points = [_xy(v.dxf.location) for v in entity.vertices]
        return (
            _RawPath("polyline", points, width, bool(entity.is_closed))
            if len(points) >= 2
            else None
        )
    if kind == "CIRCLE":
        cx, cy = _xy(entity.dxf.center)
        radius = float(entity.dxf.radius)
        points = [
            (
                cx + radius * math.cos(2 * math.pi * i / CIRCLE_SEGMENTS),
                cy + radius * math.sin(2 * math.pi * i / CIRCLE_SEGMENTS),
            )
            for i in range(CIRCLE_SEGMENTS)
        ]
        return _RawPath("curve", points, width, True)
    return None


def _collect(layout: Layout) -> tuple[list[_RawText], list[_RawPath]]:
    texts: list[_RawText] = []
    paths: list[_RawPath] = []
    for entity in layout:
        kind = entity.dxftype()
        if kind in _TEXT_TYPES:
            raw = _entity_text(entity)
            if raw:
                texts.append(raw)
        elif kind in _PATH_TYPES:
            path = _entity_path(entity)
            if path:
                paths.append(path)
    return texts, paths


def _extents(texts: list[_RawText], paths: list[_RawPath]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for t in texts:
        xs += [t.x, t.x + GLYPH_ADVANCE_EM * t.height * len(t.text)]
        ys += [t.y, t.y + t.height]
    for p in paths:
        xs += [pt[0] for pt in p.points]
        ys += [pt[1] for pt in p.points]
    if not xs:
        return 0.0, 0.0, 1.0, 1.0
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    if max_x - min_x <= 0:
        max_x = min_x + 1.0
    if max_y - min_y <= 0:
        max_y = min_y + 1.0
    return min_x, min_y, max_x, max_y


def layout_to_sheet(layout: Layout, page_index: int) -> Sheet:
    """Map one ezdxf layout to a :class:`Sheet` in the 1600 px wide ``raster_px`` space."""
    texts, paths = _collect(layout)
    min_x, min_y, max_x, max_y = _extents(texts, paths)
    scale = RASTER_WIDTH_PX / (max_x - min_x)
    height_px = (max_y - min_y) * scale

    def tx(x: float) -> float:
        return round((x - min_x) * scale, 3)

    def ty(y: float) -> float:
        return round((max_y - y) * scale, 3)

    spans: list[TextSpan] = []
    for t in texts:
        size = t.height * scale
        x0, y1 = tx(t.x), ty(t.y)
        spans.append(
            TextSpan(
                text=t.text,
                bbox=[
                    x0,
                    round(y1 - size, 3),
                    round(x0 + GLYPH_ADVANCE_EM * size * len(t.text), 3),
                    y1,
                ],
                size=round(size, 3),
                font=None,
            )
        )
    spans.sort(key=lambda s: (round(s.bbox[1] / 4), s.bbox[0]))
    vector_paths = [
        VectorPath(
            kind=p.kind,  # type: ignore[arg-type]
            points=[[tx(x), ty(y)] for x, y in p.points],
            width=round(p.width * scale, 3),
            closed=p.closed,
        )
        for p in paths
    ]
    return Sheet(
        page_index=page_index,
        width=RASTER_WIDTH_PX,
        height=round(height_px, 3),
        coord_space="raster_px",
        text=PageText(spans=spans, full_text="\n".join(s.text for s in spans)),
        paths=vector_paths,
    )


def ingest_dxf(path: str | Path) -> DrawingSet:
    """Read ``path`` with ezdxf; one sheet per populated paperspace layout, else the modelspace."""
    path = Path(path)
    if not path.is_file():
        raise ExtractionError(f"file not found: {path}")
    try:
        doc = ezdxf.readfile(str(path))
    except (OSError, ezdxf.DXFError) as exc:
        raise ExtractionError(f"cannot open DXF {path.name}: {exc}") from exc
    layouts = [
        doc.layouts.get(name)
        for name in doc.layouts.names_in_taborder()
        if name != "Model" and len(doc.layouts.get(name)) > 0
    ]
    warnings: list[str] = []
    if not layouts:
        layouts = [doc.modelspace()]
    sheets = [layout_to_sheet(layout, index) for index, layout in enumerate(layouts)]
    for sheet in sheets:
        if not sheet.text.spans:
            warnings.append(
                f"page {sheet.page_index + 1} has no text entities; "
                "facts cannot be read from line work alone"
            )
    return DrawingSet(
        format="dxf",
        path=str(path),
        page_count=len(sheets),
        sheets=sheets,
        sha256=file_sha256(path),
        warnings=warnings,
    )


__all__ = ["GLYPH_ADVANCE_EM", "RASTER_WIDTH_PX", "ingest_dxf", "layout_to_sheet"]
