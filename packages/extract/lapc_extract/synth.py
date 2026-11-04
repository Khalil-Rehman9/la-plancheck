"""Synthetic benchmark corpus generator (``python -m lapc_extract.synth``).

Writes, per project type (``single_family``, ``duplex``, ``small_multifamily``, ``adu``), drawing
sets ``<type>_<nn>.pdf`` (optionally ``<name>.dxf``) with 4-6 landscape pages, each with a title
block bottom-right (sheet number, title, one of the three fixture addresses from
``packages/geo/fixtures/sites.json``, zone string, scale note):

* a cover sheet with a project-data table that **always** carries ``LOT AREA``, ``STORIES``,
  ``UNITS`` and ``PARKING`` lines,
* a site plan with the property-line polyline and yard dimension strings in ft-in notation,
* a floor-plan sheet with an area table (per level + total),
* an elevation sheet with a height dimension and **always** the datum note
  ``HEIGHTS MEASURED FROM EXISTING GRADE``,
* sometimes a building section, and for ``adu`` sets an ADU sheet.

Every set has a ``<name>.truth.json`` sidecar (schema in the Phase 2 contract, section 4) whose
``expected_findings`` are computed with the Phase 1 APIs only (``applicable_rules`` +
``run_check``, categories ``sb9`` and ``informational`` excluded) from the facts that remain
legible after the seeded perturbations. Perturbations: an illegible dimension (``1?'-0"``), a
missing table row, a conflicting duplicate value, mixed units (mm), rotated sheet text (90 deg)
and a sheet with no text layer (rasterised page). Set ``01`` of every type is unperturbed.

The generator is deterministic for a seed: sidecars are byte-identical across runs (PDF bytes
carry a PyMuPDF creation date and are not compared). Everything here is synthetic: the lot
dimensions are plausible for the fixture addresses but are **not** Assessor data.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import ezdxf
import pymupdf

from lapc_rules import SiteFacts, applicable_rules, default_pack, parse_zone_string, run_check

from .models import ProjectType

PROJECT_TYPES: tuple[ProjectType, ...] = ("single_family", "duplex", "small_multifamily", "adu")
PERTURBATIONS: tuple[str, ...] = (
    "illegible_rear_setback",
    "missing_table_row",
    "conflicting_duplicate",
    "mixed_units_mm",
    "rotated_text",
    "no_text_layer",
)
EXCLUDED_CATEGORIES = frozenset({"sb9", "informational"})
DATUM_NOTE = "HEIGHTS MEASURED FROM EXISTING GRADE"
PAGE_SIZES: dict[str, tuple[float, float]] = {"letter": (792.0, 612.0), "tabloid": (1224.0, 792.0)}
RASTER_DPI = 110

#: The three fixture sites (addresses and zone strings from packages/geo/fixtures/sites.json).
#: Lot dimensions and slopes are synthetic stand-ins, not Assessor values.
FIXTURE_SITES: dict[str, dict[str, Any]] = {
    "getty_house": {
        "address": "605 S Irving Blvd, Los Angeles, CA 90005",
        "zone_string": "R1-1",
        "site": {
            "lot_area_sqft": 39005.0,
            "lot_width_ft": 150.0,
            "lot_depth_ft": 260.0,
            "hillside_area": False,
            "hpoz": True,
        },
    },
    "ennis_house": {
        "address": "2607 Glendower Ave, Los Angeles, CA 90027",
        "zone_string": "R1-1",
        "site": {
            "lot_area_sqft": 21600.0,
            "lot_width_ft": 120.0,
            "lot_depth_ft": 180.0,
            "hillside_area": True,
            "vhfhsz": True,
            "historic_resource": True,
            "average_slope_pct": 25.0,
        },
    },
    "venice_ofw": {
        "address": "2509 Ocean Front Walk, Los Angeles, CA 90291",
        "zone_string": "RD1.5-1-O",
        "site": {
            "lot_area_sqft": 2700.0,
            "lot_width_ft": 30.0,
            "lot_depth_ft": 90.0,
            "coastal_zone": True,
            "specific_plan": "Venice Coastal Zone",
        },
    },
}
#: Larger synthetic lots on the Venice address so multi-unit sets are not all density failures.
VENICE_LOTS: tuple[tuple[float, float, float], ...] = (
    (2700.0, 30.0, 90.0),
    (4000.0, 40.0, 100.0),
    (9000.0, 60.0, 150.0),
    (12000.0, 80.0, 150.0),
)

LEVEL_WORDS = {1: "FIRST", 2: "SECOND", 3: "THIRD"}


# --------------------------------------------------------------------------- drafts


@dataclass
class Text:
    x: float
    y: float
    text: str
    size: float = 10.0
    rotate: int = 0


@dataclass
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float
    width: float = 1.0


@dataclass
class Segment:
    x0: float
    y0: float
    x1: float
    y1: float
    width: float = 1.0


@dataclass
class PageDraft:
    number: str
    title: str
    kind: str
    items: list[Text | Rect | Segment] = field(default_factory=list)
    rasterise: bool = False


@dataclass
class SetSpec:
    """Everything needed to draw one set and write its sidecar."""

    name: str
    project_type: ProjectType
    site_id: str
    address: str
    zone_string: str
    site: dict[str, Any]
    facts: dict[str, Any]
    perturbations: list[str]
    illegible_facts: list[str]
    page_size: str
    pages: list[PageDraft] = field(default_factory=list)

    @property
    def width(self) -> float:
        return PAGE_SIZES[self.page_size][0]

    @property
    def height(self) -> float:
        return PAGE_SIZES[self.page_size][1]


# --------------------------------------------------------------------------- helpers


def ft_in(value_ft: float) -> str:
    """``34.5 -> 34'-6"``; whole and half feet only (the generator never emits other fractions)."""
    feet = int(value_ft)
    inches = int(round((value_ft - feet) * 12))
    if inches == 12:
        feet, inches = feet + 1, 0
    return f"{feet}'-{inches}\""


