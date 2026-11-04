"""Fact extraction from a classified drawing set.

One extractor per fact key in the Phase 2 contract (section 4) reads label + value pairs from the
text layer (``text_table``), dimension strings next to labels on site plans / elevations
(``dimension_string``), and derives the computed fallbacks (``computed``). Candidates from a
vision backend (``vision``) are merged with the same rules. The output is a list of
:class:`~lapc_rules.ProposalFact` (``ExtractedFact``) - the checks in ``lapc_rules`` decide.

Confidence formula (pinned in the contract; ``docs/EXTRACTION.md`` copies it):

* ``text_table``: **0.90** when label and value sit in the same span or adjacent spans on a
  ``title`` / ``area_table`` sheet, **0.75** on any other sheet; keyword inferences with no
  explicit number (``DUPLEX`` -> 2 units, ``SINGLE-FAMILY`` -> 1) count as 0.75;
  **-0.20** when two candidates for the same key disagree by more than 5 %.
* ``dimension_string``: **0.85** when the label is within 40 pt of the number on a ``site_plan`` /
  ``elevation`` / ``section`` sheet (same span counts as 0 pt), **0.60** when further away (up to
  200 pt). For DXF sheets, whose ``raster_px`` space is 1600 px wide, the distances scale by
  ``1600 / 792`` (a letter-landscape page). A label whose dimension is partly illegible
  (``1?'-0"``) yields a candidate with ``value=None`` at **0.40**, so the fact becomes
  ``needs_info`` with its source kept rather than being guessed.
* ``computed``: **min(confidence of inputs) - 0.05** (footprint from coverage x lot area,
  coverage from footprint / lot area, total RFA from the per-level table, stories from the number
  of levels, ``adu_present=False`` at 0.85 when nothing mentions an ADU, ``height_datum=unknown``
  at ``height confidence - 0.05`` when no datum note exists).
* ``vision``: the model's own confidence capped at **0.90**.

Policy: a candidate below its threshold (``DEFAULT_THRESHOLDS`` merged with the
``LAPC_EXTRACT_THRESHOLDS`` JSON object) is emitted with ``status="needs_info"``, ``value=None``,
its sources kept and a note naming the threshold. A fact with no candidate at all is emitted as
``needs_info`` with empty sources when it is relevant to the project type (ADU facts only when an
ADU is present or the type is ``adu``; ``open_space_sqft`` / ``units_by_habitable_rooms`` only for
``small_multifamily``). Nothing is ever guessed.

Always emitted: ``adu_present`` for every set (``False`` / ``computed`` / 0.85 with the units
line as source when no ADU is mentioned) and ``height_datum`` whenever a height is found
(``unknown`` when there is no datum note). ``lot_area_sqft`` carries the site plan's largest closed
rect/polyline (> 50 % of the page, excluding a page border > 90 %) as a second source with
``raw_text="property line"``; the API draws it as a markup and never reads a value from it.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .dimensions import ParsedDimension, find_dimensions
from .models import (
    FACT_KEYS,
    DrawingSet,
    ExtractedFact,
    ProjectType,
    Sheet,
    SheetRef,
    TextSpan,
    VisionFactCandidate,
    fact_label,
    fact_unit,
)

if TYPE_CHECKING:  # pragma: no cover
    from .backends.base import SheetUnderstanding

THRESHOLDS_ENV = "LAPC_EXTRACT_THRESHOLDS"

DEFAULT_THRESHOLDS: dict[str, float] = {
    "default": 0.60,
    "lot_area_sqft": 0.70,
    "building_footprint_sqft": 0.65,
    "lot_coverage_pct": 0.65,
    "proposed_rfa_sqft": 0.70,
    "floor_area_by_level": 0.65,
    "proposed_height_ft": 0.60,
    "height_datum": 0.50,
    "roof_slope_pct": 0.60,
    "stories": 0.60,
    "front_setback_ft": 0.60,
    "side_setback_ft": 0.60,
    "rear_setback_ft": 0.60,
    "parking_spaces": 0.60,
    "parking_covered": 0.60,
    "parking_uncovered": 0.60,
    "open_space_sqft": 0.60,
    "proposed_units": 0.65,
    "units_by_habitable_rooms": 0.60,
    "adu_present": 0.60,
    "adu_type": 0.60,
    "adu_floor_area_sqft": 0.60,
    "adu_height_ft": 0.60,
    "adu_side_setback_ft": 0.60,
    "adu_rear_setback_ft": 0.60,
}

CONF_TABLE_TITLE = 0.90
CONF_TABLE_OTHER = 0.75
CONF_KEYWORD = 0.75
CONF_DIM_NEAR = 0.85
CONF_DIM_FAR = 0.60
CONF_ILLEGIBLE = 0.40
CONF_ADU_ABSENT = 0.85
CONFLICT_PENALTY = 0.20
COMPUTED_PENALTY = 0.05
CONFLICT_TOLERANCE = 0.05
NEAR_PT = 40.0
FAR_PT = 200.0
LETTER_LANDSCAPE_WIDTH_PT = 792.0
PROPERTY_LINE_MIN_FRACTION = 0.50
MAX_GAP_EM = 6.0  # spans further apart than this (in text sizes) are separate line segments
PAGE_BORDER_FRACTION = 0.90

#: Facts emitted as ``needs_info`` when nothing states them, whatever the project type.
ALWAYS_RELEVANT: tuple[str, ...] = (
    "lot_area_sqft",
    "building_footprint_sqft",
    "lot_coverage_pct",
    "proposed_rfa_sqft",
    "floor_area_by_level",
    "proposed_height_ft",
    "stories",
    "front_setback_ft",
    "side_setback_ft",
    "rear_setback_ft",
    "parking_spaces",
    "proposed_units",
)
MULTIFAMILY_RELEVANT: tuple[str, ...] = ("open_space_sqft", "units_by_habitable_rooms")
ADU_RELEVANT: tuple[str, ...] = (
    "adu_type",
    "adu_floor_area_sqft",
    "adu_height_ft",
    "adu_side_setback_ft",
    "adu_rear_setback_ft",
)
#: Facts the vision backend may be asked for (everything extractable).
VISION_KEYS: tuple[str, ...] = (
    ALWAYS_RELEVANT
    + MULTIFAMILY_RELEVANT
    + ADU_RELEVANT
    + ("parking_covered", "parking_uncovered", "roof_slope_pct", "height_datum", "adu_present")
)

TABLE_SHEETS = frozenset({"title", "area_table"})
DIMENSION_SHEETS = frozenset({"site_plan", "elevation", "section"})


# --------------------------------------------------------------------------- regex tables

_EXCLUDE_LIMIT = re.compile(
    r"\b(?:REQUIRED|REQ'?D|ALLOWED|ALLOWABLE|PERMITTED|MAXIMUM|MINIMUM|LIMIT|PER\s+UNIT)\b|\bMAX\.?(?!\s*HEIGHT)"
)
_ADU_LINE = re.compile(r"\bJ?ADU\b|ACCESSORY\s+DWELLING|JUNIOR\s+ACCESSORY")
_ADU_NEGATED = re.compile(
    r"\bNO\s+J?ADU\b|\bJ?ADU\s*:\s*(?:NONE|N/?A|NO)\b|\bWITHOUT\s+(?:AN?\s+)?J?ADU\b"
)
_ILLEGIBLE = re.compile(
    r"\d*\?[\d?]*\s*(?:'|′)(?:\s*-?\s*[\d?]+\s*(?:\"|″))?|[\d?]*\?[\d?]*\s*(?:\"|″)"
)

_LOT_AREA = re.compile(r"\b(?:LOT|SITE|PARCEL)\s+AREA\b")
_FOOTPRINT = re.compile(r"\bFOOTPRINT\b|\bBUILDING\s+AREA\b|\bLOT\s+COVERAGE\s+AREA\b")
_COVERAGE = re.compile(r"\bLOT\s+COVERAGE\b(?!\s+AREA)[^0-9%]*?(\d+(?:\.\d+)?)\s*%")
_RFA = re.compile(
    r"\bTOTAL\s+R\.?F\.?A\.?\b|\bRESIDENTIAL\s+FLOOR\s+AREA\b|\bTOTAL\s+FLOOR\s+AREA\b|\bTOTAL\s+LIVING\s+AREA\b"
)
_LEVEL = re.compile(
    r"\b(?P<word>FIRST|SECOND|THIRD|FOURTH|FIFTH|1ST|2ND|3RD|4TH|5TH|GROUND|UPPER)\s+(?:FLOOR|LEVEL|STORY)\b"
    r"|\b(?P<base>BASEMENT)\b|\bLEVEL\s+(?P<lvl>[1-5])\b|\b(?P<num>[1-5])(?:ST|ND|RD|TH)\s+FLOOR\b"
)
_LEVEL_INDEX = {
    "FIRST": "1",
    "1ST": "1",
    "GROUND": "1",
    "SECOND": "2",
    "2ND": "2",
    "UPPER": "2",
    "THIRD": "3",
    "3RD": "3",
    "FOURTH": "4",
    "4TH": "4",
    "FIFTH": "5",
    "5TH": "5",
    "BASEMENT": "B",
}
_HEIGHT_TABLE = re.compile(r"\b(?:BUILDING|BLDG\.?|MAX\.?|MAXIMUM|OVERALL|PROPOSED)?\s*HEIGHT\b")
_HEIGHT_LABEL = re.compile(
    r"\bT\.?\s*O\.?\s*(?:ROOF|RIDGE|PARAPET)\b|\bTOP\s+OF\s+(?:ROOF|RIDGE|PARAPET)\b|\bRIDGE\b"
    r"|\b(?:MAX\.?|MAXIMUM|BUILDING|BLDG\.?|OVERALL)\s+(?:BLDG\.?\s+|BUILDING\s+)?HEIGHT\b"
)
_DATUM_GRADE = re.compile(
    r"MEASURED\s+FROM\s+(?:THE\s+)?(?:EXISTING|NATURAL|FINISHED|EXIST\.?|NAT\.?|FIN\.?|LOWEST)?\s*(?:GRADE|GROUND)"
    r"|HEIGHTS?\s+(?:ARE\s+)?(?:TAKEN|MEASURED)?\s*FROM\s+(?:EXISTING|NATURAL|FINISHED)?\s*GRADE"
)
_DATUM_DATUM = re.compile(r"\bDATUM\b")
_ROOF_SLOPE_PCT = re.compile(r"\bROOF\s+(?:SLOPE|PITCH)\s*:?\s*(\d+(?:\.\d+)?)\s*%")
_ROOF_SLOPE_PITCH = re.compile(
    r"\bROOF\s+(?:SLOPE|PITCH)\s*:?\s*(\d+(?:\.\d+)?)\s*(?::|/|IN)\s*12\b"
)
_STORIES_COLON = re.compile(r"\bSTOR(?:Y|IES)\s*:\s*(\d+)")
_STORIES_N = re.compile(r"\b(\d)\s*-?\s*STOR(?:Y|IES)\b")
_STORIES_WORD = re.compile(r"\b(ONE|TWO|THREE|FOUR|SINGLE)\s*-?\s*STOR(?:Y|IES)\b")
_WORD_NUMBER = {"ONE": 1, "SINGLE": 1, "TWO": 2, "THREE": 3, "FOUR": 4}
_SETBACK_TABLE = {
    "front_setback_ft": re.compile(
        r"\bFRONT\s+(?:YARD|SETBACK|S\.?B\.?)\b(?:\s+(?:PROVIDED|PROPOSED))?"
    ),
    "side_setback_ft": re.compile(
        r"\bSIDE\s+(?:YARD|SETBACK|S\.?B\.?)S?\b(?:\s+(?:PROVIDED|PROPOSED))?"
    ),
    "rear_setback_ft": re.compile(
        r"\bREAR\s+(?:YARD|SETBACK|S\.?B\.?)\b(?:\s+(?:PROVIDED|PROPOSED))?"
    ),
}
_SETBACK_ABBREV = {
    "front_setback_ft": re.compile(r"(?<![A-Z])F\.?\s?Y\.?(?![A-Z])"),
    "side_setback_ft": re.compile(r"(?<![A-Z])S\.?\s?Y\.?(?![A-Z])"),
    "rear_setback_ft": re.compile(r"(?<![A-Z])R\.?\s?Y\.?(?![A-Z])"),
}
_PARKING_SPLIT = re.compile(
    r"PARKING\s*(?:SPACES|PROVIDED|PROPOSED)?\s*:?\s*(\d+)\s+COVERED(?:\s*[,;]?\s*(?:AND|&|\+)?\s*(\d+)\s+UNCOVERED)?"
)
_GARAGE = re.compile(r"GARAGE\s*\(\s*(\d+)\s*-?\s*CARS?\s*\)|(\d+)\s*-?\s*CAR\s+GARAGE")
_PARKING_TOTAL = re.compile(
    r"PARKING\s*(?:SPACES|PROVIDED|PROPOSED)?\s*:?\s*(\d+)\s*(?:SPACES|SP\.?|STALLS)?\b|(\d+)\s+(?:PARKING\s+)?(?:SPACES|STALLS)\b"
)
_OPEN_SPACE = re.compile(r"\b(?:USABLE\s+)?OPEN\s+SPACE\b(?:\s+(?:PROVIDED|PROPOSED))?")
_UNITS_COLON = re.compile(r"\b(?:DWELLING\s+|RESIDENTIAL\s+)?UNITS?\s*:\s*(\d+)")
_UNITS_N = re.compile(r"\b(\d+)\s+(?:DWELLING\s+|RESIDENTIAL\s+)?UNITS\b|\(\s*(\d+)\s*\)\s*UNITS\b")
_DUPLEX = re.compile(r"\bDUPLEX\b")
_SINGLE_FAMILY = re.compile(r"\bSINGLE[\s-]*FAMILY\b")
_HABITABLE = re.compile(
    r"(\d+)\s+UNITS?\s*(?:W/|WITH|-|@)?\s*(?P<bucket><\s*3|LESS\s+THAN\s+3|FEWER\s+THAN\s+3|UNDER\s+3|1-2|=\s*3|3|>\s*3|MORE\s+THAN\s+3|OVER\s+3|4\+?)\s+HABITABLE\s+ROOMS?"
)
_ADU_DETACHED = re.compile(r"\bDETACHED\b")
_ADU_ATTACHED = re.compile(r"\bATTACHED\b")
_ADU_JADU = re.compile(r"\bJADU\b|\bJUNIOR\b")
_ADU_AREA = re.compile(r"\b(?:FLOOR\s+)?AREA\b|\bSF\b|\bSQ")
_ADU_HEIGHT = re.compile(r"\bHEIGHT\b|\bT\.?\s*O\.?\s*ROOF\b|\bRIDGE\b")
_ADU_SIDE = re.compile(r"\bSIDE\b|(?<![A-Z])S\.?\s?Y\.?(?![A-Z])")
_ADU_REAR = re.compile(r"\bREAR\b|(?<![A-Z])R\.?\s?Y\.?(?![A-Z])")


# --------------------------------------------------------------------------- candidates


@dataclass
class Candidate:
    """A fact value proposed by one extractor before merging and thresholding."""

    key: str
    value: Any
    confidence: float
    method: str
    sources: list[SheetRef] = field(default_factory=list)
    note: str | None = None
    page_index: int = 0
    #: Inferred from a keyword (``DUPLEX``, ``GARAGE (2 CARS)``); used only when no explicit
    #: statement of the fact exists, so it never conflicts with one.
    weak: bool = False

    @property
    def unit(self) -> str | None:
        return fact_unit(self.key)


@dataclass
class Line:
    """Spans that share a baseline on one sheet, read left to right."""

    sheet: Sheet
    spans: list[TextSpan]
    text: str
    bbox: list[float]

    @property
    def size(self) -> float:
        return max(s.size for s in self.spans)

    def center(self) -> tuple[float, float]:
        return (self.bbox[0] + self.bbox[2]) / 2, (self.bbox[1] + self.bbox[3]) / 2


def _union(spans: list[TextSpan]) -> list[float]:
    return [
        round(min(s.bbox[0] for s in spans), 3),
        round(min(s.bbox[1] for s in spans), 3),
        round(max(s.bbox[2] for s in spans), 3),
        round(max(s.bbox[3] for s in spans), 3),
    ]


def sheet_lines(sheet: Sheet) -> list[Line]:
    """Group spans into baseline lines: same vertical centre (within half a size) and no horizontal
    gap wider than ``MAX_GAP_EM`` text sizes, so unrelated columns stay separate segments."""
    spans = sorted(sheet.text.spans, key=lambda s: ((s.bbox[1] + s.bbox[3]) / 2, s.bbox[0]))
    groups: list[list[TextSpan]] = []
    for span in spans:
        cy = (span.bbox[1] + span.bbox[3]) / 2
        if groups:
            last = groups[-1]
            ly = sum((s.bbox[1] + s.bbox[3]) / 2 for s in last) / len(last)
            tol = 0.5 * max(span.size, max(s.size for s in last), 1.0)
            tall = (span.bbox[3] - span.bbox[1]) > 3 * max(span.size, 1.0)  # rotated span
            gap = span.bbox[0] - max(s.bbox[2] for s in last)
            if abs(cy - ly) <= tol and not tall and gap <= MAX_GAP_EM * max(span.size, 1.0):
                last.append(span)
                continue
        groups.append([span])
    lines: list[Line] = []
    for group in groups:
        group.sort(key=lambda s: s.bbox[0])
        text = " ".join(" ".join(s.text.split()) for s in group).upper()
        lines.append(Line(sheet=sheet, spans=group, text=text, bbox=_union(group)))
    return lines


def _ref(line: Line, raw: str | None = None) -> SheetRef:
    return SheetRef(
        sheet_number=line.sheet.sheet_number,
        sheet_title=line.sheet.title,
        page_index=line.sheet.page_index,
        bbox=list(line.bbox),
        coord_space=line.sheet.coord_space,
        raw_text=(raw or line.text)[:200],
    )


def _table_conf(sheet: Sheet) -> float:
    return CONF_TABLE_TITLE if sheet.kind in TABLE_SHEETS else CONF_TABLE_OTHER


def _near_pt(sheet: Sheet) -> float:
    if sheet.coord_space == "raster_px":
        return NEAR_PT * sheet.width / LETTER_LANDSCAPE_WIDTH_PT
    return NEAR_PT


def _in_title_block(line: Line) -> bool:
    bbox = line.sheet.title_block_bbox
    if not bbox:
        return False
    cx, cy = line.center()
    return bbox[0] <= cx <= bbox[2] and bbox[1] <= cy <= bbox[3]


def _dims_after(line: Line, start: int, kind: str) -> list[ParsedDimension]:
    return [p for (s, _e), p in find_dimensions(line.text) if s >= start and p.kind == kind]


def _dims(line: Line, kind: str) -> list[ParsedDimension]:
    return [p for _span, p in find_dimensions(line.text) if p.kind == kind]


def _next_line(lines: list[Line], line: Line) -> Line | None:
    """The line directly below ``line`` (vertically adjacent, horizontally overlapping)."""
    best: Line | None = None
    for other in lines:
        if other is line:
            continue
        gap = other.bbox[1] - line.bbox[3]
        overlaps = (
            other.bbox[0] < line.bbox[2] + 2 * line.size
            and other.bbox[2] > line.bbox[0] - 2 * line.size
        )
        if -0.2 * line.size <= gap <= 1.6 * line.size and overlaps:
            if best is None or other.bbox[1] < best.bbox[1]:
                best = other
    return best


def _right_line(lines: list[Line], line: Line) -> Line | None:
    """The nearest line segment to the right of ``line`` on the same baseline (a value column)."""
    cy = (line.bbox[1] + line.bbox[3]) / 2
    best: Line | None = None
    for other in lines:
        if other is line:
            continue
        oy = (other.bbox[1] + other.bbox[3]) / 2
        if abs(oy - cy) <= 0.6 * line.size and other.bbox[0] >= line.bbox[2]:
            if best is None or other.bbox[0] < best.bbox[0]:
                best = other
    return best


def _value_like(line: Line) -> bool:
    """A line that is (almost) nothing but dimension strings, e.g. the value cell of a table row."""
    rest = line.text
    for (start, end), _p in sorted(find_dimensions(line.text), key=lambda h: -h[0][0]):
        rest = rest[:start] + rest[end:]
    return sum(ch.isalpha() for ch in rest) < 3


def _value_from(line: Line, lines: list[Line], start: int, kind: str) -> tuple[float, Line] | None:
    """First dimension of ``kind`` after ``start`` on the line, else on the adjacent segment.

    The adjacent segment (the value column to the right, else the line below) only counts when it
    is a bare value with no label of its own, so a table row never steals its neighbour's value.
    """
    dims = _dims_after(line, start, kind)
    if dims:
        return dims[0].value_ft, line
    for neighbour in (_right_line(lines, line), _next_line(lines, line)):
        if neighbour is not None and _value_like(neighbour):
            dims = _dims(neighbour, kind)
            if dims:
                return dims[0].value_ft, neighbour
    return None


def _cand(
    sheet: Sheet,
    key: str,
    value: Any,
    conf: float,
    method: str,
    *lines: Line,
    note: str | None = None,
    weak: bool = False,
) -> Candidate:
    sources = [_ref(ln) for ln in lines]
    # merge the label and value lines into one source when they are adjacent
    if len(lines) == 2 and lines[0] is not lines[1]:
        both = lines[0].spans + lines[1].spans
        sources = [
            SheetRef(
                sheet_number=sheet.sheet_number,
                sheet_title=sheet.title,
                page_index=sheet.page_index,
                bbox=_union(both),
                coord_space=sheet.coord_space,
                raw_text=f"{lines[0].text} / {lines[1].text}"[:200],
            )
        ]
    elif len(lines) == 2:
        sources = [sources[0]]
    return Candidate(key, value, round(conf, 3), method, sources, note, sheet.page_index, weak)


def _round_len(value: float) -> float:
    return round(value, 3)


def _round_area(value: float) -> float:
    return round(value, 1)


# --------------------------------------------------------------------------- text_table extractors


def _label_area(
    sheet: Sheet,
    lines: list[Line],
    key: str,
    label: re.Pattern[str],
    *,
    exclude_adu: bool = True,
    exclude_limits: bool = True,
) -> list[Candidate]:
    out: list[Candidate] = []
    for line in lines:
        m = label.search(line.text)
        if not m:
            continue
        if exclude_adu and _ADU_LINE.search(line.text):
            continue
        if exclude_limits and _EXCLUDE_LIMIT.search(line.text):
            continue
        found = _value_from(line, lines, m.end(), "area")
        if not found:
            continue
        value, where = found
        out.append(
            _cand(sheet, key, _round_area(value), _table_conf(sheet), "text_table", line, where)
        )
    return out


def extract_lot_area(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``LOT AREA`` / ``SITE AREA`` / ``PARCEL AREA`` + area string."""
    return _label_area(sheet, lines, "lot_area_sqft", _LOT_AREA)


