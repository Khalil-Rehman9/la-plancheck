"""Deterministic check functions.

Each check takes the rule's ``params`` (from YAML) and a flat ``facts`` dict (measurements that
Phase 2 will extract from drawings, plus site facts) and returns a :class:`CheckResult`. Checks
never guess: when a fact needed to decide is missing the status is ``needs_info``.

Facts vocabulary (all optional, numbers in feet / square feet / percent):

``lot_area_sqft, lot_width_ft, lot_depth_ft, buildable_area_sqft, average_slope_pct,
height_district, proposed_height_ft, roof_slope_pct, stories, front_setback_ft, side_setback_ft,
rear_setback_ft, proposed_rfa_sqft, proposed_units, lot_coverage_pct, building_footprint_sqft,
units_by_habitable_rooms {lt3, eq3, gt3}, open_space_sqft, parking_spaces, near_major_transit,
adu_type (detached|attached|jadu), adu_floor_area_sqft, adu_height_ft, adu_side_setback_ft,
adu_rear_setback_ft``.

Phase 2 (drawing-set) additions:

* ``height_datum`` (``grade|datum|unknown``): what the stated building height is measured from.
  ``max_height`` returns ``needs_info`` while it is ``unknown`` instead of comparing a number whose
  basis is unclear.
* ``parking_covered``: covered spaces on the plans. ``min_parking`` compares it with the
  requirement when the rule has ``covered: true`` (LAMC 12.21 A.4(a) single-family spaces must be
  covered) and fails when fewer covered spaces than required are shown.
* ``adu_present`` (bool): whether the drawings show an ADU / JADU at all. ``adu_allowance`` is
  ``not_applicable`` when it is ``False`` or when none of ``adu_present``, ``adu_type``,
  ``adu_floor_area_sqft`` is present (no ADU proposed), so a proposal without ADU facts is never
  asked for ADU dimensions.

The full shared vocabulary with labels and units is ``lapc_rules.findings.FACT_SPECS``.

The ``rule_id`` of the returned result is filled in by :func:`lapc_rules.envelope.run_check`.
"""

from __future__ import annotations

import math
from typing import Any

from .models import CheckResult
from .registry import register_check

Params = dict[str, Any]
Facts = dict[str, Any]


def _num(facts: Facts, key: str) -> float | None:
    """Return ``facts[key]`` as a float, or ``None`` when absent / not numeric."""
    value = facts.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fmt(value: float | int | None, unit: str = "") -> str:
    """Format a number for messages: ``5000 -> "5,000"``, ``0.45 -> "0.45"``."""
    if value is None:
        return "unknown"
    if float(value).is_integer():
        text = f"{int(value):,}"
    else:
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def _needs_info(what: str, limit: float | int | str | None = None) -> CheckResult:
    return CheckResult(status="needs_info", limit=limit, message=f"Missing fact(s): {what}.")


# --------------------------------------------------------------------------- height


def resolve_height_entry(params: Params, height_district: str | None) -> tuple[Params | None, str]:
    """Pick the height limit entry for ``height_district`` from ``params``.

    ``params`` either holds the limit directly (``height_ft``, ``flat_roof_height_ft`` ...) or a
    ``by_height_district`` table with an optional ``default`` entry. Returns ``(entry, reason)``;
    ``entry`` is ``None`` when the height district is unknown and no default exists.
    """
    table = params.get("by_height_district")
    if not table:
        return params, "direct"
    if height_district and height_district in table:
        return table[height_district], f"height district {height_district}"
    if "default" in table:
        return table["default"], "default entry (height district not listed)"
    return None, "height district unknown"


