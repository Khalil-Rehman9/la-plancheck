"""Dimension parser: every accepted form from the contract, and rejections that must never guess."""

from __future__ import annotations

import pytest

from lapc_extract import DimensionParseError, ParsedDimension, find_dimensions, parse_dimension

ACCEPT: list[tuple[str, float, str, str]] = [
    ("25'-6\"", 25.5, "ft_in", "length"),
    ("25' 6\"", 25.5, "ft_in", "length"),
    ("25'-6 1/2\"", 25.5417, "ft_in", "length"),
    ("25'6\"", 25.5, "ft_in", "length"),
    ("25.5'", 25.5, "ft", "length"),
    ("25 FT", 25.0, "ft", "length"),
    ("25 ft.", 25.0, "ft", "length"),
    ("25 FEET", 25.0, "ft", "length"),
    ('6"', 0.5, "in", "length"),
    ("6 IN", 0.5, "in", "length"),
    ("7620 mm", 25.0, "mm", "length"),
    ("10,516 MM", 34.5013, "mm", "length"),
    ("7.62 m", 25.0, "m", "length"),
    ("1,250 SF", 1250.0, "sqft", "area"),
    ("1250 SQ. FT.", 1250.0, "sqft", "area"),
    ("1,250 SQFT", 1250.0, "sqft", "area"),
    ("3,900 S.F.", 3900.0, "sqft", "area"),
    ("116 m²", 1248.6136, "sqm", "area"),
    ("116 SQ M", 1248.6136, "sqm", "area"),
    ("116 SQM", 1248.6136, "sqm", "area"),
    ("25′-6″", 25.5, "ft_in", "length"),
    ("25′", 25.0, "ft", "length"),
    ("±25'-0\"", 25.0, "ft_in", "length"),
    ("+/- 25'-0\"", 25.0, "ft_in", "length"),
    ("25'-0\" TYP.", 25.0, "ft_in", "length"),
    ("25'-0\" V.I.F.", 25.0, "ft_in", "length"),
    ("5'-0\" CLR.", 5.0, "ft_in", "length"),
    ("5'-0\" MIN.", 5.0, "ft_in", "length"),
    ("33'-0\" MAX.", 33.0, "ft_in", "length"),
    ("25'-0\" ±", 25.0, "ft_in", "length"),
    ("0'-6\"", 0.5, "ft_in", "length"),
    ("10'-11 3/4\"", 10.9792, "ft_in", "length"),
    ("  20'-0\"  ", 20.0, "ft_in", "length"),
    ("34'-6\" typ.", 34.5, "ft_in", "length"),
]


@pytest.mark.parametrize(("text", "value", "unit_in", "kind"), ACCEPT)
def test_parse_accepts_contract_forms(text: str, value: float, unit_in: str, kind: str) -> None:
    parsed = parse_dimension(text)
    assert isinstance(parsed, ParsedDimension)
    assert parsed.value_ft == pytest.approx(value, abs=1e-3)
    assert parsed.unit_in == unit_in
    assert parsed.kind == kind
    assert parsed.raw == text


REJECT: list[str] = [
    "1?'-0\"",  # partly illegible: never read as 10 ft
    "?'-6\"",
    "",
    "   ",
    "abc",
    "25",  # bare number: unit unknown
    "25'-13\"",  # inches out of range
    "SEE ELEVATIONS",
    "A1",
    "25 x 30",
    '1/8" = 1\'-0"',
    "-5'",
    "12 pt",
    "3 CARS",
    "25 FTX",
    "R1-1",
]


@pytest.mark.parametrize("text", REJECT)
def test_parse_rejects_without_guessing(text: str) -> None:
    with pytest.raises(DimensionParseError):
        parse_dimension(text)


def test_parse_rejects_non_string() -> None:
    with pytest.raises(DimensionParseError):
        parse_dimension(None)  # type: ignore[arg-type]


def test_find_dimensions_scans_mixed_text() -> None:
    text = (
        "20'-0\" F.Y.  5'-0\" S.Y. and 1?'-0\" R.Y. LOT AREA: 39,005 SF T.O. ROOF 34'-6\" 10,516 MM"
    )
    hits = find_dimensions(text)
    tokens = [text[a:b] for (a, b), _ in hits]
    assert tokens == ["20'-0\"", "5'-0\"", "39,005 SF", "34'-6\"", "10,516 MM"]
    kinds = [p.kind for _, p in hits]
    assert kinds == ["length", "length", "area", "length", "length"]


def test_find_dimensions_skips_illegible_tail() -> None:
    """The ``0"`` tail of ``1?'-0"`` must not surface as a 0.5 in dimension."""
    assert find_dimensions("1?'-0\" R.Y.") == []


def test_find_dimensions_handles_decimal_feet_then_inches() -> None:
    text = "7.62 m 25.5' 33 FT 116 SQ M"
    values = [(round(p.value_ft, 2), p.kind) for _, p in find_dimensions(text)]
    assert values == [(25.0, "length"), (25.5, "length"), (33.0, "length"), (1248.61, "area")]


def test_find_dimensions_ignores_plain_numbers() -> None:
    assert find_dimensions("STORIES: 2  UNITS: 1  PARKING: 2 COVERED") == []


def test_find_dimensions_spans_are_exact() -> None:
    text = "FIRST FLOOR 3,900 SF"
    [((start, end), parsed)] = find_dimensions(text)
    assert text[start:end] == "3,900 SF"
    assert parsed.value_ft == 3900.0
