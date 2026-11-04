"""Sheet-number / title heuristics, the confidence ladder and the backend override."""

from __future__ import annotations

import pytest
from lapc_extract_testhelpers import H, W, make_ds, make_sheet

from lapc_extract import SheetClassification, classify_sheets
from lapc_extract.classify import (
    heuristic_classification,
    kind_from_number,
    kind_from_text,
    parse_sheet_number,
)
from lapc_extract.models import VisionFactCandidate


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A-0", ("A", "0", "A-0")),
        ("A0.0", ("A", "0.0", "A0.0")),
        ("A1.0", ("A", "1.0", "A1.0")),
        ("A-101", ("A", "101", "A-101")),
        ("SP-1", ("SP", "1", "SP-1")),
        ("C-1", ("C", "1", "C-1")),
        ("T-1", ("T", "1", "T-1")),
        ("G-001", ("G", "001", "G-001")),
        ("L-1", ("L", "1", "L-1")),
        ("E-1", ("E", "1", "E-1")),
        ("SHEET NO. A-3", ("A", "3", "A-3")),
        ("Sheet No: a2.1", ("A", "2.1", "A2.1")),
        ("R1-1", None),  # zone string, not a sheet
        ("RD1.5-1-O", None),
        ("SITE PLAN", None),
        ("A-1 SITE PLAN", None),  # sheet-index row, not a bare number
        ("12", None),
    ],
)
def test_parse_sheet_number(text: str, expected: tuple[str, str, str] | None) -> None:
    assert parse_sheet_number(text) == expected


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("SITE PLAN", "site_plan"),
        ("PLOT PLAN", "site_plan"),
        ("FIRST FLOOR PLAN", "floor_plan"),
        ("FLOOR PLANS", "floor_plan"),
        ("EXTERIOR ELEVATIONS", "elevation"),
        ("North Elevation", "elevation"),
        ("BUILDING SECTION", "section"),
        ("COVER SHEET", "title"),
        ("TITLE SHEET / PROJECT DATA", "title"),
        ("GENERAL NOTES", "title"),
        ("SHEET INDEX", "title"),
        ("AREA TABLE", "area_table"),
        ("FLOOR AREA CALCULATIONS", "area_table"),
        ("ADU FLOOR PLAN & ELEVATIONS", "floor_plan"),
        ("ROOF FRAMING", None),
    ],
)
def test_kind_from_text(text: str, kind: str | None) -> None:
    assert kind_from_text(text) == kind


@pytest.mark.parametrize(
    ("family", "number", "kind"),
    [
        ("SP", "1", "site_plan"),
        ("C", "2", "site_plan"),
        ("T", "1", "title"),
        ("G", "001", "title"),
        ("A", "0", "title"),
        ("A", "0.1", "title"),
        ("A", "2", None),
        ("L", "1", None),
    ],
)
def test_kind_from_number(family: str, number: str, kind: str | None) -> None:
    assert kind_from_number(family, number) == kind


def _block(number: str, title: str) -> list[tuple[str, list[float], float]]:
    x0, y0 = W * 0.7 + 20, H * 0.8 + 20
    return [
        (title, [x0, y0 + 40, x0 + 120, y0 + 52], 11.0),
        (f"SHEET NO. {number}", [x0, y0 + 70, x0 + 80, y0 + 80], 9.0),
    ]


def test_ladder_number_and_keyword_in_title_block() -> None:
    sheet = make_sheet(_block("A-1", "SITE PLAN"))
    result, bbox = heuristic_classification(sheet)
    assert result == SheetClassification(
        kind="site_plan", confidence=0.98, title="SITE PLAN", sheet_number="A-1"
    )
    assert bbox is not None and bbox[0] >= W * 0.7


def test_ladder_number_and_keyword_whole_page() -> None:
    sheet = make_sheet(
        [("ELEVATIONS", [100, 100, 200, 112], 12.0), ("A-3", [100, 130, 130, 140], 9.0)]
    )
    result, bbox = heuristic_classification(sheet)
    assert (result.kind, result.confidence, result.sheet_number) == ("elevation", 0.95, "A-3")
    assert bbox is None


def test_ladder_keyword_only() -> None:
    sheet = make_sheet([("FLOOR PLANS", [100, 100, 200, 112], 12.0)])
    result, _ = heuristic_classification(sheet)
    assert (result.kind, result.confidence, result.sheet_number) == ("floor_plan", 0.7, None)