@register_check("max_height")
def check_max_height(params: Params, facts: Facts) -> CheckResult:
    """Compare ``proposed_height_ft`` with the zone/height-district limit.

    When a lower flat-roof limit exists (``flat_roof_height_ft`` for roofs below
    ``flat_roof_slope_threshold_pct``), ``roof_slope_pct`` decides which limit governs; without it
    the check still passes if the proposal fits the lower limit and fails if it exceeds the higher.
    """
    entry, _reason = resolve_height_entry(params, facts.get("height_district"))
    if entry is None:
        return _needs_info("height_district")
    limit = entry.get("height_ft")
    if limit is None:
        return CheckResult(
            status="not_applicable",
            message=entry.get("note", "No numeric height limit applies; floor area ratio governs."),
        )
    measured = _num(facts, "proposed_height_ft")
    if facts.get("height_datum") == "unknown":
        return CheckResult(
            status="needs_info",
            measured=measured,
            limit=limit,
            message=(
                "Height datum unknown: state whether the building height"
                + (f" of {fmt(measured, 'ft')}" if measured is not None else "")
                + " is measured from grade or from a datum plane before it is compared with the "
                f"{fmt(limit, 'ft')} limit."
            ),
        )
    if measured is None:
        return _needs_info("proposed_height_ft", limit)
    flat_limit = entry.get("flat_roof_height_ft")
    threshold = entry.get("flat_roof_slope_threshold_pct", 25)
    governing = float(limit)
    note = ""
    if flat_limit is not None:
        slope = _num(facts, "roof_slope_pct")
        if slope is None:
            if measured <= flat_limit:
                governing = float(flat_limit)
            elif measured > limit:
                governing = float(limit)
            else:
                return CheckResult(
                    status="needs_info",
                    measured=measured,
                    limit=limit,
                    message=(
                        f"Proposed height {fmt(measured, 'ft')} is allowed only if the roof slope "
                        f"is at least {threshold}%; roof_slope_pct is missing."
                    ),
                )
        elif slope < threshold:
            governing = float(flat_limit)
            note = f" (flat-roof limit, roof slope {fmt(slope)}% < {threshold}%)"
    stories_limit = entry.get("max_stories")
    stories = _num(facts, "stories")
    if stories_limit is not None and stories is not None and stories > stories_limit:
        return CheckResult(
            status="fail",
            measured=stories,
            limit=stories_limit,
            message=f"{fmt(stories)} stories exceeds the {stories_limit}-story limit.",
        )
    if measured > governing:
        return CheckResult(
            status="fail",
            measured=measured,
            limit=governing,
            message=f"Proposed height {fmt(measured, 'ft')} exceeds {fmt(governing, 'ft')}{note}.",
        )
    return CheckResult(
        status="pass",
        measured=measured,
        limit=governing,
        message=f"Proposed height {fmt(measured, 'ft')} is within {fmt(governing, 'ft')}{note}.",
    )


# --------------------------------------------------------------------------- setbacks


def setback_requirement(
    params: Params,
    lot_depth_ft: float | None,
    lot_width_ft: float | None,
    stories: float | None,
) -> tuple[float | None, str, list[str]]:
    """Compute the required yard from ``params`` and lot facts.

    Returns ``(required_ft, formula_text, missing_facts)``. ``required_ft`` is ``None`` when a
    needed fact is missing. Supported params: ``min_ft``, ``pct_of_lot_depth``,
    ``pct_of_lot_width``, ``max_required_ft``, ``per_story_above_2nd_ft``, ``per_story_cap_ft``
    and the narrow-lot clause ``narrow_lot_below_width_ft`` / ``narrow_lot_pct_of_width`` /
    ``narrow_lot_min_ft`` (LAMC 12.08 C.2: a lot narrower than 50 ft may use 10 % of its width,
    not less than 3 ft, instead of ``min_ft``). When the lot width is unknown the narrow-lot
    clause is described in the formula text and ``min_ft`` is used, so the result stays
    conservative without becoming ``needs_info``.
    """
    missing: list[str] = []
    parts: list[str] = []
    required: float | None = None
    min_ft = params.get("min_ft")
    pct_depth = params.get("pct_of_lot_depth")
    pct_width = params.get("pct_of_lot_width")
    cap = params.get("max_required_ft")
    narrow_below = params.get("narrow_lot_below_width_ft")
    narrow_pct = params.get("narrow_lot_pct_of_width")
    narrow_min = params.get("narrow_lot_min_ft", 0)
    if narrow_below is not None and narrow_pct is not None:
        parts.append(
            f"or {fmt(narrow_pct)}% of lot width (not less than {fmt(narrow_min, 'ft')}) on lots "
            f"under {fmt(narrow_below, 'ft')} wide"
        )
        if lot_width_ft is not None and lot_width_ft < narrow_below:
            required = max(narrow_pct / 100 * lot_width_ft, float(narrow_min))
            min_ft = None  # the narrow-lot figure replaces the general minimum

    if pct_depth is not None:
        parts.append(f"{fmt(pct_depth)}% of lot depth")
        if lot_depth_ft is None:
            missing.append("lot_depth_ft")
        else:
            required = pct_depth / 100 * lot_depth_ft
    if pct_width is not None:
        parts.append(f"{fmt(pct_width)}% of lot width")
        if lot_width_ft is None:
            missing.append("lot_width_ft")
        else:
            required = pct_width / 100 * lot_width_ft
    if min_ft is not None:
        parts.insert(0, f"not less than {fmt(min_ft, 'ft')}")
        if required is None and not missing:
            required = float(min_ft)
        elif required is not None:
            required = max(required, float(min_ft))
    if cap is not None:
        parts.append(f"need not exceed {fmt(cap, 'ft')}")
        if required is not None:
            required = min(required, float(cap))

    per_story = params.get("per_story_above_2nd_ft")
    if per_story is not None:
        parts.append(f"plus {fmt(per_story, 'ft')} per story above the 2nd")
        if stories is None:
            missing.append("stories")
        elif required is not None and stories > 2:
            extra = per_story * (stories - 2)
            story_cap = params.get("per_story_cap_ft")
            required = required + extra
            if story_cap is not None:
                required = min(required, float(story_cap))
    if missing:
        required = None
    return required, "; ".join(parts), missing