def extract_building_footprint(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``FOOTPRINT`` / ``BUILDING AREA`` / ``LOT COVERAGE AREA`` + area string."""
    return _label_area(sheet, lines, "building_footprint_sqft", _FOOTPRINT)


def extract_lot_coverage(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``LOT COVERAGE ... N %``."""
    out: list[Candidate] = []
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text):
            continue
        m = _COVERAGE.search(line.text)
        if m:
            out.append(
                _cand(
                    sheet,
                    "lot_coverage_pct",
                    round(float(m.group(1)), 2),
                    _table_conf(sheet),
                    "text_table",
                    line,
                )
            )
    return out


def extract_rfa(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``TOTAL RFA`` / ``RESIDENTIAL FLOOR AREA`` / ``TOTAL FLOOR AREA`` / ``TOTAL LIVING AREA``."""
    return _label_area(sheet, lines, "proposed_rfa_sqft", _RFA)


def extract_floor_area_by_level(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """Rows ``FIRST FLOOR 3,900 SF`` ... -> one dict candidate per sheet."""
    levels: dict[str, float] = {}
    sources: list[SheetRef] = []
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text):
            continue
        m = _LEVEL.search(line.text)
        if not m:
            continue
        key = (
            _LEVEL_INDEX.get(m.group("word") or m.group("base") or "")
            or m.group("lvl")
            or m.group("num")
        )
        if not key:
            continue
        dims = _dims_after(line, m.end(), "area")
        if not dims or key in levels:
            continue
        levels[key] = _round_area(dims[0].value_ft)
        sources.append(_ref(line))
    if not levels:
        return []
    cand = Candidate(
        "floor_area_by_level",
        levels,
        _table_conf(sheet),
        "text_table",
        sources,
        None,
        sheet.page_index,
    )
    return [cand]


def extract_height_table(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``HEIGHT: 34'-6"`` in a project-data table (fallback when no elevation dimension exists)."""
    out: list[Candidate] = []
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text) or _in_title_block(line):
            continue
        m = _HEIGHT_TABLE.search(line.text)
        if not m or "DISTRICT" in line.text:
            continue
        found = _value_from(line, lines, m.end(), "length")
        if found:
            value, where = found
            out.append(
                _cand(
                    sheet,
                    "proposed_height_ft",
                    _round_len(value),
                    _table_conf(sheet),
                    "text_table",
                    line,
                    where,
                )
            )
    return out


