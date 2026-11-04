"""Sheet rasters decode with Pillow for both PDF and DXF sets."""

from __future__ import annotations

import io
from pathlib import Path

import ezdxf
import pytest
from lapc_extract_testhelpers import title_block_ops
from PIL import Image

from lapc_extract import ExtractionError, ingest, render_sheet_png


def test_pdf_raster_default_dpi_is_one_pixel_per_point(make_pdf) -> None:
    path = make_pdf([title_block_ops("A-1", "SITE PLAN") + [("rect", 80, 60, 640, 540, 1.5)]])
    ds = ingest(path)
    png = render_sheet_png(ds, 0)
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG" and image.size == (792, 612)
    # the property-line rectangle is drawn: a dark pixel sits on its left edge
    assert sum(image.convert("L").getpixel((80, y)) < 128 for y in range(60, 540)) > 400


def test_pdf_raster_dpi_and_max_width(make_pdf) -> None:
    path = make_pdf([[("text", 60, 60, "A", 10)]])
    ds = ingest(path)
    big = Image.open(io.BytesIO(render_sheet_png(ds, 0, dpi=144)))
    assert big.size == (1584, 1224)
    thumb = Image.open(io.BytesIO(render_sheet_png(ds, 0, dpi=144, max_width_px=240)))
    assert thumb.size[0] == 240 and abs(thumb.size[1] - 240 * 612 / 792) <= 1


def test_dxf_raster_draws_paths_and_text(tmp_path: Path) -> None:
    path = tmp_path / "s.dxf"
    doc = ezdxf.new("R2010")
    lay = doc.layouts.new("A-1")
    lay.add_lwpolyline([(0, 0), (800, 0), (800, 600), (0, 600)], close=True)
    lay.add_line((0, 300), (800, 300))
    lay.add_circle((400, 300), 50)
    lay.add_text("SITE PLAN", dxfattribs={"height": 20, "insert": (100, 500)})
    doc.saveas(str(path))
    ds = ingest(path)
    png = render_sheet_png(ds, 0)
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG" and image.size == (1600, 1200)
    grey = image.convert("L")
    assert grey.getpixel((800, 600)) < 128  # the horizontal line through the middle
    assert sum(grey.getpixel((x, 600)) < 128 for x in range(0, 1600)) > 1500
    assert grey.getpixel((10, 10)) > 200  # background stays white
    small = Image.open(io.BytesIO(render_sheet_png(ds, 0, max_width_px=400)))
    assert small.size == (400, 300)


def test_out_of_range_page(make_pdf) -> None:
    ds = ingest(make_pdf([[("text", 60, 60, "A", 10)]]))
    with pytest.raises(ExtractionError):
        render_sheet_png(ds, 3)