@register_check("min_setback")
def check_min_setback(params: Params, facts: Facts) -> CheckResult:
    """Check ``<yard>_setback_ft`` (yard from ``params['yard']``) against the required yard."""
    yard = params.get("yard", "front")
    measured = _num(facts, f"{yard}_setback_ft")
    required, formula, missing = setback_requirement(
        params, _num(facts, "lot_depth_ft"), _num(facts, "lot_width_ft"), _num(facts, "stories")
    )
    if measured is None:
        return _needs_info(f"{yard}_setback_ft", required)
    if required is None:
        # A cap lets us pass without lot dimensions when the proposal already clears it.
        cap = params.get("max_required_ft")
        if cap is not None and measured >= cap and "stories" not in missing:
            return CheckResult(
                status="pass",
                measured=measured,
                limit=cap,
                message=f"{yard.title()} yard {fmt(measured, 'ft')} meets the maximum "
                f"required {fmt(cap, 'ft')} ({formula}).",
            )
        return _needs_info(", ".join(missing))
    required = round(required, 2)
    if measured < required:
        if (
            params.get("narrow_lot_below_width_ft") is not None
            and _num(facts, "lot_width_ft") is None
            and measured >= float(params.get("narrow_lot_min_ft", 0))
        ):
            # A narrower lot may lawfully use a smaller yard; the width decides.
            return _needs_info("lot_width_ft", required)
        return CheckResult(
            status="fail",
            measured=measured,
            limit=required,
            message=f"{yard.title()} yard {fmt(measured, 'ft')} is less than the required "
            f"{fmt(required, 'ft')} ({formula}).",
        )
    return CheckResult(
        status="pass",
        measured=measured,
        limit=required,
        message=f"{yard.title()} yard {fmt(measured, 'ft')} meets the required "
        f"{fmt(required, 'ft')} ({formula}).",
    )


# --------------------------------------------------------------------------- floor area


def resolve_ratio(params: Params, height_district: str | None) -> float | None:
    """The floor-area ratio of a ``max_rfa_ratio`` rule, flat or from ``by_height_district``.

    ``params`` carries either ``ratio`` / ``far`` directly or a ``by_height_district`` table whose
    entries carry ``far`` / ``ratio`` (resolved like the height tables, with an optional
    ``default``). Returns ``None`` when no entry applies.
    """
    entry, _reason = resolve_height_entry(params, height_district)
    if entry is None:
        return None
    ratio = entry.get("ratio", entry.get("far"))
    return float(ratio) if ratio is not None else None