def extract_height_dimension(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """Dimension string next to ``T.O. ROOF`` / ``RIDGE`` / ``MAX HEIGHT`` on elevations/sections."""
    if sheet.kind not in {"elevation", "section"}:
        return []
    return _label_dimensions(sheet, lines, "proposed_height_ft", _HEIGHT_LABEL)


def _label_dimensions(
    sheet: Sheet, lines: list[Line], key: str, label: re.Pattern[str]
) -> list[Candidate]:
    out: list[Candidate] = []
    near = _near_pt(sheet)
    far = near * FAR_PT / NEAR_PT
    dim_lines = [(ln, d) for ln in lines if not _in_title_block(ln) for d in _dims(ln, "length")]
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text) or _in_title_block(line):
            continue
        hits = list(label.finditer(line.text))
        if not hits:
            continue
        same = [(span, d) for span, d in find_dimensions(line.text) if d.kind == "length"]
        if same:
            # pair every label occurrence with the dimension nearest to it in the text
            for hit in hits:
                mid = (hit.start() + hit.end()) / 2
                _span, dim = min(
                    same, key=lambda item: min(abs(item[0][0] - mid), abs(item[0][1] - mid))
                )
                out.append(
                    _cand(
                        sheet,
                        key,
                        _round_len(dim.value_ft),
                        CONF_DIM_NEAR,
                        "dimension_string",
                        line,
                    )
                )
            continue
        if _ILLEGIBLE.search(line.text):
            out.append(
                _cand(
                    sheet,
                    key,
                    None,
                    CONF_ILLEGIBLE,
                    "dimension_string",
                    line,
                    note="dimension string partly illegible",
                )
            )
            continue
        cx, cy = line.center()
        best: tuple[float, Line, ParsedDimension] | None = None
        for other, dim in dim_lines:
            if other is line:
                continue
            ox, oy = other.center()
            dist = math.hypot(ox - cx, oy - cy)
            if best is None or dist < best[0]:
                best = (dist, other, dim)
        if best is None or best[0] > far:
            illegible = _nearest_illegible(line, lines, far)
            if illegible is not None:
                out.append(
                    _cand(
                        sheet,
                        key,
                        None,
                        CONF_ILLEGIBLE,
                        "dimension_string",
                        line,
                        illegible,
                        note="dimension string partly illegible",
                    )
                )
            continue
        conf = CONF_DIM_NEAR if best[0] <= near else CONF_DIM_FAR
        out.append(
            _cand(sheet, key, _round_len(best[2].value_ft), conf, "dimension_string", line, best[1])
        )
    return out


