"""Turn applicable rules into a development envelope, and run checks (Phase 2 hook).

``build_envelope`` emits :class:`EnvelopeItem` rows with the stable keys from the Phase 1 contract.
When several applicable rules produce the same key (for example the Baseline Mansionization
height rule and the Baseline Hillside height rule), the rule with more matching conditions wins
and the superseded rule ids are recorded in ``notes``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from .checks import (
    adu_height_limit,
    band_table_text,
    density_limit,
    fmt,
    resolve_height_entry,
    resolve_ratio,
    setback_requirement,
    slope_band,
)
from .loader import default_pack
from .models import (
    AppliesTo,
    CheckResult,
    Citation,
    Envelope,
    EnvelopeItem,
    ParsedZone,
    Rule,
    RulePack,
    Sb9Eligibility,
    SiteFacts,
)
from .registry import get_check
from .zones import SINGLE_FAMILY_FAMILIES

#: Contract keys first, in the order the web app lists them, then the informational keys
#: (``value`` is ``None``, the text is in ``value_text``); anything else follows alphabetically.
KEY_ORDER: tuple[str, ...] = (
    "min_lot_area_sqft",
    "min_lot_width_ft",
    "max_density_units",
    "lot_area_per_unit_sqft",
    "max_height_ft",
    "max_stories",
    "front_setback_ft",
    "side_setback_ft",
    "rear_setback_ft",
    "max_rfa_sqft",
    "max_far",
    "max_lot_coverage_pct",
    "open_space_sqft",
    "parking_spaces",
    "adu_max_sqft",
    "adu_height_ft",
    "adu_setback_ft",
    "jadu_max_sqft",
    "hcr_regulations",
    "ab2097_parking",
)

#: Rule categories whose rows belong to a dedicated report section, not the envelope table.
#: The SB 9 rule's summary is surfaced through :func:`sb9_eligibility` / ``Sb9Section`` instead.
_SECTION_CATEGORIES: frozenset[str] = frozenset({"sb9"})

Context = dict[str, Any]
Producer = Callable[[Rule, ParsedZone, SiteFacts, Context], list[EnvelopeItem]]


def conditions_met(applies_to: AppliesTo, parsed_zone: ParsedZone, site: SiteFacts) -> bool:
    """Return ``True`` when every active condition on ``applies_to`` matches the site / zone."""
    if applies_to.hillside_area is not None and site.hillside_area != applies_to.hillside_area:
        return False
    if applies_to.hcr is not None and site.hcr != applies_to.hcr:
        return False
    if (
        applies_to.height_district is not None
        and parsed_zone.height_district not in applies_to.height_district
    ):
        return False
    if (
        applies_to.near_major_transit is not None
        and site.near_major_transit != applies_to.near_major_transit
    ):
        return False
    return True


def applicable_rules(pack: RulePack, parsed_zone: ParsedZone, site: SiteFacts) -> list[Rule]:
    """Return the pack's rules that apply to ``parsed_zone`` on ``site`` (zone + conditions)."""
    return [
        rule
        for rule in pack.rules
        if parsed_zone.zone_class in rule.applies_to.zones
        and conditions_met(rule.applies_to, parsed_zone, site)
    ]


def run_check(rule: Rule, facts: dict[str, Any]) -> CheckResult:
    """Run ``rule``'s registered check against ``facts`` and stamp the result with the rule id."""
    result = get_check(rule.check)(rule.params, facts)
    return result.model_copy(update={"rule_id": rule.id})


# --------------------------------------------------------------------------- item helpers


def _item(
    rule: Rule,
    key: str,
    label: str,
    value: int | float | str | None,
    unit: str | None,
    value_text: str,
    notes: str | None = None,
) -> EnvelopeItem:
    joined = "\n".join(n for n in (rule.notes, notes) if n)
    return EnvelopeItem(
        key=key,
        label=label,
        value=value,
        unit=unit,
        value_text=value_text,
        rule_id=rule.id,
        citation=rule.citation,
        conditions=rule.applies_to.conditions_text(),
        notes=joined or None,
        review_status=rule.review_status,
    )


def _round(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 2)