def test_ladder_keyword_disagrees_with_number_family() -> None:
    sheet = make_sheet(_block("SP-1", "ELEVATIONS"))
    result, _ = heuristic_classification(sheet)
    assert (result.kind, result.confidence) == ("elevation", 0.7)


def test_ladder_number_family_only() -> None:
    sheet = make_sheet([("SP-1", [700, 560, 730, 570], 9.0)])
    result, _ = heuristic_classification(sheet)
    assert (result.kind, result.confidence, result.sheet_number) == ("site_plan", 0.5, "SP-1")
    sheet = make_sheet([("A-2", [700, 560, 730, 570], 9.0)])
    result, _ = heuristic_classification(sheet)
    assert (result.kind, result.confidence) == ("other", 0.5)


def test_ladder_nothing() -> None:
    sheet = make_sheet([("ROOF FRAMING NOTES", [100, 100, 200, 112], 10.0)])
    result, _ = heuristic_classification(sheet)
    assert result == SheetClassification(kind="other", confidence=0.2)


def test_title_block_preferred_over_sheet_index() -> None:
    spans = [
        ("A-1   SITE PLAN", [430, 80, 560, 90], 9.0),
        ("A-3   ELEVATIONS", [430, 110, 560, 120], 9.0),
    ] + _block("A-0", "COVER SHEET")
    result, _ = heuristic_classification(make_sheet(spans))
    assert (result.kind, result.sheet_number, result.title) == ("title", "A-0", "COVER SHEET")


def test_keyword_outside_populated_title_block_is_keyword_tier() -> None:
    x0, y0 = W * 0.7 + 20, H * 0.8 + 20
    spans = [
        ("ADU FLOOR AREA: 700 SF", [60, 300, 200, 310], 9.0),
        ("SHEET NO. A-5", [x0, y0 + 70, x0 + 80, y0 + 80], 9.0),
    ]
    result, _ = heuristic_classification(make_sheet(spans))
    assert result.confidence == 0.7 and result.sheet_number == "A-5"


class _FakeBackend:
    name = "fake"
    model = "fake-1"

    def __init__(self, classification: SheetClassification) -> None:
        self.classification = classification
        self.calls: list[int] = []

    def classify(self, sheet, png: bytes) -> SheetClassification:
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        self.calls.append(sheet.page_index)
        return self.classification

    def read_facts(self, sheet, png: bytes, wanted: list[str]) -> list[VisionFactCandidate]:
        return []

    def usage(self) -> dict[str, int | float]:
        return {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cost_usd": 0.0}


def test_backend_consulted_only_below_0_7_and_overrides(make_pdf) -> None:
    from lapc_extract import ingest

    path = make_pdf(
        [
            [("text", 100, 100, "ROOF FRAMING NOTES", 10)],
            [("text", 100, 100, "FLOOR PLANS", 12), ("text", 100, 130, "A-2", 9)],
        ]
    )
    ds = ingest(path)
    backend = _FakeBackend(
        SheetClassification(kind="section", confidence=0.8, title="SECTION", sheet_number="A-9")
    )
    classify_sheets(ds, backend)
    assert backend.calls == [0]  # page 2 is at 0.95 and never consulted
    s0, s1 = ds.sheets
    assert (
        s0.kind,
        s0.classification_confidence,
        s0.classification_method,
        s0.title,
        s0.sheet_number,
    ) == ("section", 0.8, "vision", "SECTION", "A-9")
    assert (s1.kind, s1.classification_method) == ("floor_plan", "heuristic")


def test_backend_with_lower_confidence_does_not_override(make_pdf) -> None:
    from lapc_extract import ingest

    path = make_pdf([[("text", 100, 100, "SP-1", 9)]])
    ds = ingest(path)
    backend = _FakeBackend(SheetClassification(kind="elevation", confidence=0.4))
    classify_sheets(ds, backend)
    assert backend.calls == [0]
    assert (ds.sheets[0].kind, ds.sheets[0].classification_method) == ("site_plan", "heuristic")


def test_classify_sheets_without_backend_sets_fields() -> None:
    ds = make_ds([make_sheet(_block("A-1", "SITE PLAN")), make_sheet([], page_index=1)])
    classify_sheets(ds)
    assert [s.kind for s in ds.sheets] == ["site_plan", "other"]
    assert ds.sheets[0].title_block_bbox is not None and ds.sheets[1].title_block_bbox is None