def mm(value_ft: float) -> str:
    """``34.5 -> 10,516 MM``."""
    return f"{round(value_ft * 304.8):,} MM"


def sf(value: float) -> str:
    """``3900 -> 3,900 SF``."""
    return f"{int(round(value)):,} SF"


def _choose_site(rng: random.Random, project_type: ProjectType) -> tuple[str, dict[str, Any]]:
    if project_type in ("single_family", "adu"):
        site_id = rng.choice(["getty_house", "ennis_house"])
        return site_id, {
            k: dict(v) if isinstance(v, dict) else v for k, v in FIXTURE_SITES[site_id].items()
        }
    site_id = "venice_ofw"
    fixture = FIXTURE_SITES[site_id]
    lots = VENICE_LOTS[1:] if project_type == "small_multifamily" else VENICE_LOTS[:3]
    area, width, depth = rng.choice(lots)
    site = dict(fixture["site"])
    site.update({"lot_area_sqft": area, "lot_width_ft": width, "lot_depth_ft": depth})
    return site_id, {
        "address": fixture["address"],
        "zone_string": fixture["zone_string"],
        "site": site,
    }


def _half(rng: random.Random, low: float, high: float) -> float:
    """A random value in [low, high] on a 0.5 grid."""
    return rng.randint(int(low * 2), int(high * 2)) / 2


