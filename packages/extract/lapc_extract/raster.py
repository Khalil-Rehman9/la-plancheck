"""Sheet rasterisation to PNG.

PDF sheets are rendered by PyMuPDF (``page.get_pixmap``); DXF sheets, which only exist as paths
and spans in the 1600 px wide ``raster_px`` space, are drawn with Pillow (no matplotlib, no
OpenCV). At the default ``dpi=72`` one output pixel equals one unit of the sheet's coordinate
space (one PDF point, or one ``raster_px``), so bounding boxes a vision backend reports on the
image map straight onto :class:`~lapc_rules.SheetRef.bbox` without rescaling.
"""

from __future__ import annotations

import io
import math

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from .models import DrawingSet, ExtractionError, Sheet

MIN_FONT_PX = 6


def _scale(width: float, dpi: int, max_width_px: int | None) -> float:
    scale = dpi / 72.0
    if max_width_px is not None and width * scale > max_width_px:
        scale = max_width_px / width
    return scale


def _render_pdf(ds: DrawingSet, page_index: int, dpi: int, max_width_px: int | None) -> bytes:
    try:
        doc = pymupdf.open(ds.path)
    except Exception as exc:
        raise ExtractionError(f"cannot open PDF {ds.path}: {exc}") from exc
    try:
        page = doc[page_index]
        zoom = _scale(page.rect.width, dpi, max_width_px)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


_FONT_CACHE: dict[int, ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _font(size_px: float) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(MIN_FONT_PX, int(round(size_px)))
    font = _FONT_CACHE.get(size)
    if font is None:
        font = ImageFont.load_default(size=size)
        _FONT_CACHE[size] = font
    return font


def render_dxf_sheet(sheet: Sheet, dpi: int = 72, max_width_px: int | None = None) -> Image.Image:
    """Draw a DXF-derived sheet (paths + spans in ``raster_px``) into a Pillow image."""
    scale = _scale(sheet.width, dpi, max_width_px)
    size = (max(1, math.ceil(sheet.width * scale)), max(1, math.ceil(sheet.height * scale)))
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for path in sheet.paths:
        points = [(x * scale, y * scale) for x, y in path.points]
        if len(points) < 2:
            continue
        width = max(1, int(round(path.width * scale)) or 1)
        if path.closed and len(points) >= 3:
            draw.polygon(points, outline="black", width=width)
        else:
            draw.line(points, fill="black", width=width)
    for span in sheet.text.spans:
        x0, y0 = span.bbox[0] * scale, span.bbox[1] * scale
        draw.text((x0, y0), span.text, fill="black", font=_font(span.size * scale))
    return image


def render_sheet_png(
    ds: DrawingSet, page_index: int, *, dpi: int = 72, max_width_px: int | None = None
) -> bytes:
    """Render sheet ``page_index`` of ``ds`` to PNG bytes (PyMuPDF for PDF, Pillow for DXF)."""
    if not 0 <= page_index < len(ds.sheets):
        raise ExtractionError(f"page_index {page_index} out of range (0..{len(ds.sheets) - 1})")
    if ds.format == "pdf":
        return _render_pdf(ds, page_index, dpi, max_width_px)
    image = render_dxf_sheet(ds.sheets[page_index], dpi=dpi, max_width_px=max_width_px)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


__all__ = ["render_dxf_sheet", "render_sheet_png"]