def _nearest_illegible(line: Line, lines: list[Line], far: float) -> Line | None:
    cx, cy = line.center()
    best: tuple[float, Line] | None = None
    for other in lines:
        if other is line or not _ILLEGIBLE.search(other.text):
            continue
        ox, oy = other.center()
        dist = math.hypot(ox - cx, oy - cy)
        if dist <= far and (best is None or dist < best[0]):
            best = (dist, other)
    return best[1] if best else None


def extract_height_datum(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``MEASURED FROM (EXISTING|NATURAL|FINISHED) GRADE`` -> ``grade``; ``DATUM`` -> ``datum``."""
    out: list[Candidate] = []
    for line in lines:
        if _DATUM_GRADE.search(line.text):
            out.append(
                _cand(sheet, "height_datum", "grade", _table_conf(sheet), "text_table", line)
            )
        elif _DATUM_DATUM.search(line.text) and ("HEIGHT" in line.text or "MEASURED" in line.text):
            out.append(
                _cand(sheet, "height_datum", "datum", _table_conf(sheet), "text_table", line)
            )
    return out


def extract_roof_slope(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``ROOF SLOPE: 33 %`` or ``ROOF PITCH 4:12`` (converted to percent)."""
    out: list[Candidate] = []
    for line in lines:
        if _ADU_LINE.search(line.text):
            continue
        if m := _ROOF_SLOPE_PCT.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "roof_slope_pct",
                    round(float(m.group(1)), 2),
                    _table_conf(sheet),
                    "text_table",
                    line,
                )
            )
        elif m := _ROOF_SLOPE_PITCH.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "roof_slope_pct",
                    round(float(m.group(1)) / 12 * 100, 2),
                    _table_conf(sheet),
                    "text_table",
                    line,
                )
            )
    return out