def _facts(rng: random.Random, project_type: ProjectType, site: dict[str, Any]) -> dict[str, Any]:
    lot = float(site["lot_area_sqft"])
    if project_type == "small_multifamily":
        units = rng.randint(6, 8)
        stories = rng.choice([2, 3, 3])
    elif project_type == "duplex":
        units = 2
        stories = rng.choice([2, 2, 3])
    else:
        units = 1
        stories = rng.choice([1, 2, 2, 3])

    max_footprint = min(lot * 0.45, 4500.0)
    base = (
        rng.randint(max(12, int(min(max_footprint, 1400) / 50)), max(13, int(max_footprint / 50)))
        * 50
    )
    if project_type == "small_multifamily":
        base = max(base, min(int(lot * 0.4 / 50) * 50, 4000))
    levels: dict[str, float] = {"1": float(base)}
    for level in range(2, stories + 1):
        levels[str(level)] = float(int(base * rng.uniform(0.55, 0.95) / 50) * 50)
    rfa = sum(levels.values())
    footprint = levels["1"]
    coverage = round(footprint / lot * 100, 1)
    height = {1: _half(rng, 14, 19), 2: _half(rng, 24, 35), 3: _half(rng, 30, 40)}[stories]
    front = float(rng.randint(15, 25))
    sides = (float(rng.randint(3, 8)), float(rng.randint(3, 8)))
    rear = float(rng.randint(10, 20))
    covered = rng.randint(1, 3) if units <= 2 else rng.randint(units, units * 2)
    uncovered = rng.choice([0, 0, 1]) if units <= 2 else rng.randint(0, 2)

    facts: dict[str, Any] = {
        "lot_area_sqft": lot,
        "building_footprint_sqft": footprint,
        "lot_coverage_pct": coverage,
        "proposed_rfa_sqft": rfa,
        "floor_area_by_level": levels,
        "proposed_height_ft": height,
        "height_datum": "grade",
        "stories": stories,
        "front_setback_ft": front,
        "side_setback_ft": min(sides),
        "rear_setback_ft": rear,
        "parking_spaces": covered + uncovered,
        "parking_covered": covered,
        "parking_uncovered": uncovered,
        "proposed_units": units,
        "adu_present": project_type == "adu",
        "_sides": list(sides),
    }
    if rng.random() < 0.7:
        facts["roof_slope_pct"] = float(rng.choice([20, 33, 50]))
    if project_type in ("duplex", "small_multifamily"):
        lt3 = rng.randint(0, units)
        eq3 = rng.randint(0, units - lt3)
        facts["units_by_habitable_rooms"] = {
            "lt3": float(lt3),
            "eq3": float(eq3),
            "gt3": float(units - lt3 - eq3),
        }
    if project_type == "small_multifamily":
        facts["open_space_sqft"] = float(rng.randint(12, 32) * 50)
    if project_type == "adu":
        adu_type = rng.choice(["detached", "detached", "attached", "jadu"])
        facts["adu_type"] = adu_type
        if adu_type == "jadu":
            facts["adu_floor_area_sqft"] = float(rng.randint(6, 11) * 50)
        else:
            facts["adu_floor_area_sqft"] = float(rng.randint(12, 26) * 50)
            facts["adu_height_ft"] = (
                _half(rng, 14, 18) if adu_type == "detached" else _half(rng, 16, 24)
            )
            facts["adu_side_setback_ft"] = float(rng.randint(3, 6))
            facts["adu_rear_setback_ft"] = float(rng.randint(3, 6))
    return facts


def _title_block(spec: SetSpec, number: str, title: str) -> list[Text | Rect]:
    w, h = spec.width, spec.height
    x0, y0 = w * 0.7 + 8, h * 0.8 + 8
    return [
        Rect(x0, y0, w - 8, h - 8, 1.2),
        Text(x0 + 10, y0 + 18, spec.address.upper(), 7),
        Text(x0 + 10, y0 + 30, f'ZONE: {spec.zone_string}    SCALE: 1/8" = 1\'-0"', 7),
        Text(x0 + 10, y0 + 56, title, 11),
        Text(x0 + 10, y0 + 80, f"SHEET NO. {number}", 9),
    ]


def _page(spec: SetSpec, number: str, title: str, kind: str) -> PageDraft:
    page = PageDraft(number=number, title=title, kind=kind)
    page.items.append(Rect(5, 5, spec.width - 5, spec.height - 5, 0.8))
    page.items.extend(_title_block(spec, number, title))
    return page


