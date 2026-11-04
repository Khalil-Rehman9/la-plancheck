"""Parsing of ZIMAS-style zone strings (``ZONE_CMPLT``) into :class:`ParsedZone`.

A City of Los Angeles zone string looks like ``[Q]R1-1-HCR``: optional qualifying conditions in
brackets or parentheses, the zone class, the height district and any supplemental use district or
overlay suffixes, all joined with ``-``. Parsing never raises for unknown strings.
"""

from __future__ import annotations

import re

from .models import ParsedZone

#: Zone classes covered by the default residential pack. Kept in sync with the YAML zone table by
#: ``tests/test_zones.py``; ``parse_zone_string`` uses it when no pack is given.
SUPPORTED_ZONE_CODES: frozenset[str] = frozenset(
    {
        "R1",
        "R1V1",
        "R1V2",
        "R1V3",
        "R1F1",
        "R1F2",
        "R1F3",
        "R1R1",
        "R1R2",
        "R1R3",
        "R1H1",
        "R1H2",
        "R1H3",
        "RS",
        "RE9",
        "RE11",
        "RE15",
        "RE20",
        "RE40",
        "RA",
        "RD1.5",
        "RD2",
        "RD3",
        "RD4",
        "RD5",
        "RD6",
        "R2",
        "R3",
    }
)

#: Single-family zone families (BMO / SB 9 territory).
SINGLE_FAMILY_FAMILIES: frozenset[str] = frozenset({"R1", "RS", "RE", "RA"})

_QUALIFIER_RE = re.compile(r"^[\[(]([A-Z]{1,3})[\])]")
_HEIGHT_DISTRICT_RE = re.compile(r"^(\d)(L|VL|XL|SS)?(D)?$")

# (pattern, family). Group 1, when present, is the density suffix.
_FAMILY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^R1(?:[VFRH]\d?)?$"), "R1"),
    (re.compile(r"^RS$"), "RS"),
    (re.compile(r"^RE(\d+)$"), "RE"),
    (re.compile(r"^RA$"), "RA"),
    (re.compile(r"^RD(\d+(?:\.\d+)?)$"), "RD"),
    (re.compile(r"^RW(\d)$"), "RW"),
    (re.compile(r"^RU$"), "RU"),
    (re.compile(r"^RZ(\d+(?:\.\d+)?)$"), "RZ"),
    (re.compile(r"^RMP$"), "RMP"),
    (re.compile(r"^RAS(\d)$"), "RAS"),
    (re.compile(r"^R2$"), "R2"),
    (re.compile(r"^R3$"), "R3"),
    (re.compile(r"^R4$"), "R4"),
    (re.compile(r"^R5$"), "R5"),
)


def zone_family(zone_class: str) -> str:
    """Return the zone family for a zone class: ``R1V2 -> R1``, ``RE15 -> RE``, ``RD1.5 -> RD``.

    Unknown classes return themselves unchanged.
    """
    family, _suffix = _family_and_suffix(zone_class.strip().upper())
    return family


def density_suffix(zone_class: str) -> str | None:
    """Return the density suffix of a zone class (``"1.5"`` for RD1.5, ``"15"`` for RE15)."""
    _family, suffix = _family_and_suffix(zone_class.strip().upper())
    return suffix


def _family_and_suffix(zone_class: str) -> tuple[str, str | None]:
    for pattern, family in _FAMILY_PATTERNS:
        match = pattern.match(zone_class)
        if match:
            suffix = match.group(1) if pattern.groups else None
            return family, suffix
    return zone_class, None


def parse_zone_string(
    zone_string: str, known_zones: set[str] | frozenset[str] | None = None
) -> ParsedZone:
    """Parse a ZIMAS zone string such as ``"[Q]R1-1-HCR"`` into a :class:`ParsedZone`.

    ``known_zones`` defaults to :data:`SUPPORTED_ZONE_CODES`; ``is_residential`` is ``True`` only
    when the zone class is in that set (i.e. the pack has rules for it). Pass
    ``pack.zone_codes()`` to use a specific pack's table. Never raises for unknown input.
    """
    raw = zone_string
    text = zone_string.strip().upper().replace(" ", "")
    qualifiers: list[str] = []
    while True:
        match = _QUALIFIER_RE.match(text)
        if not match:
            break
        qualifiers.append(match.group(1))
        text = text[match.end() :]
    qualifiers = sorted(set(qualifiers))

    tokens = [t for t in text.split("-") if t]
    zone_class = tokens[0] if tokens else ""
    rest = tokens[1:]

    height_district: str | None = None
    height_district_raw: str | None = None
    d_limitation = False
    overlays: list[str] = []
    for token in rest:
        hd_match = _HEIGHT_DISTRICT_RE.match(token)
        if hd_match and height_district is None:
            height_district_raw = token
            height_district = hd_match.group(1) + (hd_match.group(2) or "")
            d_limitation = hd_match.group(3) == "D"
        elif token == "D" and height_district is not None and not overlays:
            # Some layers write the D limitation as a separate token: "R3-1VL-D".
            d_limitation = True
            height_district_raw = f"{height_district_raw}-D"
        else:
            overlays.append(token)

    family, suffix = _family_and_suffix(zone_class)
    known = SUPPORTED_ZONE_CODES if known_zones is None else known_zones
    return ParsedZone(
        raw=raw,
        zone_class=zone_class,
        zone_family=family,
        height_district=height_district,
        height_district_raw=height_district_raw,
        d_limitation=d_limitation,
        qualifiers=qualifiers,
        overlays=overlays,
        is_residential=zone_class in known,
        density_suffix=suffix,
    )
