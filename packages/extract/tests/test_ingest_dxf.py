"""DXF ingestion on documents built in-test with ezdxf."""

from __future__ import annotations

from pathlib import Path

import ezdxf
import pytest

from lapc_extract import ExtractionError, ingest, ingest_dxf
from lapc_extract.ingest_dxf import RASTER_WIDTH_PX


def _doc_with_layouts(path: Path) -> None:
    doc = ezdxf.new("R2010")
    a1 = doc.layouts.new("A-1")
    a1.add_lwpolyline([(0, 0), (800, 0), (800, 600), (0, 600)], close=True)  # page border
    a1.add_text("LOT AREA: 39,005 SF", dxfattribs={"height": 10, "insert": (20, 560)})
    a1.add_mtext("SITE\\PPLAN", dxfattribs={"char_height": 8, "insert": (600, 60)})
    a1.add_line((100, 100), (700, 100))
    a1.add_circle((400, 300), 20)
    a1.add_polyline2d([(100, 150), (200, 250), (300, 150)])
    dim = a1.add_linear_dim(base=(0, -20), p1=(100, 100), p2=(700, 100), text="20'-0\"")
    dim.render()
    a2 = doc.layouts.new("A-2")
    a2.add_text("FLOOR PLANS", dxfattribs={"height": 12, "insert": (10, 10)})
    a2.add_line((0, 0), (800, 600))
    doc.saveas(str(path))


def test_ezdxf_header_has_leading_spaces(tmp_path: Path) -> None:
    """ezdxf writes group codes right-aligned (``  0\\nSECTION``); the reader must cope."""
    path = tmp_path / "a.dxf"
    _doc_with_layouts(path)
    assert path.read_text()[:11] == "  0\nSECTION"
    assert ingest(path).format == "dxf"


def test_one_sheet_per_paperspace_layout(tmp_path: Path) -> None:
    path = tmp_path / "set.dxf"
    _doc_with_layouts(path)
    ds = ingest_dxf(path)
    assert ds.format == "dxf" and ds.page_count == 2 and len(ds.sheets) == 2
    s0, s1 = ds.sheets
    assert s0.coord_space == "raster_px" and s1.coord_space == "raster_px"
    assert s0.width == RASTER_WIDTH_PX == 1600.0
    assert s0.height == pytest.approx(1600.0 * 620 / 800, rel=0.05)  # extents incl. the dimension
    texts = {span.text for span in s0.text.spans}
    assert "LOT AREA: 39,005 SF" in texts
    assert "SITE PLAN" in texts  # MTEXT paragraph break flattened to a space
    assert "20'-0\"" in texts  # DIMENSION text override
    kinds = sorted(p.kind for p in s0.paths)
    assert kinds.count("polyline") >= 2 and "line" in kinds and "curve" in kinds
    border = next(p for p in s0.paths if p.kind == "polyline" and p.closed)
    assert len(border.points) == 4
    assert s1.text.spans[0].text == "FLOOR PLANS"


def test_y_axis_is_flipped_to_top_left_origin(tmp_path: Path) -> None:
    path = tmp_path / "flip.dxf"
    doc = ezdxf.new("R2010")
    lay = doc.layouts.new("L")
    lay.add_lwpolyline([(0, 0), (800, 0), (800, 600), (0, 600)], close=True)
    lay.add_text("TOP", dxfattribs={"height": 10, "insert": (10, 580)})
    lay.add_text("BOTTOM", dxfattribs={"height": 10, "insert": (10, 10)})
    doc.saveas(str(path))
    ds = ingest_dxf(path)
    spans = {s.text: s for s in ds.sheets[0].text.spans}
    assert spans["TOP"].bbox[1] < spans["BOTTOM"].bbox[1]
    assert spans["TOP"].bbox[1] >= 0
    assert spans["TOP"].size == pytest.approx(10 * 1600 / 800)


def test_modelspace_fallback_when_no_paperspace_entities(tmp_path: Path) -> None:
    path = tmp_path / "model.dxf"
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("ELEVATIONS", dxfattribs={"height": 5, "insert": (0, 0)})
    msp.add_line((0, 0), (100, 50))
    doc.saveas(str(path))
    ds = ingest_dxf(path)
    assert ds.page_count == 1
    assert ds.sheets[0].text.spans[0].text == "ELEVATIONS"
    assert ds.warnings == []


def test_layout_without_text_warns(tmp_path: Path) -> None:
    path = tmp_path / "lines.dxf"
    doc = ezdxf.new("R2010")
    lay = doc.layouts.new("X")
    lay.add_line((0, 0), (100, 50))
    doc.saveas(str(path))
    ds = ingest_dxf(path)
    assert ds.warnings and "no text entities" in ds.warnings[0]


def test_missing_or_corrupt_dxf(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError):
        ingest_dxf(tmp_path / "missing.dxf")
    bad = tmp_path / "bad.dxf"
    bad.write_text("not a dxf")
    with pytest.raises(ExtractionError):
        ingest_dxf(bad)