def extract_stories(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``STORIES: 2``, ``2-STORY``, ``TWO STORY``."""
    out: list[Candidate] = []
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text):
            continue
        if m := _STORIES_COLON.search(line.text):
            out.append(
                _cand(sheet, "stories", int(m.group(1)), _table_conf(sheet), "text_table", line)
            )
        elif m := _STORIES_N.search(line.text):
            out.append(
                _cand(sheet, "stories", int(m.group(1)), _table_conf(sheet), "text_table", line)
            )
        elif m := _STORIES_WORD.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "stories",
                    _WORD_NUMBER[m.group(1)],
                    _table_conf(sheet),
                    "text_table",
                    line,
                )
            )
    return out


def extract_setbacks_table(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """Setback table rows ``FRONT SETBACK: 20'-0"`` (any sheet)."""
    out: list[Candidate] = []
    for key, label in _SETBACK_TABLE.items():
        for line in lines:
            if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text):
                continue
            m = label.search(line.text)
            if not m:
                continue
            found = _value_from(line, lines, m.end(), "length")
            if found:
                value, where = found
                out.append(
                    _cand(
                        sheet, key, _round_len(value), _table_conf(sheet), "text_table", line, where
                    )
                )
            elif _ILLEGIBLE.search(line.text):
                out.append(
                    _cand(
                        sheet,
                        key,
                        None,
                        CONF_ILLEGIBLE,
                        "dimension_string",
                        line,
                        note="dimension string partly illegible",
                    )
                )
    return out


