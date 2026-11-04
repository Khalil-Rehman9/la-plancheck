"""Deterministic sheet classification with an optional vision backend for low-confidence sheets.

Title-block first: the bottom-right 30 % x 20 % of the page is where LA architects put the sheet
number and title. Spans in that region are searched for a sheet number (``A-0``, ``A0.0``,
``A1.0``, ``A-101``, ``SP-1``, ``C-1``, ``T-1``, ``G-001``, ``L-1``, ``E-1`` ...) and for title
keywords; when the region has no text the whole page is searched instead.

Confidence ladder (``heuristic_classification``):

* **0.95** when the sheet number family and a title keyword agree (0.98 when both were read from
  the title block region; a keyword found elsewhere on a page whose title block has text but no
  keyword only reaches the 0.70 tier);
* **0.70** keyword only (or keyword and number disagree: the keyword wins);
* **0.50** sheet number only - the kind is inferred from the number family where that is
  unambiguous (``SP``/``C`` -> ``site_plan``, ``T``/``G``/``CS`` -> ``title``, ``A-0``/``A0.x`` ->
  ``title``), otherwise ``other``;
* **0.20** nothing recognised -> ``other``.

``classify_sheets`` consults the backend only for sheets below 0.7 and lets it override the kind
when it is more confident.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .models import DrawingSet, Sheet, SheetClassification, SheetKind, TextSpan

if TYPE_CHECKING:  # pragma: no cover
    from .backends.base import SheetUnderstanding

TITLE_BLOCK_X_FRACTION = 0.7
TITLE_BLOCK_Y_FRACTION = 0.8
BACKEND_CONSULT_BELOW = 0.7

#: Letter prefixes that denote drawing disciplines (zone strings such as ``R1-1`` are excluded).
SHEET_FAMILIES: frozenset[str] = frozenset(
    {
        "A",
        "AD",
        "AS",
        "C",
        "CS",
        "D",
        "E",
        "G",
        "GN",
        "L",
        "LS",
        "M",
        "P",
        "S",
        "SD",
        "SP",
        "T",
        "FP",
    }
)
FAMILY_KIND: dict[str, SheetKind] = {
    "SP": "site_plan",
    "C": "site_plan",
    "T": "title",
    "G": "title",
    "CS": "title",
    "GN": "title",
}

_SHEET_NUMBER = re.compile(
    r"^(?:SHEET\s*(?:NO\.?|NUMBER|#)?\s*:?\s*)?(?P<family>[A-Z]{1,2})\s*-?\s*(?P<number>\d{1,3}(?:\.\d{1,2})?)$",
    re.IGNORECASE,
)
_SHEET_NUMBER_LABELLED = re.compile(
    r"SHEET\s*(?:NO\.?|NUMBER|#)\s*:?\s*(?P<family>[A-Z]{1,2})\s*-?\s*(?P<number>\d{1,3}(?:\.\d{1,2})?)\b",
    re.IGNORECASE,
)

#: Ordered (kind, regex) table; the first match on a candidate text wins.
TITLE_KEYWORDS: tuple[tuple[SheetKind, re.Pattern[str]], ...] = (
    ("site_plan", re.compile(r"\b(?:SITE|PLOT)\s+PLAN\b")),
    ("floor_plan", re.compile(r"\bFLOOR\s+PLANS?\b")),
    ("elevation", re.compile(r"\bELEVATIONS?\b")),
    ("section", re.compile(r"\b(?:BUILDING\s+|WALL\s+|CROSS\s+)?SECTIONS?\b")),
    ("area_table", re.compile(r"\b(?:AREA\s+TABLE|AREA\s+CALC\w*|FLOOR\s+AREA)\b")),
    (
        "title",
        re.compile(
            r"\b(?:COVER(?:\s+SHEET)?|TITLE\s+SHEET|PROJECT\s+DATA|GENERAL\s+NOTES|SHEET\s+INDEX|INDEX)\b"
        ),
    ),
)


def title_block_region(sheet: Sheet) -> list[float]:
    """The bottom-right 30 % x 20 % rectangle of ``sheet`` ``[x0, y0, x1, y1]``."""
    return [
        sheet.width * TITLE_BLOCK_X_FRACTION,
        sheet.height * TITLE_BLOCK_Y_FRACTION,
        sheet.width,
        sheet.height,
    ]


def _center(bbox: list[float]) -> tuple[float, float]:
    return (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2


def title_block_spans(sheet: Sheet) -> list[TextSpan]:
    """Spans whose centre lies in the title-block region."""
    x0, y0, _x1, _y1 = title_block_region(sheet)
    out: list[TextSpan] = []
    for span in sheet.text.spans:
        cx, cy = _center(span.bbox)
        if cx >= x0 and cy >= y0:
            out.append(span)
    return out


def _union(spans: list[TextSpan]) -> list[float] | None:
    if not spans:
        return None
    return [
        round(min(s.bbox[0] for s in spans), 3),
        round(min(s.bbox[1] for s in spans), 3),
        round(max(s.bbox[2] for s in spans), 3),
        round(max(s.bbox[3] for s in spans), 3),
    ]


def parse_sheet_number(text: str) -> tuple[str, str, str] | None:
    """Return ``(family, number, canonical)`` when ``text`` is a sheet number such as ``A-101``.

    ``canonical`` keeps the author's separator (``A-1`` stays ``A-1``, ``A1.0`` stays ``A1.0``)
    but drops the ``SHEET NO.`` label and internal spaces. The letter prefix must be a known
    discipline family, so zone strings (``R1-1``, ``RD1.5``) are rejected.
    """
    cleaned = " ".join(text.strip().split()).rstrip(".:")
    m = _SHEET_NUMBER.match(cleaned) or _SHEET_NUMBER_LABELLED.search(cleaned)
    if not m:
        return None
    family = m.group("family").upper()
    if family not in SHEET_FAMILIES:
        return None
    number = m.group("number")
    separator = "-" if "-" in m.group(0) else ""
    return family, number, f"{family}{separator}{number}"


def kind_from_number(family: str, number: str) -> SheetKind | None:
    """Kind implied by a sheet-number family alone (``None`` when ambiguous, e.g. ``A-2``)."""
    if family in FAMILY_KIND:
        return FAMILY_KIND[family]
    if family == "A":
        integer_part = number.split(".")[0]
        if int(integer_part) == 0:
            return "title"
    return None


def kind_from_text(text: str) -> SheetKind | None:
    """First title keyword matched in ``text`` (uppercased), or ``None``."""
    upper = text.upper()
    for kind, pattern in TITLE_KEYWORDS:
        if pattern.search(upper):
            return kind
    return None


def _clean_title(text: str) -> str:
    return " ".join(text.upper().split()).strip(" :-.")


def _find_number(spans: list[TextSpan]) -> tuple[str, str, str] | None:
    for span in spans:
        parsed = parse_sheet_number(span.text)
        if parsed:
            return parsed
    return None


def _find_title(spans: list[TextSpan]) -> tuple[SheetKind, str] | None:
    hits: list[tuple[float, SheetKind, str]] = []
    for span in spans:
        kind = kind_from_text(span.text)
        if kind and not parse_sheet_number(span.text):
            hits.append((span.size, kind, _clean_title(span.text)))
    if not hits:
        return None
    hits.sort(key=lambda h: -h[0])
    return hits[0][1], hits[0][2]


def heuristic_classification(sheet: Sheet) -> tuple[SheetClassification, list[float] | None]:
    """Classify ``sheet`` from its text alone; returns the result and the title-block bbox."""
    block = title_block_spans(sheet)
    block_bbox = _union(block)
    in_block = bool(block)
    number = _find_number(block) or _find_number(sheet.text.spans)
    title = _find_title(block)
    title_from_block = title is not None
    if title is None:
        title = _find_title(sheet.text.spans)

    sheet_number = number[2] if number else None
    implied = kind_from_number(number[0], number[1]) if number else None

    if (
        title
        and number
        and (implied is None or implied == title[0])
        and (title_from_block or not in_block)
    ):
        confidence = 0.98 if title_from_block else 0.95
        return (
            SheetClassification(
                kind=title[0], confidence=confidence, title=title[1], sheet_number=sheet_number
            ),
            block_bbox,
        )
    if title:
        return (
            SheetClassification(
                kind=title[0], confidence=0.7, title=title[1], sheet_number=sheet_number
            ),
            block_bbox,
        )
    if number:
        return (
            SheetClassification(
                kind=implied or "other", confidence=0.5, title=None, sheet_number=sheet_number
            ),
            block_bbox,
        )
    return SheetClassification(kind="other", confidence=0.2), block_bbox


def classify_sheets(ds: DrawingSet, backend: SheetUnderstanding | None = None) -> DrawingSet:
    """Fill ``kind`` / ``title`` / ``sheet_number`` / confidence on every sheet of ``ds`` in place.

    The backend, when given, is consulted only for sheets whose heuristic confidence is below 0.7
    and overrides the kind when it is more confident (``classification_method = "vision"``).
    """
    for sheet in ds.sheets:
        result, block_bbox = heuristic_classification(sheet)
        sheet.kind = result.kind
        sheet.title = result.title
        sheet.sheet_number = result.sheet_number
        sheet.classification_confidence = result.confidence
        sheet.classification_method = "heuristic"
        sheet.title_block_bbox = block_bbox
        if backend is not None and result.confidence < BACKEND_CONSULT_BELOW:
            from .raster import render_sheet_png  # local import keeps the module graph acyclic

            png = render_sheet_png(ds, sheet.page_index)
            vision = backend.classify(sheet, png)
            if vision.confidence > result.confidence:
                sheet.kind = vision.kind
                sheet.classification_confidence = vision.confidence
                sheet.classification_method = "vision"
                sheet.title = vision.title or sheet.title
                sheet.sheet_number = vision.sheet_number or sheet.sheet_number
    return ds


__all__ = [
    "BACKEND_CONSULT_BELOW",
    "FAMILY_KIND",
    "SHEET_FAMILIES",
    "TITLE_KEYWORDS",
    "classify_sheets",
    "heuristic_classification",
    "kind_from_number",
    "kind_from_text",
    "parse_sheet_number",
    "title_block_region",
    "title_block_spans",
]