@register_check("max_rfa_ratio")
def check_max_rfa_ratio(params: Params, facts: Facts) -> CheckResult:
    """Check ``proposed_rfa_sqft`` against ``ratio`` x lot area (or ``far`` x buildable area)."""
    basis = params.get("basis", "lot_area")
    if params.get("by_height_district") and not facts.get("height_district"):
        return _needs_info("height_district")
    ratio = resolve_ratio(params, facts.get("height_district"))
    if ratio is None:
        return CheckResult(status="not_applicable", message="Rule has no ratio parameter.")
    area_key = "buildable_area_sqft" if basis == "buildable_area" else "lot_area_sqft"
    area = _num(facts, area_key)
    measured = _num(facts, "proposed_rfa_sqft")
    if area is None or measured is None:
        return _needs_info(
            ", ".join(
                k for k, v in ((area_key, area), ("proposed_rfa_sqft", measured)) if v is None
            )
        )
    limit = round(ratio * area, 1)
    label = "buildable area" if basis == "buildable_area" else "lot area"
    if measured > limit:
        return CheckResult(
            status="fail",
            measured=measured,
            limit=limit,
            message=f"Floor area {fmt(measured, 'sq ft')} exceeds {fmt(ratio)} x {label} = "
            f"{fmt(limit, 'sq ft')}.",
        )
    return CheckResult(
        status="pass",
        measured=measured,
        limit=limit,
        message=f"Floor area {fmt(measured, 'sq ft')} is within {fmt(ratio)} x {label} = "
        f"{fmt(limit, 'sq ft')}.",
    )


def slope_band(params: Params, average_slope_pct: float) -> Params | None:
    """Return the ``bands`` entry whose ``[min_slope_pct, max_slope_pct)`` contains the slope."""
    for band in params.get("bands", []):
        low = band.get("min_slope_pct", 0)
        high = band.get("max_slope_pct")
        if average_slope_pct >= low and (high is None or average_slope_pct < high):
            return band
    return None


def band_table_text(params: Params) -> str:
    """Render the slope bands as ``"0-14.99%: 0.50; 15-29.99%: 0.45; ..."``."""
    parts: list[str] = []
    for band in params.get("bands", []):
        low = band.get("min_slope_pct", 0)
        high = band.get("max_slope_pct")
        span = f"{fmt(low)}%+" if high is None else f"{fmt(low)}-{fmt(high)}%"
        parts.append(f"{span} slope: {fmt(band['ratio'])}")
    return "; ".join(parts)


@register_check("max_rfa_hillside_slope_band")
def check_max_rfa_hillside_slope_band(params: Params, facts: Facts) -> CheckResult:
    """Baseline Hillside Ordinance RFA: ratio depends on ``average_slope_pct`` band."""
    slope = _num(facts, "average_slope_pct")
    area = _num(facts, "lot_area_sqft")
    measured = _num(facts, "proposed_rfa_sqft")
    missing = [
        k
        for k, v in (
            ("average_slope_pct", slope),
            ("lot_area_sqft", area),
            ("proposed_rfa_sqft", measured),
        )
        if v is None
    ]
    if missing:
        return _needs_info(", ".join(missing))
    assert slope is not None and area is not None and measured is not None
    band = slope_band(params, slope)
    if band is None:
        return CheckResult(
            status="needs_info",
            measured=measured,
            message=f"No slope band covers an average slope of {fmt(slope)}%.",
        )
    limit = round(band["ratio"] * area, 1)
    text = f"{fmt(band['ratio'])} x lot area at {fmt(slope)}% average slope = {fmt(limit, 'sq ft')}"
    if measured > limit:
        return CheckResult(
            status="fail",
            measured=measured,
            limit=limit,
            message=f"Floor area {fmt(measured, 'sq ft')} exceeds {text}.",
        )
    return CheckResult(
        status="pass",
        measured=measured,
        limit=limit,
        message=f"Floor area {fmt(measured, 'sq ft')} is within {text}.",
    )


# --------------------------------------------------------------------------- lot / density


