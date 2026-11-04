"""PDF ingestion on PDFs built in-test with PyMuPDF."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lapc_extract import ExtractionError, UnsupportedFormat, ingest, ingest_pdf
from lapc_extract.ingest_pdf import NO_TEXT_LAYER


def test_spans_paths_and_page_size(make_pdf) -> None:
    path = make_pdf(
        [
            [
                ("text", 72, 72, "LOT AREA: 39,005 SF", 10),
                ("rect", 50, 50, 700, 500, 1.5),
                ("line", 10, 10, 100, 100),
            ]
        ]
    )
    ds = ingest_pdf(path)
    assert ds.format == "pdf" and ds.page_count == 1 and ds.path == str(path)
    sheet = ds.sheets[0]
    assert (sheet.width, sheet.height) == (792.0, 612.0)
    assert sheet.coord_space == "pdf_points"
    [span] = sheet.text.spans
    assert span.text == "LOT AREA: 39,005 SF"
    assert span.size == 10.0 and span.font == "Helvetica"
    assert span.bbox[0] == pytest.approx(72.0) and span.bbox[3] > span.bbox[1]
    assert "LOT AREA" in sheet.text.full_text
    kinds = sorted(p.kind for p in sheet.paths)
    assert kinds == ["line", "rect"]
    rect = next(p for p in sheet.paths if p.kind == "rect")
    assert rect.closed and rect.points[0] == [50.0, 50.0] and rect.points[2] == [700.0, 500.0]
    assert rect.width == 1.5
    line = next(p for p in sheet.paths if p.kind == "line")
    assert not line.closed and line.points == [[10.0, 10.0], [100.0, 100.0]]


def test_sha256_matches_file(make_pdf) -> None:
    path = make_pdf([[("text", 72, 72, "A", 10)]])
    ds = ingest_pdf(path)
    assert ds.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_no_text_layer_warning(make_pdf) -> None:
    path = make_pdf([[("text", 72, 72, "COVER", 10)], [("rect", 20, 20, 200, 200)]])
    ds = ingest_pdf(path)
    assert ds.page_count == 2
    assert ds.sheets[1].text.spans == []
    assert ds.warnings == [NO_TEXT_LAYER.format(n=2)]
    assert "no text layer" in ds.warnings[0] and "vision backend" in ds.warnings[0]


def test_ingest_dispatches_and_rejects_dwg(make_pdf, tmp_path: Path) -> None:
    pdf = make_pdf([[("text", 72, 72, "A", 10)]])
    assert ingest(pdf).format == "pdf"
    dwg = tmp_path / "plan.dwg"
    dwg.write_bytes(b"AC1027")
    with pytest.raises(UnsupportedFormat, match="DXF"):
        ingest(dwg)
    other = tmp_path / "plan.ifc"
    other.write_text("ISO-10303-21;")
    with pytest.raises(UnsupportedFormat):
        ingest(other)


def test_missing_and_corrupt_files_raise_extraction_error(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError):
        ingest_pdf(tmp_path / "nope.pdf")
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 garbage")
    with pytest.raises(ExtractionError):
        ingest_pdf(bad)


def test_polyline_from_consecutive_lines(make_pdf) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=792, height=612)
    # a non-rectangular closed shape (PyMuPDF reports axis-aligned 4-point loops as rects)
    page.draw_polyline([(10, 10), (100, 10), (120, 45), (100, 80), (10, 80)], closePath=True)
    path = make_pdf([[]])  # placeholder path from the fixture's tmp dir
    doc.save(str(path))
    ds = ingest_pdf(path)
    [poly] = ds.sheets[0].paths
    assert poly.kind == "polyline" and poly.closed and len(poly.points) >= 5
