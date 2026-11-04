"""Architectural dimension-string parser.

``parse_dimension`` turns one dimension string into a :class:`ParsedDimension` and **never
guesses**: anything that is not an unambiguous length or area raises :class:`DimensionParseError`
(so a partly illegible ``1?'-0"`` is rejected rather than read as 10 ft).

Accepted forms (case-insensitive, unicode primes ``′ ″`` and typographic quotes allowed)::

    25'-6"   25' 6"   25'-6 1/2"   25'6"   25.5'   25 FT   25 FEET   6"   6 IN
    7620 mm   7.62 m   1,250 SF   1250 SQ. FT.   1,250 SQFT   116 m²   116 SQ M   116 SQM

with an optional leading ``±`` / ``+/-`` and optional trailing qualifiers ``TYP.``, ``V.I.F.``,
``CLR.``, ``MIN.``, ``MAX.``, ``+/-``.

Exported type: ``ParsedDimension(value_ft, raw, unit_in, kind)``. ``value_ft`` is feet for lengths
and **square feet** for areas; ``kind`` is ``"length"`` or ``"area"`` so callers never mix them.
``find_dimensions`` scans free text and returns ``[((start, end), ParsedDimension), ...]`` for
every token that parses.
"""

from __future__ import annotations

import re
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel

UnitIn = Literal["ft_in", "ft", "in", "mm", "m", "sqft", "sqm"]
DimensionKind = Literal["length", "area"]

MM_PER_FT = 304.8
SQFT_PER_SQM = 10.763910416709722


class DimensionParseError(ValueError):
    """The text is not an unambiguous dimension string."""


class ParsedDimension(BaseModel):
    """A parsed dimension: ``value_ft`` is feet (length) or square feet (area)."""

    value_ft: float
    raw: str
    unit_in: UnitIn
    kind: DimensionKind = "length"


_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_FRAC = r"(?:\d+\s+)?\d+/\d+|\d+(?:\.\d+)?"
_FT = r"(?:'|′|’|\s*FT\.?|\s*FEET)"
_IN = r"(?:\"|″|”|''|\s*IN\.?|\s*INCH(?:ES)?)"

_LEADING = re.compile(r"^(?:±|\+/-|\+/−)\s*")
_TRAILING = re.compile(
    r"(?:\s*(?:TYP\.?|V\.?I\.?F\.?|CLR\.?|MIN\.?|MAX\.?|±|\+/-)\s*)+$", re.IGNORECASE
)

_FT_IN = re.compile(rf"^(?P<ft>\d+)\s*{_FT}\s*-?\s*(?P<in>{_FRAC})\s*{_IN}$", re.IGNORECASE)
_FT_ONLY = re.compile(rf"^(?P<ft>{_NUM}){_FT}$", re.IGNORECASE)
_IN_ONLY = re.compile(rf"^(?P<in>{_FRAC}){_IN}$", re.IGNORECASE)
_MM = re.compile(rf"^(?P<v>{_NUM})\s*MM\.?$", re.IGNORECASE)
_M = re.compile(rf"^(?P<v>{_NUM})\s*M\.?$", re.IGNORECASE)
_SQFT = re.compile(
    rf"^(?P<v>{_NUM})\s*(?:SF\.?|S\.F\.|SQ\.?\s*FT\.?|SQFT\.?|SQUARE\s+FEET|FT\s*(?:²|2|\^2))$",
    re.IGNORECASE,
)
_SQM = re.compile(
    rf"^(?P<v>{_NUM})\s*(?:M\s*(?:²|2|\^2)|SQ\.?\s*M\.?|SQM\.?|SQUARE\s+METERS?)$",
    re.IGNORECASE,
)

#: Token scanner for :func:`find_dimensions`; every hit is re-validated by :func:`parse_dimension`.
_SCAN = re.compile(
    rf"(?:(?:\u00b1|\+/-)\s*)?(?:{_NUM})\s*"
    r"(?:'|\u2032|\u2019|FT\.?|FEET|\"|\u2033|\u201d|''|IN\.?|INCH(?:ES)?|MM\.?|SF\.?|S\.F\.|SQ\.?\s*FT\.?|SQFT\.?"
    r"|SQUARE\s+FEET|SQUARE\s+METERS?|SQ\.?\s*M\.?|SQM\.?|M\s*(?:\u00b2|\^2)|FT\s*(?:\u00b2|\^2)|M\.?)"
    rf"(?P<tail>\s*-?\s*(?:{_FRAC})\s*(?:\"|\u2033|\u201d|''|IN\.?))?",
    re.IGNORECASE,
)