def _cover(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    page = _page(spec, "A-0", "COVER SHEET / PROJECT DATA", "title")
    scope = {
        "single_family": f"NEW {f['stories']}-STORY SINGLE-FAMILY DWELLING WITH GARAGE ({f['parking_covered']} CARS)",
        "adu": f"NEW {f['stories']}-STORY SINGLE-FAMILY DWELLING WITH GARAGE ({f['parking_covered']} CARS) AND ACCESSORY DWELLING UNIT",
        "duplex": f"NEW {f['stories']}-STORY DUPLEX WITH GARAGE ({f['parking_covered']} CARS)",
        "small_multifamily": f"NEW {f['stories']}-STORY {f['proposed_units']}-UNIT APARTMENT BUILDING",
    }[spec.project_type]
    rows = [
        f"ADDRESS: {spec.address.upper()}",
        f"ZONE: {spec.zone_string}",
        f"SCOPE OF WORK: {scope}",
        f"LOT AREA: {sf(f['lot_area_sqft'])}",
        f"BUILDING FOOTPRINT: {sf(f['building_footprint_sqft'])}",
        f"LOT COVERAGE: {f['lot_coverage_pct']} %",
    ]
    for level, area in f["floor_area_by_level"].items():
        rows.append(f"{LEVEL_WORDS[int(level)]} FLOOR: {sf(area)}")
    rows += [
        f"TOTAL RFA: {sf(f['proposed_rfa_sqft'])}",
        f"STORIES: {f['stories']}",
        "HEIGHT: SEE ELEVATIONS",
        f"UNITS: {f['proposed_units']}",
        f"PARKING: {f['parking_covered']} COVERED, {f['parking_uncovered']} UNCOVERED",
    ]
    if "roof_slope_pct" in f:
        rows.append(f"ROOF SLOPE: {int(f['roof_slope_pct'])} %")
    if "units_by_habitable_rooms" in f:
        mix = f["units_by_habitable_rooms"]
        rows.append(
            f"UNIT MIX: {int(mix['lt3'])} UNITS W/ <3 HABITABLE ROOMS; {int(mix['eq3'])} UNITS W/ 3 HABITABLE ROOMS; "
            f"{int(mix['gt3'])} UNITS W/ >3 HABITABLE ROOMS"
        )
    if "open_space_sqft" in f:
        rows.append(f"USABLE OPEN SPACE PROVIDED: {sf(f['open_space_sqft'])}")
    if spec.project_type == "adu":
        rows.append("ACCESSORY DWELLING UNIT: YES (SEE SHEET A-5)")
    if "missing_table_row" in spec.perturbations:
        rows = [r for r in rows if not r.startswith("LOT COVERAGE")]
    page.items.append(Text(60, 60, "PROJECT DATA", 14))
    y = 90.0
    for row in rows:
        page.items.append(Text(60, y, row, 10))
        y += 16
    index_x = spec.width * 0.55
    page.items.append(Text(index_x, 60, "SHEET INDEX", 12))
    y = 84.0
    for number, title in [
        ("A-0", "COVER SHEET"),
        ("A-1", "SITE PLAN"),
        ("A-2", "FLOOR PLANS"),
        ("A-3", "ELEVATIONS"),
    ]:
        page.items.append(Text(index_x, y, f"{number}   {title}", 9))
        y += 14
    page.items.append(Text(index_x, y + 20, "GENERAL NOTES", 12))
    page.items.append(
        Text(
            index_x,
            y + 40,
            "1. THIS SET IS A SYNTHETIC BENCHMARK DRAWING; NOT FOR CONSTRUCTION.",
            8,
        )
    )
    page.items.append(Text(index_x, y + 54, "2. VERIFY ALL DIMENSIONS IN FIELD.", 8))
    return page


def _site_plan(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    w, h = spec.width, spec.height
    page = _page(spec, "A-1", "SITE PLAN", "site_plan")
    # property line covering 55-70 % of the page
    frac = rng.uniform(0.55, 0.70)
    pw, ph = w * 0.75, h * 0.92 * frac / 0.70
    x0, y0 = (w * 0.7 - pw) / 2 + 20, (h * 0.78 - ph) / 2 + 20
    page.items.append(Rect(x0, y0, x0 + pw, y0 + ph, 1.5))
    page.items.append(Text(x0 + 4, y0 - 4, "PROPERTY LINE", 7))
    bx0, by0 = x0 + pw * 0.25, y0 + ph * 0.25
    bx1, by1 = x0 + pw * 0.75, y0 + ph * 0.75
    page.items.append(Rect(bx0, by0, bx1, by1, 1.0))
    page.items.append(Text(bx0 + 10, by0 + 20, "PROPOSED BUILDING", 8))
    rotate = 90 if "rotated_text" in spec.perturbations else 0
    sides = f["_sides"]
    page.items.append(
        Text((bx0 + bx1) / 2 - 30, (y0 + by0) / 2, f"{ft_in(f['front_setback_ft'])} F.Y.", 9)
    )
    page.items.append(
        Text((x0 + bx0) / 2 - 20, (by0 + by1) / 2, f"{ft_in(sides[0])} S.Y.", 9, rotate)
    )
    page.items.append(
        Text((bx1 + x0 + pw) / 2 - 20, (by0 + by1) / 2, f"{ft_in(sides[1])} S.Y.", 9, rotate)
    )
    rear_text = (
        "1?'-0\" R.Y."
        if "illegible_rear_setback" in spec.perturbations
        else f"{ft_in(f['rear_setback_ft'])} R.Y."
    )
    page.items.append(Text((bx0 + bx1) / 2 - 30, (by1 + y0 + ph) / 2, rear_text, 9))
    page.items.append(Segment((bx0 + bx1) / 2, y0, (bx0 + bx1) / 2, by0, 0.5))
    page.items.append(Segment((bx0 + bx1) / 2, by1, (bx0 + bx1) / 2, y0 + ph, 0.5))
    page.items.append(Text(x0 + pw + 12, y0 + 12, "N", 12))
    page.items.append(Text(60, h - 30, "ALL YARD DIMENSIONS ARE MEASURED TO THE PROPERTY LINE.", 7))
    return page


def _floor_plans(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    w, h = spec.width, spec.height
    page = _page(spec, "A-2", "FLOOR PLANS", "floor_plan")
    levels = f["floor_area_by_level"]
    n = len(levels)
    for i, level in enumerate(levels):
        px0 = 40 + i * (w * 0.65 / n)
        page.items.append(Rect(px0, 60, px0 + w * 0.55 / n, h * 0.55, 1.0))
        page.items.append(
            Text(px0 + 8, h * 0.55 + 16, f'{LEVEL_WORDS[int(level)]} FLOOR PLAN  1/4" = 1\'-0"', 8)
        )
        page.items.append(Text(px0 + 12, 90, "LIVING", 7))
        if i == 0 and f["parking_covered"]:
            page.items.append(Text(px0 + 12, 110, f"GARAGE ({f['parking_covered']} CARS)", 7))
    total = f["proposed_rfa_sqft"]
    if "conflicting_duplicate" in spec.perturbations:
        total = round(total * 1.08 / 10) * 10
    y = h * 0.62
    page.items.append(Text(60, y, "AREA TABLE", 11))
    y += 16
    for level, area in levels.items():
        page.items.append(Text(60, y, f"{LEVEL_WORDS[int(level)]} FLOOR", 9))
        page.items.append(Text(200, y, sf(area), 9))
        y += 14
    page.items.append(Text(60, y, "TOTAL FLOOR AREA", 9))
    page.items.append(Text(200, y, sf(total), 9))
    return page


def _elevations(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    w, h = spec.width, spec.height
    page = _page(spec, "A-3", "ELEVATIONS", "elevation")
    ground = h * 0.7
    roof = h * 0.2
    page.items.append(Segment(40, ground, w * 0.65, ground, 1.5))
    page.items.append(Text(44, ground + 12, "(E) GRADE", 7))
    page.items.append(Rect(w * 0.12, roof + 40, w * 0.5, ground, 1.0))
    page.items.append(Segment(w * 0.12, roof + 40, w * 0.31, roof, 1.0))
    page.items.append(Segment(w * 0.31, roof, w * 0.5, roof + 40, 1.0))
    height_text = (
        mm(f["proposed_height_ft"])
        if "mixed_units_mm" in spec.perturbations
        else ft_in(f["proposed_height_ft"])
    )
    page.items.append(Segment(w * 0.56, roof, w * 0.56, ground, 0.5))
    page.items.append(Text(w * 0.57, (roof + ground) / 2, f"T.O. ROOF {height_text}", 9))
    page.items.append(Text(w * 0.12, ground + 30, 'FRONT ELEVATION  1/8" = 1\'-0"', 8))
    page.items.append(Text(60, h - 30, DATUM_NOTE, 8))
    page.rasterise = "no_text_layer" in spec.perturbations
    return page


def _section(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    w, h = spec.width, spec.height
    page = _page(spec, "A-4", "BUILDING SECTION", "section")
    ground = h * 0.7
    page.items.append(Segment(40, ground, w * 0.65, ground, 1.5))
    page.items.append(Rect(w * 0.15, h * 0.25, w * 0.5, ground, 1.0))
    for level in range(1, f["stories"] + 1):
        y = ground - (ground - h * 0.25) * (level - 1) / f["stories"]
        page.items.append(Text(w * 0.52, y - 2, f"F.F. LEVEL {level}", 7))
    page.items.append(
        Text(w * 0.52, h * 0.25 - 4, f"T.O. ROOF {ft_in(f['proposed_height_ft'])}", 9)
    )
    page.items.append(Text(60, h - 30, DATUM_NOTE, 8))
    return page


def _adu_sheet(spec: SetSpec, rng: random.Random) -> PageDraft:
    f = spec.facts
    w, h = spec.width, spec.height
    page = _page(spec, "A-5", "ADU FLOOR PLAN & ELEVATIONS", "floor_plan")
    page.items.append(Rect(60, 60, w * 0.35, h * 0.5, 1.0))
    page.items.append(Text(70, 80, 'ADU FLOOR PLAN  1/4" = 1\'-0"', 8))
    rows = [f"ADU TYPE: {f['adu_type'].upper()}", f"ADU FLOOR AREA: {sf(f['adu_floor_area_sqft'])}"]
    if "adu_height_ft" in f:
        rows += [
            f"ADU HEIGHT: {ft_in(f['adu_height_ft'])}",
            f"ADU SIDE SETBACK: {ft_in(f['adu_side_setback_ft'])}",
            f"ADU REAR SETBACK: {ft_in(f['adu_rear_setback_ft'])}",
        ]
    y = h * 0.58
    page.items.append(Text(60, y, "ADU DATA", 11))
    for row in rows:
        y += 16
        page.items.append(Text(60, y, row, 9))
    return page


def build_spec(rng: random.Random, project_type: ProjectType, index: int, seed: int) -> SetSpec:
    """Draw the random choices for one set and lay out its pages."""
    site_id, fixture = _choose_site(rng, project_type)
    facts = _facts(rng, project_type, fixture["site"])
    perturbations: list[str] = []
    if index > 0:
        perturbations = sorted(rng.sample(PERTURBATIONS, 1 + index % 2))
    illegible: list[str] = []
    if "illegible_rear_setback" in perturbations:
        illegible.append("rear_setback_ft")
    spec = SetSpec(
        name=f"{project_type}_{index + 1:02d}",
        project_type=project_type,
        site_id=site_id,
        address=fixture["address"],
        zone_string=fixture["zone_string"],
        site=fixture["site"],
        facts=facts,
        perturbations=perturbations,
        illegible_facts=illegible,
        page_size=rng.choice(["letter", "letter", "tabloid"]),
    )
    spec.pages = [
        _cover(spec, rng),
        _site_plan(spec, rng),
        _floor_plans(spec, rng),
        _elevations(spec, rng),
    ]
    if facts["stories"] >= 2 and rng.random() < 0.5:
        spec.pages.append(_section(spec, rng))
    if project_type == "adu":
        spec.pages.append(_adu_sheet(spec, rng))
    if "no_text_layer" in perturbations and not any(p.kind == "section" for p in spec.pages):
        # the rasterised elevation was the only sheet stating the height and the datum note
        spec.illegible_facts += ["proposed_height_ft", "height_datum"]
    return spec


# --------------------------------------------------------------------------- truth sidecar


def expected_findings(spec: SetSpec) -> list[dict[str, Any]]:
    """Phase 1 ``applicable_rules`` + ``run_check`` on the legible truth facts."""
    pack = default_pack()
    zone = parse_zone_string(spec.zone_string)
    site = SiteFacts(**spec.site)
    facts: dict[str, Any] = dict(site.model_dump())
    facts["height_district"] = zone.height_district
    for key, value in spec.facts.items():
        if key.startswith("_") or key in spec.illegible_facts:
            continue
        if key == "lot_area_sqft" and facts.get("lot_area_sqft") is not None:
            continue
        facts[key] = value
    out: list[dict[str, Any]] = []
    for rule in applicable_rules(pack, zone, site):
        if rule.category in EXCLUDED_CATEGORIES:
            continue
        result = run_check(rule, facts)
        out.append({"rule_id": rule.id, "check": rule.check, "status": result.status})
    return out


def truth_sidecar(spec: SetSpec, seed: int) -> dict[str, Any]:
    """The ``<name>.truth.json`` document for ``spec``."""
    facts = {k: v for k, v in spec.facts.items() if not k.startswith("_")}
    return {
        "name": spec.name,
        "synthetic": True,
        "project_type": spec.project_type,
        "address": spec.address,
        "zone_string": spec.zone_string,
        "site": spec.site,
        "sheets": [
            {"page_index": i, "sheet_number": p.number, "kind": p.kind, "title": p.title}
            for i, p in enumerate(spec.pages)
        ],
        "facts": facts,
        "expected_findings": expected_findings(spec),
        "perturbations": spec.perturbations,
        "illegible_facts": spec.illegible_facts,
        "generator": {"seed": seed, "page_size": spec.page_size, "fixture_site": spec.site_id},
    }


# --------------------------------------------------------------------------- writers


def _draw_page(page: pymupdf.Page, draft: PageDraft) -> None:
    for item in draft.items:
        if isinstance(item, Rect):
            page.draw_rect(pymupdf.Rect(item.x0, item.y0, item.x1, item.y1), width=item.width)
        elif isinstance(item, Segment):
            page.draw_line((item.x0, item.y0), (item.x1, item.y1), width=item.width)
        else:
            page.insert_text(
                (item.x, item.y), item.text, fontsize=item.size, fontname="helv", rotate=item.rotate
            )


def write_pdf(spec: SetSpec, path: Path) -> None:
    """Render ``spec`` to a PDF; a ``rasterise`` page is inserted as an image (no text layer)."""
    doc = pymupdf.open()
    for draft in spec.pages:
        if draft.rasterise:
            scratch = pymupdf.open()
            page = scratch.new_page(width=spec.width, height=spec.height)
            _draw_page(page, draft)
            pix = page.get_pixmap(dpi=RASTER_DPI)
            target = doc.new_page(width=spec.width, height=spec.height)
            target.insert_image(target.rect, pixmap=pix)
            scratch.close()
        else:
            page = doc.new_page(width=spec.width, height=spec.height)
            _draw_page(page, draft)
    doc.save(str(path), deflate=True)
    doc.close()


def write_dxf(spec: SetSpec, path: Path) -> None:
    """Write ``spec`` as a DXF with one paperspace layout per sheet (same texts and lines)."""
    doc = ezdxf.new("R2010")
    h = spec.height
    for draft in spec.pages:
        layout = doc.layouts.new(draft.number)
        for item in draft.items:
            if isinstance(item, Rect):
                layout.add_lwpolyline(
                    [
                        (item.x0, h - item.y0),
                        (item.x1, h - item.y0),
                        (item.x1, h - item.y1),
                        (item.x0, h - item.y1),
                    ],
                    close=True,
                )
            elif isinstance(item, Segment):
                layout.add_line((item.x0, h - item.y0), (item.x1, h - item.y1))
            elif not draft.rasterise:
                layout.add_text(
                    item.text,
                    dxfattribs={
                        "height": item.size * 0.72,
                        "insert": (item.x, h - item.y),
                        "rotation": item.rotate,
                    },
                )
    doc.saveas(str(path))


def generate(
    out_dir: str | Path, *, seed: int = 7, count_per_type: int = 3, dxf: bool = False
) -> list[Path]:
    """Generate the corpus into ``out_dir``; returns the sidecar paths in generation order."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    sidecars: list[Path] = []
    for project_type in PROJECT_TYPES:
        for index in range(count_per_type):
            spec = build_spec(rng, project_type, index, seed)
            write_pdf(spec, out / f"{spec.name}.pdf")
            if dxf:
                write_dxf(spec, out / f"{spec.name}.dxf")
            sidecar = out / f"{spec.name}.truth.json"
            sidecar.write_text(
                json.dumps(truth_sidecar(spec, seed), indent=2, sort_keys=True) + "\n"
            )
            sidecars.append(sidecar)
    return sidecars


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m lapc_extract.synth --out DIR [--seed N] [--count-per-type N] [--dxf]``."""
    parser = argparse.ArgumentParser(
        prog="python -m lapc_extract.synth", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--out", required=True, help="output directory (e.g. benchmarks/synthetic)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--count-per-type", type=int, default=3)
    parser.add_argument("--dxf", action="store_true", help="also write a .dxf twin of every set")
    args = parser.parse_args(argv)
    sidecars = generate(args.out, seed=args.seed, count_per_type=args.count_per_type, dxf=args.dxf)
    for sidecar in sidecars:
        data = json.loads(sidecar.read_text())
        print(
            f"{data['name']}: {len(data['sheets'])} sheets, perturbations={data['perturbations'] or '-'}"
        )
    print(f"wrote {len(sidecars)} sets to {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())


__all__ = [
    "DATUM_NOTE",
    "FIXTURE_SITES",
    "PERTURBATIONS",
    "PROJECT_TYPES",
    "SetSpec",
    "build_spec",
    "expected_findings",
    "ft_in",
    "generate",
    "main",
    "truth_sidecar",
    "write_dxf",
    "write_pdf",
]