def _produce_min_lot_area(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    items: list[EnvelopeItem] = []
    min_area = rule.params.get("min_lot_area_sqft")
    if min_area is not None:
        note = None
        if site.lot_area_sqft is not None and site.lot_area_sqft < min_area:
            note = (
                f"This lot ({fmt(site.lot_area_sqft, 'sq ft')}) is smaller than the zone minimum. An existing "
                "legally created lot is generally still buildable (LAMC 12.22 C substandard-lot provisions); verify."
            )
        items.append(
            _item(
                rule,
                "min_lot_area_sqft",
                "Minimum lot area",
                min_area,
                "sq ft",
                fmt(min_area, "sq ft"),
                note,
            )
        )
    min_width = rule.params.get("min_lot_width_ft")
    if min_width is not None:
        items.append(
            _item(
                rule, "min_lot_width_ft", "Minimum lot width", min_width, "ft", fmt(min_width, "ft")
            )
        )
    return items


def _produce_max_density(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, ctx: Context
) -> list[EnvelopeItem]:
    items: list[EnvelopeItem] = []
    per_unit = rule.params.get("lot_area_per_unit_sqft")
    units, text = density_limit(rule.params, site.lot_area_sqft)
    if per_unit is not None:
        items.append(
            _item(
                rule,
                "lot_area_per_unit_sqft",
                "Lot area per dwelling unit",
                per_unit,
                "sq ft",
                f"{fmt(per_unit, 'sq ft')} of lot area per unit",
            )
        )
    if units is not None:
        ctx["max_units"] = units
        dwelling = rule.params.get("dwelling_type")
        value_text = f"{units} unit(s)" + (
            f" ({text})" if site.lot_area_sqft is not None and per_unit else ""
        )
        if dwelling:
            value_text += f" - {dwelling}"
        items.append(
            _item(
                rule,
                "max_density_units",
                "Maximum dwelling units (base zoning)",
                units,
                "units",
                value_text,
                "ADUs, JADUs and SB 9 units are additional to base density; see the ADU and SB 9 rows.",
            )
        )
    else:
        items.append(
            _item(
                rule,
                "max_density_units",
                "Maximum dwelling units (base zoning)",
                None,
                "units",
                f"One unit per {fmt(per_unit, 'sq ft')} of lot area (lot area unknown)",
            )
        )
    return items


def _produce_max_height(
    rule: Rule, zone: ParsedZone, _site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    entry, reason = resolve_height_entry(rule.params, zone.height_district)
    if entry is None:
        return [
            _item(
                rule,
                "max_height_ft",
                "Maximum height",
                None,
                "ft",
                "Depends on the height district, which is unknown for this zone string",
            )
        ]
    items: list[EnvelopeItem] = []
    height = entry.get("height_ft")
    flat = entry.get("flat_roof_height_ft")
    threshold = entry.get("flat_roof_slope_threshold_pct", 25)
    if height is None:
        text = entry.get(
            "note", "No numeric height limit in this height district; floor area ratio governs"
        )
    elif flat is not None:
        text = f"{fmt(height, 'ft')} ({fmt(flat, 'ft')} where roof slope < {fmt(threshold)}%)"
    else:
        text = fmt(height, "ft")
    note = (
        None
        if reason in ("direct",) or zone.height_district
        else "Height district not present in the zone string; default entry used."
    )
    items.append(_item(rule, "max_height_ft", "Maximum height", height, "ft", text, note))
    stories = entry.get("max_stories")
    if stories is not None:
        items.append(
            _item(rule, "max_stories", "Maximum stories", stories, "stories", f"{stories} stories")
        )
    return items


def _produce_min_setback(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    yard = rule.params.get("yard", "front")
    # Envelope shows the base requirement for a building of up to two stories; the per-story
    # increase is spelled out in value_text.
    required, formula, _missing = setback_requirement(
        rule.params, site.lot_depth_ft, site.lot_width_ft, 2
    )
    params = rule.params
    note = None
    if required is None:
        # Lot dimensions unknown: report the conservative (largest possible) value when capped,
        # else the stated minimum, and spell out the formula.
        if params.get("max_required_ft") is not None and (
            params.get("pct_of_lot_depth") or params.get("pct_of_lot_width")
        ):
            required = float(params["max_required_ft"])
            note = f"Lot dimension unknown; the maximum required value is shown ({formula})."
        elif params.get("min_ft") is not None:
            required = float(params["min_ft"])
        else:
            return [_item(rule, f"{yard}_setback_ft", f"{yard.title()} yard", None, "ft", formula)]
    text = fmt(required, "ft")
    if params.get("narrow_lot_below_width_ft") is not None:
        narrow_min = params.get("narrow_lot_min_ft", 0)
        if (
            site.lot_width_ft is not None
            and site.lot_width_ft < params["narrow_lot_below_width_ft"]
        ):
            text += (
                f" ({fmt(params.get('narrow_lot_pct_of_width'))}% of the {fmt(site.lot_width_ft, 'ft')} "
                f"lot width, not less than {fmt(narrow_min, 'ft')})"
            )
        elif site.lot_width_ft is None:
            text += (
                f"; or {fmt(params.get('narrow_lot_pct_of_width'))}% of lot width (min {fmt(narrow_min, 'ft')}) "
                f"on lots under {fmt(params['narrow_lot_below_width_ft'], 'ft')} wide"
            )
    if params.get("per_story_above_2nd_ft") is not None:
        text += f" (plus {fmt(params['per_story_above_2nd_ft'], 'ft')} per story above the 2nd"
        if params.get("per_story_cap_ft") is not None:
            text += f", up to {fmt(params['per_story_cap_ft'], 'ft')}"
        text += ")"
    if params.get("prevailing_setback"):
        text += "; prevailing setback of the block may govern"
    return [
        _item(
            rule, f"{yard}_setback_ft", f"{yard.title()} yard", _round(required), "ft", text, note
        )
    ]


def _produce_max_rfa_ratio(
    rule: Rule, zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    params = rule.params
    basis = params.get("basis", "lot_area")
    ratio = resolve_ratio(params, zone.height_district)
    items: list[EnvelopeItem] = []
    if ratio is None:
        return [
            _item(
                rule,
                "max_far",
                "Maximum floor area ratio",
                None,
                "FAR",
                "Depends on the height district, which is unknown for this zone string",
            )
        ]
    by_district = params.get("by_height_district")
    note = (
        "Height district not present in the zone string; default entry used."
        if by_district and not zone.height_district
        else None
    )
    if basis == "buildable_area":
        district = f" in Height District {zone.height_district}" if zone.height_district else ""
        items.append(
            _item(
                rule,
                "max_far",
                "Maximum floor area ratio",
                ratio,
                "FAR",
                f"{fmt(ratio)}:1 of buildable area (lot area minus required yards){district}",
                note,
            )
        )
        return items
    items.append(
        _item(
            rule,
            "max_far",
            "Maximum residential floor area ratio",
            ratio,
            "FAR",
            f"{fmt(ratio)} x lot area",
        )
    )
    if site.lot_area_sqft is not None:
        rfa = ratio * site.lot_area_sqft
        items.append(
            _item(
                rule,
                "max_rfa_sqft",
                "Maximum residential floor area",
                _round(rfa),
                "sq ft",
                f"{fmt(ratio)} x {fmt(site.lot_area_sqft, 'sq ft')} = {fmt(_round(rfa), 'sq ft')}",
            )
        )
    else:
        items.append(
            _item(
                rule,
                "max_rfa_sqft",
                "Maximum residential floor area",
                None,
                "sq ft",
                f"{fmt(ratio)} x lot area (lot area unknown)",
            )
        )
    return items


def _produce_rfa_hillside(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    table = band_table_text(rule.params)
    if site.average_slope_pct is None:
        text = f"Depends on average lot slope (LAMC 12.21 C.10 band table): {table}"
        items = [
            _item(
                rule,
                "max_far",
                "Maximum residential floor area ratio (hillside)",
                None,
                "FAR",
                text,
                "Average slope unknown; provide average_slope_pct to resolve the band.",
            )
        ]
        if site.lot_area_sqft is not None:
            per_band = "; ".join(
                f"{fmt(b.get('min_slope_pct', 0))}-{fmt(b['max_slope_pct'])}%: {fmt(_round(b['ratio'] * site.lot_area_sqft), 'sq ft')}"
                if b.get("max_slope_pct") is not None
                else f"{fmt(b.get('min_slope_pct', 0))}%+: {fmt(_round(b['ratio'] * site.lot_area_sqft), 'sq ft')}"
                for b in rule.params.get("bands", [])
            )
            items.append(
                _item(
                    rule,
                    "max_rfa_sqft",
                    "Maximum residential floor area (hillside)",
                    None,
                    "sq ft",
                    f"By slope band for a {fmt(site.lot_area_sqft, 'sq ft')} lot: {per_band}",
                )
            )
        else:
            items.append(
                _item(
                    rule,
                    "max_rfa_sqft",
                    "Maximum residential floor area (hillside)",
                    None,
                    "sq ft",
                    "Band ratio x lot area (slope and lot area unknown)",
                )
            )
        return items
    band = slope_band(rule.params, site.average_slope_pct)
    if band is None:
        return [
            _item(
                rule,
                "max_far",
                "Maximum residential floor area ratio (hillside)",
                None,
                "FAR",
                f"No band covers {fmt(site.average_slope_pct)}% slope: {table}",
            )
        ]
    ratio = band["ratio"]
    items = [
        _item(
            rule,
            "max_far",
            "Maximum residential floor area ratio (hillside)",
            ratio,
            "FAR",
            f"{fmt(ratio)} x lot area at {fmt(site.average_slope_pct)}% average slope",
        )
    ]
    if site.lot_area_sqft is not None:
        rfa = ratio * site.lot_area_sqft
        items.append(
            _item(
                rule,
                "max_rfa_sqft",
                "Maximum residential floor area (hillside)",
                _round(rfa),
                "sq ft",
                f"{fmt(ratio)} x {fmt(site.lot_area_sqft, 'sq ft')} = {fmt(_round(rfa), 'sq ft')}",
            )
        )
    else:
        items.append(
            _item(
                rule,
                "max_rfa_sqft",
                "Maximum residential floor area (hillside)",
                None,
                "sq ft",
                f"{fmt(ratio)} x lot area (lot area unknown)",
            )
        )
    return items


def _produce_lot_coverage(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    max_pct = rule.params.get("max_pct")
    text = f"{fmt(max_pct)}% of lot area"
    if site.lot_area_sqft is not None:
        text += f" ({fmt(_round(max_pct / 100 * site.lot_area_sqft), 'sq ft')})"
    return [_item(rule, "max_lot_coverage_pct", "Maximum lot coverage", max_pct, "%", text)]


def _produce_open_space(
    rule: Rule, _zone: ParsedZone, _site: SiteFacts, ctx: Context
) -> list[EnvelopeItem]:
    params = rule.params
    min_units = params.get("min_units", 6)
    per = params.get("per_unit_sqft", {})
    rates = f"{fmt(per.get('lt3'))} sq ft per unit with fewer than 3 habitable rooms, {fmt(per.get('eq3'))} with 3, {fmt(per.get('gt3'))} with more than 3"
    units = ctx.get("max_units")
    if units is None:
        return [
            _item(
                rule,
                "open_space_sqft",
                "Usable open space",
                None,
                "sq ft",
                f"Required for buildings with {min_units}+ units: {rates}",
            )
        ]
    if units < min_units:
        return [
            _item(
                rule,
                "open_space_sqft",
                "Usable open space",
                0,
                "sq ft",
                f"Not required below {min_units} units (base density allows {units})",
                f"Standards: {rates}.",
            )
        ]
    low = per.get("lt3", 0) * units
    high = per.get("gt3", 0) * units
    return [
        _item(
            rule,
            "open_space_sqft",
            "Usable open space",
            _round(low),
            "sq ft",
            f"{fmt(_round(low), 'sq ft')} to {fmt(_round(high), 'sq ft')} for {units} units ({rates})",
            "Lower figure assumes every unit has fewer than 3 habitable rooms.",
        )
    ]


def _produce_parking(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, ctx: Context
) -> list[EnvelopeItem]:
    params = rule.params
    exempt = params.get("ab2097_transit_exemption")
    per_dwelling = params.get("spaces_per_dwelling")
    if exempt and site.near_major_transit is True:
        base = (
            f"LAMC would require {fmt(per_dwelling)} covered space(s) per dwelling"
            if per_dwelling
            else "LAMC minimums by habitable rooms do not apply"
        )
        return [
            _item(
                rule,
                "parking_spaces",
                "Minimum parking",
                0,
                "spaces",
                f"No minimum - within 1/2 mile of a major transit stop (AB 2097, Gov. Code 65863.2); {base}",
            )
        ]
    transit_note = (
        "If the site is within 1/2 mile of a major transit stop, AB 2097 (Gov. Code 65863.2) removes the minimum."
        if exempt and site.near_major_transit is None
        else None
    )
    if per_dwelling is not None:
        covered = " covered" if params.get("covered") else ""
        return [
            _item(
                rule,
                "parking_spaces",
                "Minimum parking",
                per_dwelling,
                "spaces",
                f"{fmt(per_dwelling)}{covered} spaces per single-family dwelling",
                transit_note,
            )
        ]
    rates = params.get("per_unit_by_habitable_rooms", {})
    text = f"{fmt(rates.get('lt3'))} space per unit with fewer than 3 habitable rooms, {fmt(rates.get('eq3'))} with 3, {fmt(rates.get('gt3'))} with more than 3"
    units = ctx.get("max_units")
    if units is not None:
        low, high = rates.get("lt3", 0) * units, rates.get("gt3", 0) * units
        return [
            _item(
                rule,
                "parking_spaces",
                "Minimum parking",
                _round(low),
                "spaces",
                f"{fmt(_round(low))} to {fmt(_round(high))} spaces for {units} units ({text})",
                transit_note,
            )
        ]
    return [_item(rule, "parking_spaces", "Minimum parking", None, "spaces", text, transit_note)]


def _produce_adu(
    rule: Rule, _zone: ParsedZone, site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    params = rule.params
    max_sqft = params.get("max_detached_sqft", 1200)
    by_right = params.get("by_right_sqft", 800)
    height, why = adu_height_limit(params, site.near_major_transit, "detached")
    height_text = f"{fmt(height, 'ft')} ({why})"
    if site.near_major_transit is None and params.get("max_height_near_transit_ft"):
        height_text += f"; {fmt(params['max_height_near_transit_ft'], 'ft')} within 1/2 mile of major transit or on a lot with a multistory multifamily dwelling"
    setback = params.get("side_rear_setback_ft", 4)
    jadu = params.get("jadu_max_sqft", 500)
    parking_note = (
        "No ADU parking may be required within 1/2 mile of public transit; otherwise at most 1 space per ADU."
        if params.get("no_parking_near_transit")
        else None
    )
    return [
        _item(
            rule,
            "adu_max_sqft",
            "ADU maximum floor area",
            max_sqft,
            "sq ft",
            f"Up to {fmt(max_sqft, 'sq ft')} detached; an {fmt(by_right, 'sq ft')} ADU must be allowed regardless of floor-area or coverage limits",
        ),
        _item(rule, "adu_height_ft", "ADU maximum height", _round(height), "ft", height_text),
        _item(
            rule,
            "adu_setback_ft",
            "ADU side and rear setbacks",
            setback,
            "ft",
            f"{fmt(setback, 'ft')} side and rear",
            parking_note,
        ),
        _item(
            rule,
            "jadu_max_sqft",
            "Junior ADU maximum floor area",
            jadu,
            "sq ft",
            f"{fmt(jadu, 'sq ft')} within the existing or proposed single-family dwelling",
        ),
    ]


def _produce_informational(
    rule: Rule, _zone: ParsedZone, _site: SiteFacts, _ctx: Context
) -> list[EnvelopeItem]:
    key = rule.params.get("key", f"info_{rule.id.replace('.', '_')}")
    return [_item(rule, key, rule.title, None, None, rule.params.get("summary", rule.explanation))]


_PRODUCERS: dict[str, Producer] = {
    "min_lot_area": _produce_min_lot_area,
    "max_density": _produce_max_density,
    "max_height": _produce_max_height,
    "min_setback": _produce_min_setback,
    "max_rfa_ratio": _produce_max_rfa_ratio,
    "max_rfa_hillside_slope_band": _produce_rfa_hillside,
    "max_lot_coverage": _produce_lot_coverage,
    "min_open_space": _produce_open_space,
    "min_parking": _produce_parking,
    "adu_allowance": _produce_adu,
    "informational": _produce_informational,
}

#: Checks whose items depend on ``ctx["max_units"]`` are produced after density.
_PRODUCE_ORDER = ("max_density",)


def envelope_items_for_rule(
    rule: Rule, parsed_zone: ParsedZone, site: SiteFacts, ctx: Context | None = None
) -> list[EnvelopeItem]:
    """Produce the envelope rows for one rule (no de-duplication)."""
    producer = _PRODUCERS.get(rule.check)
    if producer is None:
        return []
    return producer(rule, parsed_zone, site, ctx if ctx is not None else {})


def _sort_key(item: EnvelopeItem) -> tuple[int, str]:
    try:
        return KEY_ORDER.index(item.key), item.key
    except ValueError:
        return len(KEY_ORDER), item.key


def build_envelope(pack: RulePack, parsed_zone: ParsedZone, site: SiteFacts) -> Envelope:
    """Build the development envelope for ``parsed_zone`` on ``site`` from ``pack``."""
    rules = [
        r
        for r in applicable_rules(pack, parsed_zone, site)
        if r.category not in _SECTION_CATEGORIES
    ]
    rules.sort(key=lambda r: 0 if r.check in _PRODUCE_ORDER else 1)
    ctx: Context = {}
    candidates: dict[str, list[tuple[Rule, EnvelopeItem]]] = defaultdict(list)
    for rule in rules:
        for item in envelope_items_for_rule(rule, parsed_zone, site, ctx):
            candidates[item.key].append((rule, item))
    items: list[EnvelopeItem] = []
    for _key, cands in candidates.items():
        best_rule, best_item = max(cands, key=lambda rc: rc[0].applies_to.specificity())
        if len(cands) > 1:
            others = ", ".join(r.id for r, _ in cands if r is not best_rule)
            note = f"Supersedes {others} for this site."
            best_item = best_item.model_copy(
                update={"notes": "\n".join(n for n in (best_item.notes, note) if n)}
            )
        items.append(best_item)
    items.sort(key=_sort_key)
    return Envelope(
        zone_class=parsed_zone.zone_class,
        rules_pack=pack.pack_id,
        rules_version=pack.version,
        effective_date=pack.effective_date,
        items=items,
    )


# --------------------------------------------------------------------------- SB 9 and ADU helpers


def _rule_by_category(pack: RulePack, category: str, zone_class: str | None = None) -> Rule | None:
    for rule in pack.rules:
        if rule.category == category and (
            zone_class is None or zone_class in rule.applies_to.zones
        ):
            return rule
    return None


#: Site exclusions the screen evaluates from mapped layers, in the order they are tested.
SB9_SCREENED_EXCLUSIONS: tuple[str, ...] = (
    "historic district / resource",
    "very high fire hazard",
    "earthquake fault zone",
    "FEMA flood hazard area",
    "coastal zone",
)


def sb9_summary(pack: RulePack | None = None) -> str | None:
    """The pack's one-paragraph SB 9 summary (``params.summary`` of the ``sb9`` rule), if any."""
    rule = _rule_by_category(pack or default_pack(), "sb9")
    if rule is None:
        return None
    return str(rule.params.get("summary") or rule.explanation)


def sb9_eligibility(
    parsed_zone: ParsedZone, site: SiteFacts, pack: RulePack | None = None
) -> tuple[Sb9Eligibility, list[str], Citation]:
    """Deterministic SB 9 screen (Gov. Code 65852.21 two-unit development / 66411.7 urban lot split).

    Returns ``(eligibility, reasons, citation)``. ``not_applicable`` outside single-family zones;
    ``unlikely`` for historic districts / designated resources (an exclusion); ``conditional`` when
    a hazard overlay requires mitigation, standards or certification (VHFHSZ, Alquist-Priolo, FEMA
    flood hazard area) or a coastal permit is needed; otherwise ``likely``. Only the exclusions in
    :data:`SB9_SCREENED_EXCLUSIONS` are evaluated from mapped layers; farmland, wetland,
    hazardous-waste and tenancy conditions are not. This is a pre-check, not a determination.
    """
    pack = pack or default_pack()
    rule = _rule_by_category(pack, "sb9")
    citation = (
        rule.citation
        if rule
        else Citation(
            code="Gov. Code",
            section="65852.21",
            title="Two-unit housing developments (SB 9)",
            url="https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=GOV&sectionNum=65852.21",
        )
    )
    reasons: list[str] = []
    in_zone = rule is not None and parsed_zone.zone_class in rule.applies_to.zones
    if not in_zone or parsed_zone.zone_family not in SINGLE_FAMILY_FAMILIES:
        reasons.append(
            f"SB 9 applies only in single-family residential zones; {parsed_zone.zone_class or 'this zone'} is not one."
        )
        return "not_applicable", reasons, citation

    eligibility: Sb9Eligibility = "likely"
    if site.hpoz:
        eligibility = "unlikely"
        reasons.append(
            "Parcel is in a Historic Preservation Overlay Zone (historic district), which SB 9 excludes."
        )
    if site.historic_resource:
        eligibility = "unlikely"
        reasons.append(
            "Parcel is a designated historic resource (e.g. Historic-Cultural Monument), which SB 9 excludes."
        )
    if site.vhfhsz:
        if eligibility == "likely":
            eligibility = "conditional"
        reasons.append(
            "Very High Fire Hazard Severity Zone: SB 9 allows the project only if fire hazard mitigation standards are met."
        )
    if site.alquist_priolo:
        if eligibility == "likely":
            eligibility = "conditional"
        reasons.append(
            "Alquist-Priolo earthquake fault zone: allowed only if the development meets the applicable fault-rupture standards."
        )
    if site.flood_zone:
        if eligibility == "likely":
            eligibility = "conditional"
        reasons.append(
            "FEMA Special Flood Hazard Area / regulatory floodway: SB 9 allows the project only with the flood-hazard certification or floodway standards in Gov. Code 65913.4(a)(6)(G)-(H)."
        )
    if site.coastal_zone:
        if eligibility == "likely":
            eligibility = "conditional"
        reasons.append(
            "Coastal Zone: SB 9 does not waive the Coastal Act; a coastal development permit is still required."
        )
    if site.liquefaction:
        reasons.append(
            "Liquefaction zone: not an SB 9 exclusion, but geotechnical requirements apply at plan check."
        )
    if site.lot_area_sqft is not None and site.lot_area_sqft < 2400:
        reasons.append(
            f"Lot ({fmt(site.lot_area_sqft, 'sq ft')}) is too small for an urban lot split (each resulting lot must be at least 1,200 sq ft); a two-unit development may still be possible."
        )
    if eligibility == "likely":
        reasons.append(
            "Single-family zone; none of the screened exclusions ("
            + ", ".join(SB9_SCREENED_EXCLUSIONS)
            + ") is mapped on this parcel. Farmland, wetland and hazardous-waste exclusions are not screened, "
            "and the tenancy, Ellis Act, demolition (25% exterior-wall) and owner-occupancy conditions still apply."
        )
    return eligibility, reasons, citation


def adu_allowances(
    parsed_zone: ParsedZone, site: SiteFacts, pack: RulePack | None = None
) -> list[EnvelopeItem]:
    """Return the ADU / JADU envelope rows for ``parsed_zone`` (empty list when none apply)."""
    pack = pack or default_pack()
    items: list[EnvelopeItem] = []
    for rule in applicable_rules(pack, parsed_zone, site):
        if rule.category == "adu":
            items.extend(envelope_items_for_rule(rule, parsed_zone, site))
    return items