@register_check("min_lot_area")
def check_min_lot_area(params: Params, facts: Facts) -> CheckResult:
    """Check ``lot_area_sqft`` (and ``lot_width_ft`` when the rule sets a minimum width)."""
    min_area = params.get("min_lot_area_sqft")
    min_width = params.get("min_lot_width_ft")
    area = _num(facts, "lot_area_sqft")
    width = _num(facts, "lot_width_ft")
    if min_area is not None and area is None:
        return _needs_info("lot_area_sqft", min_area)
    if min_area is not None and area is not None and area < min_area:
        return CheckResult(
            status="fail",
            measured=area,
            limit=min_area,
            message=f"Lot area {fmt(area, 'sq ft')} is below the {fmt(min_area, 'sq ft')} minimum "
            "(existing substandard lots may still be buildable under LAMC 12.22 C).",
        )
    if min_width is not None:
        if width is None:
            return _needs_info("lot_width_ft", min_width)
        if width < min_width:
            return CheckResult(
                status="fail",
                measured=width,
                limit=min_width,
                message=f"Lot width {fmt(width, 'ft')} is below the {fmt(min_width, 'ft')} minimum.",
            )
    return CheckResult(
        status="pass",
        measured=area,
        limit=min_area,
        message=f"Lot area {fmt(area, 'sq ft')} meets the {fmt(min_area, 'sq ft')} minimum"
        + (
            f" and width {fmt(width, 'ft')} meets {fmt(min_width, 'ft')}."
            if min_width is not None
            else "."
        ),
    )


def density_limit(params: Params, lot_area_sqft: float | None) -> tuple[int | None, str]:
    """Return ``(max_units, formula_text)`` for a density rule.

    ``lot_area_per_unit_sqft`` gives one unit per that many square feet (rounded down, never below
    one unit for a lot that exists); ``max_units`` caps the result regardless of lot size.
    """
    per_unit = params.get("lot_area_per_unit_sqft")
    cap = params.get("max_units")
    if per_unit and lot_area_sqft is not None and math.isfinite(lot_area_sqft):
        units = max(1, math.floor(lot_area_sqft / per_unit))
        text = f"{fmt(lot_area_sqft, 'sq ft')} / {fmt(per_unit, 'sq ft')} per unit = {units} unit(s), rounded down"
        if cap is not None and units > cap:
            units = int(cap)
            text = f"capped at {cap} unit(s)"
        return units, text
    if cap is not None:
        return int(cap), f"{cap} unit(s) per lot"
    return None, f"one unit per {fmt(per_unit, 'sq ft')} of lot area" if per_unit else "no limit"


@register_check("max_density")
def check_max_density(params: Params, facts: Facts) -> CheckResult:
    """Check ``proposed_units`` against the density limit (``lot_area_per_unit_sqft`` / ``max_units``)."""
    proposed = _num(facts, "proposed_units")
    limit, text = density_limit(params, _num(facts, "lot_area_sqft"))
    if limit is None:
        return _needs_info("lot_area_sqft")
    if proposed is None:
        return _needs_info("proposed_units", limit)
    if proposed > limit:
        return CheckResult(
            status="fail",
            measured=proposed,
            limit=limit,
            message=f"{fmt(proposed)} units exceeds the limit of {text}.",
        )
    return CheckResult(
        status="pass",
        measured=proposed,
        limit=limit,
        message=f"{fmt(proposed)} unit(s) is within the limit of {text}.",
    )


@register_check("max_lot_coverage")
def check_max_lot_coverage(params: Params, facts: Facts) -> CheckResult:
    """Check ``lot_coverage_pct`` (or footprint / lot area) against ``max_pct``."""
    max_pct = params.get("max_pct")
    if max_pct is None:
        return CheckResult(status="not_applicable", message="Rule has no max_pct parameter.")
    coverage = _num(facts, "lot_coverage_pct")
    if coverage is None:
        footprint = _num(facts, "building_footprint_sqft")
        area = _num(facts, "lot_area_sqft")
        if footprint is None or not area:
            return _needs_info(
                "lot_coverage_pct (or building_footprint_sqft and lot_area_sqft)", max_pct
            )
        coverage = footprint / area * 100
    coverage = round(coverage, 2)
    if coverage > max_pct:
        return CheckResult(
            status="fail",
            measured=coverage,
            limit=max_pct,
            message=f"Lot coverage {fmt(coverage)}% exceeds {fmt(max_pct)}%.",
        )
    return CheckResult(
        status="pass",
        measured=coverage,
        limit=max_pct,
        message=f"Lot coverage {fmt(coverage)}% is within {fmt(max_pct)}%.",
    )