def extract_setbacks_dimension(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``20'-0" F.Y.`` style yard dimensions on the site plan (all side values are kept)."""
    if sheet.kind != "site_plan":
        return []
    out: list[Candidate] = []
    for key, label in _SETBACK_ABBREV.items():
        out.extend(_label_dimensions(sheet, lines, key, label))
    for key, label in _SETBACK_TABLE.items():
        out.extend(_label_dimensions(sheet, lines, key, label))
    return out


def extract_parking(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``PARKING: 2 COVERED, 1 UNCOVERED``, ``GARAGE (2 CARS)``, ``3 SPACES``."""
    out: list[Candidate] = []
    conf = _table_conf(sheet)
    for line in lines:
        if _ADU_LINE.search(line.text) or _EXCLUDE_LIMIT.search(line.text):
            continue
        if m := _PARKING_SPLIT.search(line.text):
            covered = int(m.group(1))
            uncovered = int(m.group(2)) if m.group(2) is not None else None
            out.append(_cand(sheet, "parking_covered", covered, conf, "text_table", line))
            if uncovered is not None:
                out.append(_cand(sheet, "parking_uncovered", uncovered, conf, "text_table", line))
            out.append(
                _cand(sheet, "parking_spaces", covered + (uncovered or 0), conf, "text_table", line)
            )
            continue
        if m := _GARAGE.search(line.text):
            cars = int(m.group(1) or m.group(2))
            out.append(_cand(sheet, "parking_covered", cars, conf, "text_table", line))
            out.append(_cand(sheet, "parking_spaces", cars, conf, "text_table", line, weak=True))
            continue
        if m := _PARKING_TOTAL.search(line.text):
            total = int(m.group(1) or m.group(2))
            out.append(_cand(sheet, "parking_spaces", total, conf, "text_table", line))
    return out


def extract_open_space(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``USABLE OPEN SPACE`` / ``OPEN SPACE PROVIDED`` + area string."""
    return _label_area(sheet, lines, "open_space_sqft", _OPEN_SPACE)


def extract_units(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """``UNITS: 2``, ``2 DWELLING UNITS``, ``(2) UNITS``, ``DUPLEX`` -> 2, ``SINGLE-FAMILY`` -> 1."""
    out: list[Candidate] = []
    conf = _table_conf(sheet)
    for line in lines:
        if (
            _ADU_LINE.search(line.text)
            or _EXCLUDE_LIMIT.search(line.text)
            or "HABITABLE" in line.text
        ):
            continue
        if m := _UNITS_COLON.search(line.text):
            out.append(_cand(sheet, "proposed_units", int(m.group(1)), conf, "text_table", line))
        elif m := _UNITS_N.search(line.text):
            out.append(
                _cand(
                    sheet, "proposed_units", int(m.group(1) or m.group(2)), conf, "text_table", line
                )
            )
        elif _DUPLEX.search(line.text):
            out.append(
                _cand(sheet, "proposed_units", 2, CONF_KEYWORD, "text_table", line, weak=True)
            )
        elif _SINGLE_FAMILY.search(line.text):
            out.append(
                _cand(sheet, "proposed_units", 1, CONF_KEYWORD, "text_table", line, weak=True)
            )
    return out


def extract_units_by_habitable_rooms(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """Unit-mix rows ``4 UNITS W/ <3 HABITABLE ROOMS`` -> ``{"lt3": 4, "eq3": 2, "gt3": 0}``."""
    buckets: dict[str, float] = {}
    sources: list[SheetRef] = []
    for line in lines:
        hit = False
        for m in _HABITABLE.finditer(line.text):
            raw = m.group("bucket").replace(" ", "")
            if raw in {"<3", "LESSTHAN3", "FEWERTHAN3", "UNDER3", "1-2"}:
                bucket = "lt3"
            elif raw in {"3", "=3"}:
                bucket = "eq3"
            else:
                bucket = "gt3"
            if bucket not in buckets:
                buckets[bucket] = float(m.group(1))
                hit = True
        if hit:
            sources.append(_ref(line))
    if not buckets:
        return []
    return [
        Candidate(
            "units_by_habitable_rooms",
            buckets,
            _table_conf(sheet),
            "text_table",
            sources,
            None,
            sheet.page_index,
        )
    ]


def extract_adu(sheet: Sheet, lines: list[Line]) -> list[Candidate]:
    """ADU facts from lines that mention ``ADU`` / ``JADU`` / ``ACCESSORY DWELLING UNIT``."""
    out: list[Candidate] = []
    conf = _table_conf(sheet)
    present_sources: list[SheetRef] = []
    for line in lines:
        if not _ADU_LINE.search(line.text) or _ADU_NEGATED.search(line.text):
            continue
        if len(present_sources) < 3:
            present_sources.append(_ref(line))
        if _ADU_JADU.search(line.text):
            out.append(_cand(sheet, "adu_type", "jadu", conf, "text_table", line))
        elif _ADU_DETACHED.search(line.text):
            out.append(_cand(sheet, "adu_type", "detached", conf, "text_table", line))
        elif _ADU_ATTACHED.search(line.text):
            out.append(_cand(sheet, "adu_type", "attached", conf, "text_table", line))
        if _EXCLUDE_LIMIT.search(line.text):
            continue
        if _ADU_AREA.search(line.text):
            areas = _dims(line, "area")
            if areas:
                out.append(
                    _cand(
                        sheet,
                        "adu_floor_area_sqft",
                        _round_area(areas[0].value_ft),
                        conf,
                        "text_table",
                        line,
                    )
                )
        lengths = _dims(line, "length")
        if lengths and _ADU_HEIGHT.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "adu_height_ft",
                    _round_len(lengths[0].value_ft),
                    conf,
                    "text_table",
                    line,
                )
            )
        elif lengths and _ADU_SIDE.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "adu_side_setback_ft",
                    _round_len(lengths[0].value_ft),
                    conf,
                    "text_table",
                    line,
                )
            )
        elif lengths and _ADU_REAR.search(line.text):
            out.append(
                _cand(
                    sheet,
                    "adu_rear_setback_ft",
                    _round_len(lengths[0].value_ft),
                    conf,
                    "text_table",
                    line,
                )
            )
    if present_sources:
        out.insert(
            0,
            Candidate(
                "adu_present", True, conf, "text_table", present_sources, None, sheet.page_index
            ),
        )
    return out


SHEET_EXTRACTORS = (
    extract_lot_area,
    extract_building_footprint,
    extract_lot_coverage,
    extract_rfa,
    extract_floor_area_by_level,
    extract_height_dimension,
    extract_height_table,
    extract_height_datum,
    extract_roof_slope,
    extract_stories,
    extract_setbacks_dimension,
    extract_setbacks_table,
    extract_parking,
    extract_open_space,
    extract_units,
    extract_units_by_habitable_rooms,
    extract_adu,
)


def sheet_candidates(sheet: Sheet) -> list[Candidate]:
    """Run every text/dimension extractor on one sheet."""
    lines = sheet_lines(sheet)
    out: list[Candidate] = []
    for extractor in SHEET_EXTRACTORS:
        out.extend(extractor(sheet, lines))
    return out


# --------------------------------------------------------------------------- merging


def _values_agree(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or isinstance(a, str) or isinstance(b, str):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_values_agree(a[k], b[k]) for k in a)
    if isinstance(a, int | float) and isinstance(b, int | float):
        scale = max(abs(float(a)), abs(float(b)), 1e-9)
        return abs(float(a) - float(b)) / scale <= CONFLICT_TOLERANCE
    return a == b


def _dedup_sources(sources: list[SheetRef]) -> list[SheetRef]:
    seen: set[tuple[Any, ...]] = set()
    out: list[SheetRef] = []
    for src in sources:
        key = (src.page_index, tuple(src.bbox) if src.bbox else None, src.raw_text)
        if key not in seen:
            seen.add(key)
            out.append(src)
    return out