#: Characters that glue a scanner hit to a larger token it must not be split from.
_GLUE_BEFORE = frozenset("?/.-'\"\u2032\u2033\u2019\u201d")


def _to_float(text: str) -> float:
    text = text.replace(",", "").strip()
    if "/" in text:
        whole, _, frac = text.rpartition(" ")
        value = float(Fraction(frac))
        if whole:
            value += float(whole)
        return value
    return float(text)


def _normalise(text: str) -> str:
    cleaned = " ".join(text.strip().split())
    cleaned = _LEADING.sub("", cleaned)
    cleaned = _TRAILING.sub("", cleaned)
    return cleaned.strip()


def parse_dimension(text: str) -> ParsedDimension:
    """Parse one dimension string; raise :class:`DimensionParseError` instead of guessing."""
    if not isinstance(text, str) or not text.strip():
        raise DimensionParseError("empty dimension string")
    cleaned = _normalise(text)
    if not cleaned or "?" in cleaned:
        raise DimensionParseError(f"illegible dimension string: {text!r}")

    if m := _FT_IN.match(cleaned):
        inches = _to_float(m.group("in"))
        if inches >= 12:
            raise DimensionParseError(f"inches component out of range: {text!r}")
        return ParsedDimension(
            value_ft=float(m.group("ft")) + inches / 12, raw=text, unit_in="ft_in"
        )
    if m := _FT_ONLY.match(cleaned):
        return ParsedDimension(value_ft=_to_float(m.group("ft")), raw=text, unit_in="ft")
    if m := _IN_ONLY.match(cleaned):
        return ParsedDimension(value_ft=_to_float(m.group("in")) / 12, raw=text, unit_in="in")
    if m := _SQFT.match(cleaned):
        return ParsedDimension(
            value_ft=_to_float(m.group("v")), raw=text, unit_in="sqft", kind="area"
        )
    if m := _SQM.match(cleaned):
        return ParsedDimension(
            value_ft=_to_float(m.group("v")) * SQFT_PER_SQM, raw=text, unit_in="sqm", kind="area"
        )
    if m := _MM.match(cleaned):
        return ParsedDimension(value_ft=_to_float(m.group("v")) / MM_PER_FT, raw=text, unit_in="mm")
    if m := _M.match(cleaned):
        return ParsedDimension(
            value_ft=_to_float(m.group("v")) * 1000 / MM_PER_FT, raw=text, unit_in="m"
        )
    raise DimensionParseError(f"not a dimension string: {text!r}")


def find_dimensions(text: str) -> list[tuple[tuple[int, int], ParsedDimension]]:
    """Scan ``text`` and return ``((start, end), parsed)`` for every token that parses.

    Tokens that look like dimensions but fail :func:`parse_dimension` (illegible, malformed) are
    skipped silently, as are hits glued to a larger token (``A1'``, the ``0"`` tail of ``1?'-0"``);
    the caller decides whether a missing value is ``needs_info``.
    """
    found: list[tuple[tuple[int, int], ParsedDimension]] = []
    for m in _SCAN.finditer(text):
        start, end = m.span()
        before = text[start - 1] if start > 0 else " "
        after = text[end] if end < len(text) else " "
        if before.isalnum() or before in _GLUE_BEFORE:
            continue
        if after.isdigit() or after == "?":
            continue
        if after.isalpha() and m.group()[-1].isalpha():
            continue  # "25 FTX": the unit word continues
        token = m.group().strip()
        try:
            parsed = parse_dimension(token)
        except DimensionParseError:
            tail = m.group("tail")
            if not tail:
                continue
            # ``25.5' 6"`` is not a form: keep the head (``25.5'``) and leave the tail for the
            # next scan.
            head = token[: -len(tail)].strip()
            try:
                parsed = parse_dimension(head)
            except DimensionParseError:
                continue
            end = start + len(head)
        found.append(((start, end), parsed))
    return found


__all__ = [
    "DimensionKind",
    "DimensionParseError",
    "ParsedDimension",
    "UnitIn",
    "find_dimensions",
    "parse_dimension",
]