# --------------------------------------------------------------------------- open space / parking


def open_space_required(params: Params, units_by_rooms: dict[str, Any]) -> float:
    """Sum the per-unit open space for ``{"lt3": n, "eq3": n, "gt3": n}`` unit counts."""
    per_unit = params.get("per_unit_sqft", {})
    return sum(
        float(per_unit.get(bucket, 0)) * float(units_by_rooms.get(bucket, 0) or 0)
        for bucket in ("lt3", "eq3", "gt3")
    )


@register_check("min_open_space")
def check_min_open_space(params: Params, facts: Facts) -> CheckResult:
    """LAMC 12.21 G usable open space for buildings with ``min_units`` or more units."""
    min_units = params.get("min_units", 6)
    units = _num(facts, "proposed_units")
    by_rooms = facts.get("units_by_habitable_rooms")
    if units is None and isinstance(by_rooms, dict):
        units = sum(float(v or 0) for v in by_rooms.values())
    if units is None:
        return _needs_info("proposed_units")
    if units < min_units:
        return CheckResult(
            status="not_applicable",
            measured=units,
            message=f"Open space standards apply to buildings with {min_units} or more units ({fmt(units)} proposed).",
        )
    if not isinstance(by_rooms, dict):
        return _needs_info("units_by_habitable_rooms {lt3, eq3, gt3}")
    provided = _num(facts, "open_space_sqft")
    if provided is None:
        return _needs_info("open_space_sqft", open_space_required(params, by_rooms))
    required = open_space_required(params, by_rooms)
    if provided < required:
        return CheckResult(
            status="fail",
            measured=provided,
            limit=required,
            message=f"Usable open space {fmt(provided, 'sq ft')} is below the required {fmt(required, 'sq ft')}.",
        )
    return CheckResult(
        status="pass",
        measured=provided,
        limit=required,
        message=f"Usable open space {fmt(provided, 'sq ft')} meets the required {fmt(required, 'sq ft')}.",
    )


def parking_required(params: Params, facts: Facts) -> tuple[float | None, str]:
    """Return ``(required_spaces, text)`` or ``(None, missing_fact)`` for a parking rule."""
    per_dwelling = params.get("spaces_per_dwelling")
    if per_dwelling is not None:
        units = _num(facts, "proposed_units")
        count = units if units is not None else 1
        return per_dwelling * count, f"{fmt(per_dwelling)} space(s) per dwelling x {fmt(count)}"
    by_rooms_rates = params.get("per_unit_by_habitable_rooms")
    if by_rooms_rates:
        by_rooms = facts.get("units_by_habitable_rooms")
        if not isinstance(by_rooms, dict):
            return None, "units_by_habitable_rooms {lt3, eq3, gt3}"
        required = sum(
            float(by_rooms_rates.get(b, 0)) * float(by_rooms.get(b, 0) or 0)
            for b in ("lt3", "eq3", "gt3")
        )
        return required, "1 / 1.5 / 2 spaces per unit with <3 / 3 / >3 habitable rooms"
    return None, "rule has neither spaces_per_dwelling nor per_unit_by_habitable_rooms"


@register_check("min_parking")
def check_min_parking(params: Params, facts: Facts) -> CheckResult:
    """Check ``parking_spaces`` against LAMC 12.21 A.4, honouring the AB 2097 transit exemption."""
    near_transit = facts.get("near_major_transit")
    if params.get("ab2097_transit_exemption") and near_transit is True:
        return CheckResult(
            status="not_applicable",
            measured=_num(facts, "parking_spaces"),
            limit=0,
            message="No minimum parking: site is within 1/2 mile of a major transit stop (AB 2097, Gov. Code 65863.2).",
        )
    required, text = parking_required(params, facts)
    if required is None:
        return _needs_info(text)
    provided = _num(facts, "parking_spaces")
    covered = _num(facts, "parking_covered") if params.get("covered") else None
    suffix = (
        " Confirm whether the site is within 1/2 mile of a major transit stop (AB 2097 would remove the minimum)."
        if near_transit is None and params.get("ab2097_transit_exemption")
        else ""
    )
    if covered is not None:
        if covered < required:
            return CheckResult(
                status="fail",
                measured=covered,
                limit=required,
                message=f"{fmt(covered)} covered parking space(s) is below the required "
                f"{fmt(required)} covered ({text}).{suffix}",
            )
        if provided is None:
            provided = covered  # covered spaces are parking spaces; no total was stated
    if provided is None:
        return _needs_info("parking_spaces", required)
    if provided < required:
        return CheckResult(
            status="fail",
            measured=provided,
            limit=required,
            message=f"{fmt(provided)} parking space(s) is below the required {fmt(required)} ({text}).{suffix}",
        )
    return CheckResult(
        status="pass",
        measured=provided,
        limit=required,
        message=f"{fmt(provided)} parking space(s) meets the required {fmt(required)} ({text}).{suffix}",
    )