def merge_candidates(cands: list[Candidate]) -> Candidate | None:
    """Merge the candidates of one key: agreeing values pool sources, disagreement costs 0.2.

    Weak (keyword-inferred) candidates are dropped as soon as an explicit statement exists.
    """
    strong = [c for c in cands if not c.weak]
    if strong:
        cands = strong
    valued = [c for c in cands if c.value is not None]
    if not valued:
        if not cands:
            return None
        best = max(cands, key=lambda c: (c.confidence, -c.page_index))
        return Candidate(
            best.key,
            None,
            best.confidence,
            best.method,
            _dedup_sources([s for c in cands for s in c.sources]),
            best.note,
            best.page_index,
        )
    valued.sort(key=lambda c: (-c.confidence, c.page_index))
    best = valued[0]
    agreeing = [c for c in valued if _values_agree(c.value, best.value)]
    conflicting = [c for c in valued if not _values_agree(c.value, best.value)]
    confidence = max(c.confidence for c in agreeing)
    note = best.note
    if conflicting:
        confidence = max(0.0, confidence - CONFLICT_PENALTY)
        others = "; ".join(f"{c.value} on page {c.page_index + 1}" for c in conflicting[:3])
        note = f"Conflicting values on the drawings: {best.value} (used) vs {others}."
    sources = _dedup_sources([s for c in agreeing + conflicting for s in c.sources])
    return Candidate(
        best.key, best.value, round(confidence, 3), best.method, sources, note, best.page_index
    )


def _computed(key: str, value: Any, inputs: list[Candidate], note: str) -> Candidate:
    conf = max(0.0, min(c.confidence for c in inputs) - COMPUTED_PENALTY)
    sources = _dedup_sources([s for c in inputs for s in c.sources])
    return Candidate(
        key, value, round(conf, 3), "computed", sources, note, min(c.page_index for c in inputs)
    )


def add_computed_fallbacks(merged: dict[str, Candidate]) -> None:
    """Fill footprint / coverage / RFA / stories from other facts when they are missing."""
    lot = merged.get("lot_area_sqft")
    footprint = merged.get("building_footprint_sqft")
    coverage = merged.get("lot_coverage_pct")
    levels = merged.get("floor_area_by_level")

    def ok(c: Candidate | None) -> bool:
        return c is not None and c.value is not None

    if not ok(footprint) and ok(coverage) and ok(lot):
        merged["building_footprint_sqft"] = _computed(
            "building_footprint_sqft",
            _round_area(float(coverage.value) / 100 * float(lot.value)),  # type: ignore[union-attr]
            [coverage, lot],  # type: ignore[list-item]
            "Computed from the stated lot coverage x lot area.",
        )
    if not ok(coverage) and ok(footprint) and ok(lot) and float(lot.value) > 0:  # type: ignore[union-attr]
        merged["lot_coverage_pct"] = _computed(
            "lot_coverage_pct",
            round(float(footprint.value) / float(lot.value) * 100, 2),  # type: ignore[union-attr]
            [footprint, lot],  # type: ignore[list-item]
            "Computed from the stated footprint / lot area.",
        )
    if ok(levels) and isinstance(levels.value, dict):  # type: ignore[union-attr]
        if not ok(merged.get("proposed_rfa_sqft")):
            merged["proposed_rfa_sqft"] = _computed(
                "proposed_rfa_sqft",
                _round_area(sum(float(v) for v in levels.value.values())),  # type: ignore[union-attr]
                [levels],  # type: ignore[list-item]
                "Computed as the sum of the per-level floor areas.",
            )
        if not ok(merged.get("stories")):
            count = len([k for k in levels.value if k != "B"])  # type: ignore[union-attr]
            if count:
                merged["stories"] = _computed(
                    "stories",
                    count,
                    [levels],
                    "Computed as the number of levels in the area table.",
                )  # type: ignore[list-item]


def property_line_source(ds: DrawingSet) -> SheetRef | None:
    """Largest closed rect/polyline covering > 50 % (and < 90 %) of a site-plan page."""
    best: tuple[float, SheetRef] | None = None
    for sheet in ds.sheets:
        if sheet.kind != "site_plan":
            continue
        page_area = sheet.width * sheet.height
        if page_area <= 0:
            continue
        for path in sheet.paths:
            if not path.closed or len(path.points) < 3:
                continue
            xs = [p[0] for p in path.points]
            ys = [p[1] for p in path.points]
            area = (max(xs) - min(xs)) * (max(ys) - min(ys))
            frac = area / page_area
            if frac <= PROPERTY_LINE_MIN_FRACTION or frac >= PAGE_BORDER_FRACTION:
                continue
            if best is None or area > best[0]:
                best = (
                    area,
                    SheetRef(
                        sheet_number=sheet.sheet_number,
                        sheet_title=sheet.title,
                        page_index=sheet.page_index,
                        bbox=[
                            round(min(xs), 3),
                            round(min(ys), 3),
                            round(max(xs), 3),
                            round(max(ys), 3),
                        ],
                        coord_space=sheet.coord_space,
                        raw_text="property line",
                    ),
                )
    return best[1] if best else None


# --------------------------------------------------------------------------- thresholds & policy


def resolve_thresholds(overrides: dict[str, float] | str | None = None) -> dict[str, float]:
    """``DEFAULT_THRESHOLDS`` merged with ``LAPC_EXTRACT_THRESHOLDS`` (JSON) and ``overrides``.

    ``overrides`` may be a dict or a JSON string. Invalid JSON or non-numeric values raise
    ``ValueError`` (a misconfigured threshold must not silently loosen the policy).
    """
    merged = dict(DEFAULT_THRESHOLDS)
    env = os.environ.get(THRESHOLDS_ENV, "").strip()
    for source in (env or None, overrides):
        if source is None or source == {}:
            continue
        data = json.loads(source) if isinstance(source, str) else source
        if not isinstance(data, dict):
            raise ValueError(f"{THRESHOLDS_ENV} must be a JSON object of key -> threshold")
        for key, value in data.items():
            if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
                raise ValueError(f"threshold for {key!r} must be a number in [0, 1], got {value!r}")
            merged[str(key)] = float(value)
    return merged


def threshold_for(key: str, thresholds: dict[str, float]) -> float:
    """Per-fact threshold, falling back to ``thresholds["default"]``."""
    return thresholds.get(key, thresholds.get("default", DEFAULT_THRESHOLDS["default"]))


def relevant_keys(project_type: ProjectType | None, adu_present: bool) -> list[str]:
    """Keys that must appear in the output (as ``needs_info`` when nothing states them)."""
    keys = list(ALWAYS_RELEVANT)
    if project_type == "small_multifamily":
        keys += list(MULTIFAMILY_RELEVANT)
    if adu_present or project_type == "adu":
        keys += list(ADU_RELEVANT)
    return keys


def _fact_from(cand: Candidate, thresholds: dict[str, float]) -> ExtractedFact:
    threshold = threshold_for(cand.key, thresholds)
    status = "ok"
    value = cand.value
    note = cand.note
    if value is None or cand.confidence < threshold:
        status = "needs_info"
        value = None
        reason = f" ({cand.note})" if cand.note else ""
        note = (
            f"Confidence {cand.confidence:.2f} is below the {threshold:.2f} threshold for "
            f"{cand.key}; the fact was emitted as needs_info, not guessed{reason}."
        )
    if (
        isinstance(value, float)
        and value.is_integer()
        and fact_unit(cand.key) in {"spaces", "units", "stories"}
    ):
        value = int(value)
    return ExtractedFact(
        key=cand.key,
        label=fact_label(cand.key),
        value=value,
        unit=fact_unit(cand.key),
        confidence=round(min(1.0, max(0.0, cand.confidence)), 3),
        status=status,
        method=cand.method,  # type: ignore[arg-type]
        sources=cand.sources,
        note=note,
    )


def _missing_fact(key: str, project_type: ProjectType | None) -> ExtractedFact:
    why = "Not stated on any sheet."
    if key in ADU_RELEVANT:
        why = "Not stated on any sheet; the drawings mention an ADU but give no value."
    elif key in MULTIFAMILY_RELEVANT:
        why = "Not stated on any sheet (required for the open space / parking checks of a 6+ unit building)."
    return ExtractedFact(
        key=key,
        label=fact_label(key),
        value=None,
        unit=fact_unit(key),
        confidence=0.0,
        status="needs_info",
        method="text_table",
        sources=[],
        note=why,
    )


def _vision_candidates(
    ds: DrawingSet, backend: SheetUnderstanding, wanted: list[str]
) -> list[Candidate]:
    from .raster import render_sheet_png  # local import keeps the module graph acyclic

    out: list[Candidate] = []
    for sheet in ds.sheets:
        png = render_sheet_png(ds, sheet.page_index)
        for vc in backend.read_facts(sheet, png, list(wanted)):
            out.append(_from_vision(sheet, vc))
    return out


def _from_vision(sheet: Sheet, vc: VisionFactCandidate) -> Candidate:
    source = SheetRef(
        sheet_number=sheet.sheet_number,
        sheet_title=sheet.title,
        page_index=sheet.page_index,
        bbox=[round(float(v), 3) for v in vc.bbox] if vc.bbox else None,
        coord_space=sheet.coord_space,
        raw_text=vc.raw_text,
    )
    return Candidate(
        vc.key,
        vc.value,
        round(min(vc.confidence, 0.9), 3),
        "vision",
        [source],
        None,
        sheet.page_index,
    )


def _aggregate(cands: list[Candidate]) -> dict[str, Candidate]:
    by_key: dict[str, list[Candidate]] = {}
    for cand in cands:
        by_key.setdefault(cand.key, []).append(cand)
    merged: dict[str, Candidate] = {}
    # side setback: the smallest side value governs; every side source is kept
    sides = [c for c in by_key.get("side_setback_ft", []) if c.value is not None]
    if sides:
        smallest = min(sides, key=lambda c: (float(c.value), -c.confidence))
        sources = _dedup_sources([s for c in by_key["side_setback_ft"] for s in c.sources])
        merged["side_setback_ft"] = Candidate(
            "side_setback_ft",
            smallest.value,
            smallest.confidence,
            smallest.method,
            sources,
            None,
            smallest.page_index,
        )
        by_key.pop("side_setback_ft")
    for key, group in by_key.items():
        result = merge_candidates(group)
        if result is not None:
            merged[key] = result
    return merged


def extract_facts(
    ds: DrawingSet,
    *,
    backend: SheetUnderstanding,
    thresholds: dict[str, float],
    project_type: ProjectType | None = None,
) -> list[ExtractedFact]:
    """Extract every fact of the contract vocabulary from a classified drawing set.

    Text heuristics run on every sheet; a non-deterministic ``backend`` is then asked, sheet by
    sheet, for the relevant facts that are still missing or below threshold; computed fallbacks and
    the always-emitted facts follow; finally the threshold / needs_info policy is applied. The
    output is ordered like ``FACT_KEYS``.
    """
    cands: list[Candidate] = []
    for sheet in ds.sheets:
        cands.extend(sheet_candidates(sheet))
    merged = _aggregate(cands)
    add_computed_fallbacks(merged)

    adu_present = bool(merged.get("adu_present") and merged["adu_present"].value is True)
    wanted_keys = relevant_keys(project_type, adu_present)

    if backend.name != "deterministic":
        asked = set(wanted_keys) | {"parking_covered", "roof_slope_pct", "height_datum"}
        wanted = [
            k
            for k in VISION_KEYS
            if k in asked
            and (
                k not in merged
                or merged[k].value is None
                or merged[k].confidence < threshold_for(k, thresholds)
            )
        ]
        if wanted:
            cands.extend(_vision_candidates(ds, backend, wanted))
            merged = _aggregate(cands)
            add_computed_fallbacks(merged)
            adu_present = bool(merged.get("adu_present") and merged["adu_present"].value is True)
            wanted_keys = relevant_keys(project_type, adu_present)

    if "adu_present" not in merged:
        units = merged.get("proposed_units")
        merged["adu_present"] = Candidate(
            "adu_present",
            False,
            CONF_ADU_ABSENT,
            "computed",
            list(units.sources) if units else [],
            "No sheet, schedule or note mentions an ADU/JADU.",
            units.page_index if units else 0,
        )
    height = merged.get("proposed_height_ft")
    if height is not None and height.value is not None and "height_datum" not in merged:
        merged["height_datum"] = Candidate(
            "height_datum",
            "unknown",
            round(max(0.0, height.confidence - COMPUTED_PENALTY), 3),
            "computed",
            list(height.sources),
            "No note states whether heights are measured from grade or a datum.",
            height.page_index,
        )

    facts: dict[str, ExtractedFact] = {}
    for key, cand in merged.items():
        facts[key] = _fact_from(cand, thresholds)
    for key in wanted_keys:
        if key not in facts:
            facts[key] = _missing_fact(key, project_type)

    lot = facts.get("lot_area_sqft")
    if lot is not None:
        polyline = property_line_source(ds)
        if polyline is not None:
            lot.sources = _dedup_sources([*lot.sources, polyline])

    order = {key: i for i, key in enumerate(FACT_KEYS)}
    return [facts[k] for k in sorted(facts, key=lambda k: (order.get(k, len(order)), k))]


__all__ = [
    "ADU_RELEVANT",
    "ALWAYS_RELEVANT",
    "DEFAULT_THRESHOLDS",
    "MULTIFAMILY_RELEVANT",
    "THRESHOLDS_ENV",
    "VISION_KEYS",
    "Candidate",
    "Line",
    "add_computed_fallbacks",
    "extract_facts",
    "merge_candidates",
    "property_line_source",
    "relevant_keys",
    "resolve_thresholds",
    "sheet_candidates",
    "sheet_lines",
    "threshold_for",
]