# --------------------------------------------------------------------------- ADU / informational


def adu_height_limit(
    params: Params, near_major_transit: bool | None, adu_type: str | None
) -> tuple[float, str]:
    """Return the detached-ADU height limit (16 ft, or 18 ft near transit) and why."""
    base = float(params.get("max_height_ft", 16))
    transit = params.get("max_height_near_transit_ft")
    if adu_type == "attached":
        attached = params.get("max_height_attached_ft")
        if attached is not None:
            return float(attached), "attached ADU"
    if transit is not None and near_major_transit is True:
        return float(transit), "within 1/2 mile of major transit"
    return base, "detached ADU"


@register_check("adu_allowance")
def check_adu_allowance(params: Params, facts: Facts) -> CheckResult:
    """Check an ADU / JADU proposal against state-minimum allowances (size, height, setbacks).

    ``not_applicable`` when the drawings show no ADU: ``adu_present`` is ``False``, or none of
    ``adu_present`` / ``adu_type`` / ``adu_floor_area_sqft`` is present. Otherwise the floor area
    (and type) are required and the stated height and setbacks are compared when present.
    """
    adu_present = facts.get("adu_present")
    no_adu_facts = all(
        facts.get(key) is None for key in ("adu_present", "adu_type", "adu_floor_area_sqft")
    )
    if adu_present is False or no_adu_facts:
        return CheckResult(status="not_applicable", message="No ADU proposed on the drawings.")
    adu_type = facts.get("adu_type")
    area = _num(facts, "adu_floor_area_sqft")
    if area is None:
        return _needs_info("adu_floor_area_sqft (and adu_type)")
    problems: list[str] = []
    if adu_type == "jadu":
        limit = float(params.get("jadu_max_sqft", 500))
        if area > limit:
            problems.append(f"JADU {fmt(area, 'sq ft')} exceeds {fmt(limit, 'sq ft')}")
    else:
        limit = float(params.get("max_detached_sqft", 1200))
        if area > limit:
            problems.append(f"ADU {fmt(area, 'sq ft')} exceeds {fmt(limit, 'sq ft')}")
        height = _num(facts, "adu_height_ft")
        if height is not None:
            h_limit, why = adu_height_limit(params, facts.get("near_major_transit"), adu_type)
            if height > h_limit:
                problems.append(f"height {fmt(height, 'ft')} exceeds {fmt(h_limit, 'ft')} ({why})")
        setback = float(params.get("side_rear_setback_ft", 4))
        for key, label in (("adu_side_setback_ft", "side"), ("adu_rear_setback_ft", "rear")):
            value = _num(facts, key)
            if value is not None and value < setback:
                problems.append(
                    f"{label} setback {fmt(value, 'ft')} is less than {fmt(setback, 'ft')}"
                )
    if problems:
        return CheckResult(
            status="fail", measured=area, limit=limit, message="; ".join(problems) + "."
        )
    return CheckResult(
        status="pass",
        measured=area,
        limit=limit,
        message=f"{'JADU' if adu_type == 'jadu' else 'ADU'} of {fmt(area, 'sq ft')} is within the {fmt(limit, 'sq ft')} allowance and no stated dimension exceeds the state-minimum standards.",
    )


@register_check("informational")
def check_informational(params: Params, facts: Facts) -> CheckResult:
    """Informational rules carry text only; there is nothing to pass or fail."""
    return CheckResult(
        status="not_applicable",
        message=params.get("summary", "Informational rule; no numeric check."),
    )
