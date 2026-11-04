"""Turn ``SiteLookup`` overlays into the ordered report flags, and flags into ``SiteFacts``.

Every flag key the catalogue knows is emitted: ``yes`` when a polygon of that dataset intersects
the parcel, ``no`` when the dataset is loaded and nothing intersects, ``unknown`` when the running
store has not loaded the dataset. Explanations are deterministic text written for an
architect/owner; the citations point at the governing LAMC / state code section.

Citation sections for the flags below were written from the authors' knowledge of the LAMC and
state codes and could not be checked against the live code text from the build environment
(American Legal and leginfo are unreachable there); treat them like the rule pack's
``needs_verification`` entries until a developer confirms them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lapc_geo import SiteLookup
from lapc_geo.catalog import Catalog
from lapc_rules import Citation, SiteFacts

from ..schemas import AduSection, Flag, FlagStatus, Sb9Section, Severity

LAMC_URL = "https://codelibrary.amlegal.com/codes/los_angeles/latest/lamc/0-0-0-129640"
LABC_URL = "https://codelibrary.amlegal.com/codes/los_angeles/latest/lamc/0-0-0-1"
LAAC_URL = "https://codelibrary.amlegal.com/codes/los_angeles/latest/laac/0-0-0-1"


def _leginfo(law_code: str, section: str) -> str:
    return (
        "https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml"
        f"?lawCode={law_code}&sectionNum={section}"
    )


def _lamc(section: str, title: str, url: str = LAMC_URL) -> Citation:
    return Citation(code="LAMC", section=section, title=title, url=url)


#: Flag keys in the order the report lists them (contract section 2 list, then extras).
FLAG_ORDER: tuple[str, ...] = (
    "hillside_area",
    "hcr",
    "vhfhsz",
    "alquist_priolo",
    "fault_rupture_study_area",
    "liquefaction",
    "landslide",
    "hpoz",
    "historic_resource",
    "specific_plan",
    "coastal_zone",
    "cpio",
    "ico",
    "major_transit_stop",
    "flood_zone",
    "methane_zone",
    "oil_field",
    "rent_stabilization",
    "community_plan_area",
    "council_district",
    "city_boundary",
)

COMPUTED_SOURCE = "computed"


@dataclass(frozen=True)
class FlagSpec:
    """Static text for one flag key. ``{name}`` in the templates is the overlay's name."""

    label: str
    severity: Severity
    explanation_yes: str
    explanation_no: str
    impact: str
    citation: Citation | None = None
    explanation_unknown: str = (
        "The {label} layer is not loaded in the current data store, so this flag could not be "
        "evaluated. Check ZIMAS (zimas.lacity.org) for this parcel."
    )
    #: Attribute names (as published by the GIS layer) copied into the flag's ``attributes``.
    attribute_keys: tuple[str, ...] = field(default_factory=tuple)


FLAG_SPECS: dict[str, FlagSpec] = {
    "hillside_area": FlagSpec(
        label="Hillside Area (Baseline Hillside Ordinance)",
        severity="caution",
        explanation_yes=(
            "This parcel is inside the City's mapped Hillside Area, so the Baseline Hillside "
            "Ordinance governs instead of the flat-land Baseline Mansionization rules. House size "
            "is set by a slope-banded floor-area table, height is measured as an envelope over the "
            "natural grade, and grading, retaining walls and street access are regulated."
        ),
        explanation_no=(
            "The parcel is outside the mapped Hillside Area; the regular (Baseline Mansionization) "
            "single-family standards apply."
        ),
        impact=(
            "Expect a slope analysis stamped by a surveyor or engineer, smaller allowable floor "
            "area on steep lots, hillside height measurement, grading and haul-route limits, and "
            "possible fire-department access requirements (substandard hillside streets)."
        ),
        citation=_lamc(
            "12.21 C.10",
            "Hillside Area Development Standards (Baseline Hillside Ordinance); 'Hillside Area' defined in LAMC 12.03",
        ),
    ),
    "hcr": FlagSpec(
        label="Hillside Construction Regulation (HCR) district",
        severity="caution",
        explanation_yes=(
            "The zone string carries the -HCR suffix: the parcel is in a Hillside Construction "
            "Regulation supplemental use district, which layers extra grading, hauling and "
            "construction-management rules on top of the Baseline Hillside Ordinance."
        ),
        explanation_no="The zone string has no -HCR suffix; no Hillside Construction Regulation district applies.",
        impact=(
            "Caps on grading quantities and import/export, haul-route approval, limits on floor "
            "area beyond the BHO, and construction-management conditions; plan for a longer review."
        ),
        citation=_lamc("13.20", "HCR Hillside Construction Regulation Supplemental Use District"),
    ),
    "vhfhsz": FlagSpec(
        label="Very High Fire Hazard Severity Zone",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a Very High Fire Hazard Severity Zone (class: {name}). New "
            "construction must meet the wildland-urban interface standards of Building Code "
            "Chapter 7A (ignition-resistant exterior walls, roofing, vents, windows and decks) and "
            "the Fire Department's brush-clearance and fuel-modification requirements."
        ),
        explanation_no="The parcel is outside the mapped Very High Fire Hazard Severity Zones.",
        impact=(
            "Chapter 7A materials and assemblies, a fuel-modification plan reviewed by LAFD for new "
            "structures, annual brush clearance, and possible limits on SB 9 projects unless "
            "mitigation standards are met."
        ),
        citation=_lamc(
            "91.7A / 57.4908",
            "Materials and Construction Methods for Exterior Wildfire Exposure (Chapter 7A); Fire Code brush clearance and fuel modification",
            LABC_URL,
        ),
        attribute_keys=("HAZ_CLASS",),
    ),
    "alquist_priolo": FlagSpec(
        label="Alquist-Priolo Earthquake Fault Zone",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a State-designated Alquist-Priolo Earthquake Fault Zone ({name}). "
            "Before a permit for a new structure for human occupancy is issued, a geologic "
            "fault-rupture investigation by a licensed geologist must show the building will not "
            "sit across an active fault trace (typically a 50-foot setback from the trace)."
        ),
        explanation_no="The parcel is outside the State's Alquist-Priolo Earthquake Fault Zones.",
        impact=(
            "A fault investigation report (trenching may be required) reviewed by LADBS Grading "
            "Division, possible building setbacks from a fault trace, and SB 9 only if the "
            "fault-rupture standards are met."
        ),
        citation=Citation(
            code="Pub. Res. Code",
            section="2621-2630",
            title="Alquist-Priolo Earthquake Fault Zoning Act (enforced through LAMC 91.1803 geotechnical investigations)",
            url=_leginfo("PRC", "2621"),
        ),
        attribute_keys=("NAME",),
    ),
    "fault_rupture_study_area": FlagSpec(
        label="Fault Rupture Study Area (City of Los Angeles)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a City-designated Fault Rupture Study Area ({name}), a buffer "
            "around faults the City considers potentially active but not yet zoned by the State. "
            "LADBS requires a site-specific fault investigation before permitting new habitable "
            "buildings or significant additions."
        ),
        explanation_no="The parcel is outside the City's Fault Rupture Study Areas.",
        impact=(
            "Geologic fault investigation and LADBS Grading Division review before plan check "
            "can proceed; possible setbacks from any fault found."
        ),
        citation=_lamc(
            "91.1803",
            "Geotechnical Investigations (LADBS fault-rupture study requirements, see Information Bulletin P/BC)",
            LABC_URL,
        ),
        attribute_keys=("NAME",),
    ),
    "liquefaction": FlagSpec(
        label="Liquefaction Zone (Seismic Hazard Zone)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a State Seismic Hazard Zone for liquefaction, where saturated "
            "soils may lose strength in an earthquake. A geotechnical report addressing "
            "liquefaction is required for new buildings and most additions."
        ),
        explanation_no="The parcel is outside the mapped liquefaction hazard zones.",
        impact=(
            "Soils/geotechnical report with liquefaction analysis, possibly deeper foundations or "
            "ground improvement, and LADBS Grading Division review."
        ),
        citation=Citation(
            code="Pub. Res. Code",
            section="2690-2699.6",
            title="Seismic Hazards Mapping Act (enforced through LAMC 91.1803 geotechnical investigations)",
            url=_leginfo("PRC", "2690"),
        ),
        attribute_keys=("ZONE",),
    ),
    "landslide": FlagSpec(
        label="Landslide Zone (Seismic Hazard Zone)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a State Seismic Hazard Zone for earthquake-induced landslides. "
            "A geotechnical report addressing slope stability is required for new buildings and "
            "most additions."
        ),
        explanation_no="The parcel is outside the mapped landslide hazard zones.",
        impact=(
            "Geotechnical report with slope-stability analysis, possible setbacks from slopes, "
            "specialized foundations or retaining structures, and LADBS Grading Division review."
        ),
        citation=Citation(
            code="Pub. Res. Code",
            section="2690-2699.6",
            title="Seismic Hazards Mapping Act (enforced through LAMC 91.1803 geotechnical investigations)",
            url=_leginfo("PRC", "2690"),
        ),
        attribute_keys=("ZONE",),
    ),
    "hpoz": FlagSpec(
        label="Historic Preservation Overlay Zone (HPOZ)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside the {name} Historic Preservation Overlay Zone. Exterior work "
            "visible from the street is reviewed against the HPOZ Preservation Plan by the Office "
            "of Historic Resources or the HPOZ Board; most projects need a Certificate of "
            "Appropriateness (or Compatibility for new construction) before LADBS can issue a permit."
        ),
        explanation_no="The parcel is not inside a Historic Preservation Overlay Zone.",
        impact=(
            "Add HPOZ review time and design constraints (materials, massing, setbacks matching "
            "the block), limited demolition, and SB 9 is not available inside a historic district."
        ),
        citation=_lamc("12.20.3", "Historic Preservation Overlay Zone"),
        attribute_keys=("NAME", "ORDINANCE"),
    ),
    "historic_resource": FlagSpec(
        label="Designated historic resource (HCM / HistoricPlacesLA)",
        severity="caution",
        explanation_yes=(
            "The parcel is (or contains) a designated historic resource: {name}. Alterations, "
            "additions and demolition are reviewed by the Cultural Heritage Commission under the "
            "Cultural Heritage Ordinance, and the project is a CEQA historical-resource question "
            "rather than a routine exemption."
        ),
        explanation_no="No designated Historic-Cultural Monument or listed historic resource is mapped on this parcel.",
        impact=(
            "Office of Historic Resources / Cultural Heritage Commission review, objection "
            "periods and possible delay of demolition permits, CEQA analysis, and SB 9 is not "
            "available for a designated historic resource."
        ),
        citation=Citation(
            code="LAAC",
            section="22.171",
            title="Cultural Heritage Ordinance (Historic-Cultural Monuments); CEQA Pub. Res. Code 21084.1",
            url=LAAC_URL,
        ),
        attribute_keys=("NAME", "HCM_NUMBER"),
    ),
    "specific_plan": FlagSpec(
        label="Specific Plan",
        severity="caution",
        explanation_yes=(
            "The parcel is inside the {name} Specific Plan area. Specific plans carry their own "
            "development standards (height, density, setbacks, design, parking) that override the "
            "base zone where they differ, and most projects need a Project Permit Compliance "
            "determination from City Planning before building permits."
        ),
        explanation_no="The parcel is not inside a Specific Plan area.",
        impact=(
            "Read the specific plan's standards alongside the zone's; add a Project Permit "
            "Compliance (or exemption) case with City Planning, which takes weeks to months."
        ),
        citation=_lamc("11.5.7", "Specific Plan Procedures (Project Permit Compliance)"),
        attribute_keys=("SP_NAME", "ORDINANCE"),
    ),
    "coastal_zone": FlagSpec(
        label="California Coastal Zone",
        severity="caution",
        explanation_yes=(
            "The parcel is inside the California Coastal Zone ({name}). Development needs a "
            "Coastal Development Permit: in the dual-permit area (seaward of the appealable "
            "line) both the City and the California Coastal Commission issue permits; in the "
            "single-permit area the City issues it, appealable to the Commission."
        ),
        explanation_no="The parcel is outside the California Coastal Zone.",
        impact=(
            "Coastal Development Permit (City Planning, plus the Coastal Commission in the dual "
            "jurisdiction), Mello Act affordable-housing review for residential projects, and "
            "SB 9 does not waive the Coastal Act."
        ),
        citation=_lamc("12.20.2", "Coastal Development Permits (Pub. Res. Code 30600 et seq.)"),
        attribute_keys=("NAME", "PERMIT_JURISDICTION"),
    ),
    "cpio": FlagSpec(
        label="Community Plan Implementation Overlay (CPIO)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside the {name} Community Plan Implementation Overlay. CPIO "
            "subareas set tailored standards (height, floor area, design, use) that supplement or "
            "replace the base zone, and projects need a CPIO administrative clearance or "
            "adjustment from City Planning."
        ),
        explanation_no="The parcel is not inside a Community Plan Implementation Overlay.",
        impact="CPIO subarea standards govern where they differ from the zone; add a City Planning clearance step.",
        citation=_lamc("13.14", "Community Plan Implementation Overlay District"),
        attribute_keys=("NAME", "SUBAREA"),
    ),
    "ico": FlagSpec(
        label="Interim Control Ordinance (ICO)",
        severity="caution",
        explanation_yes=(
            "The parcel is inside the area of an Interim Control Ordinance ({name}). An ICO "
            "temporarily restricts or prohibits certain permits (often demolition, new "
            "construction or specific uses) while the City prepares permanent regulations."
        ),
        explanation_no="No Interim Control Ordinance is mapped on this parcel.",
        impact=(
            "Read the ordinance text: the project may be prohibited, limited, or require a "
            "hardship exemption from the City Council until the ICO expires."
        ),
        citation=_lamc("12.32", "Land Use Legislative Actions (interim control ordinances)"),
        attribute_keys=("NAME", "ORDINANCE"),
    ),
    "major_transit_stop": FlagSpec(
        label="Within 1/2 mile of a major transit stop (AB 2097)",
        severity="info",
        explanation_yes=(
            "The parcel is within half a mile of a major transit stop ({name}). Under AB 2097 "
            "the City may not impose minimum automobile parking on residential or commercial "
            "projects here, and detached ADUs may be 18 feet tall."
        ),
        explanation_no=(
            "The parcel is not within half a mile of a mapped major transit stop; the LAMC "
            "minimum parking requirements apply."
        ),
        impact=(
            "No required parking (you may still build it); taller detached ADUs; better odds for "
            "density-bonus and TOC incentives on multi-family lots."
        ),
        citation=Citation(
            code="Gov. Code",
            section="65863.2",
            title="Minimum automobile parking requirements near transit (AB 2097)",
            url=_leginfo("GOV", "65863.2"),
        ),
        attribute_keys=("TYPE",),
    ),
    "flood_zone": FlagSpec(
        label="FEMA Special Flood Hazard Area",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a FEMA-mapped flood zone ({name}). Buildings must meet the "
            "City's flood-hazard management regulations: elevated lowest floors, flood-resistant "
            "materials and an elevation certificate; flood insurance is required for mortgages."
        ),
        explanation_no="The parcel is outside FEMA's Special Flood Hazard Areas.",
        impact="Elevated floor levels, floodproofing, an elevation certificate and Bureau of Engineering review.",
        citation=_lamc(
            "Ord. 172,081",
            "Specific Plan for the Management of Flood Hazards (FEMA NFIP compliance)",
            LABC_URL,
        ),
        attribute_keys=("FLD_ZONE", "ZONE_SUBTY"),
    ),
    "methane_zone": FlagSpec(
        label="Methane Zone / Methane Buffer Zone",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a City {name}. New buildings must follow the Methane Seepage "
            "Regulations: site testing for methane, and depending on the measured level, "
            "vent systems, impervious membranes and gas-detection alarms under the building."
        ),
        explanation_no="The parcel is outside the City's Methane and Methane Buffer Zones.",
        impact="Methane testing report and mitigation system design (Division 71), adding cost under the slab.",
        citation=_lamc("91.7104", "Methane Seepage Regulations (Division 71)", LABC_URL),
        attribute_keys=("METHANE_ZONE",),
    ),
    "oil_field": FlagSpec(
        label="Oil field area",
        severity="caution",
        explanation_yes=(
            "The parcel is inside a mapped oil field ({name}). Abandoned wells may exist on or "
            "near the site; CalGEM well records must be checked and any well on the lot must be "
            "located and, if needed, re-abandoned before building over it."
        ),
        explanation_no="The parcel is not inside a mapped oil field area.",
        impact="CalGEM construction-site well review, possible methane mitigation and well re-abandonment.",
        citation=Citation(
            code="Pub. Res. Code",
            section="3208.1",
            title="Wells on construction sites (CalGEM review); City Oil Drilling District rules in LAMC 13.01",
            url=_leginfo("PRC", "3208.1"),
        ),
        attribute_keys=("NAME",),
    ),
    "rent_stabilization": FlagSpec(
        label="Rent Stabilization Ordinance (RSO) property",
        severity="caution",
        explanation_yes=(
            "The property is registered under the City's Rent Stabilization Ordinance. "
            "Demolition or removal of RSO units triggers tenant relocation payments, "
            "replacement-unit obligations and Ellis Act procedures."
        ),
        explanation_no="The property is not registered as rent stabilized.",
        impact="Tenant protections and replacement requirements constrain demolition and conversion.",
        citation=_lamc("151.00", "Rent Stabilization Ordinance"),
    ),
    "community_plan_area": FlagSpec(
        label="Community Plan Area",
        severity="info",
        explanation_yes=(
            "The parcel is in the {name} Community Plan Area. The community plan sets the "
            "general plan land-use designation and may carry footnotes or a Community Plan "
            "Implementation Overlay that modify what the zone allows."
        ),
        explanation_no="No community plan area is mapped for this parcel.",
        impact="Check the plan's land-use designation and footnotes for height or density limits beyond the zone.",
        citation=_lamc("11.5.6", "Community Plans (General Plan land use element)"),
        attribute_keys=("NAME",),
    ),
    "council_district": FlagSpec(
        label="Council District",
        severity="info",
        explanation_yes="The parcel is in Council District {name}. Discretionary cases are heard with the district office's involvement.",
        explanation_no="No council district is mapped for this parcel.",
        impact="Informational: contact the council office early for discretionary approvals.",
        citation=None,
        attribute_keys=("DISTRICT", "NAME"),
    ),
    "city_boundary": FlagSpec(
        label="Inside the City of Los Angeles",
        severity="info",
        explanation_yes=(
            "The parcel is inside the City of Los Angeles, so the Los Angeles Municipal Code "
            "and this rule pack apply."
        ),
        explanation_no="The parcel is outside the City of Los Angeles; LAMC rules do not apply.",
        impact="LADBS and Los Angeles City Planning are the permitting agencies.",
        citation=None,
    ),
}


def _default_spec(key: str, label: str) -> FlagSpec:
    return FlagSpec(
        label=label,
        severity="info",
        explanation_yes=f"The parcel intersects the {label} layer ({{name}}).",
        explanation_no=f"The parcel does not intersect the {label} layer.",
        impact="Review the layer's documentation for what it changes for your project.",
    )


def _overlay_name(hits: list[Any]) -> str | None:
    names = [h.name for h in hits if h.name]
    if not names:
        return None
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return ", ".join(seen)


def _attributes(hits: list[Any], spec: FlagSpec) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not hits:
        return out
    primary = hits[0]
    for attr in spec.attribute_keys:
        if attr in primary.attributes and primary.attributes[attr] is not None:
            out[attr] = primary.attributes[attr]
    out["area_fraction"] = round(sum(h.area_fraction for h in hits), 4)
    if primary.name is not None:
        out["name"] = _overlay_name(hits)
    if len(hits) > 1:
        out["feature_count"] = len(hits)
    return out


def flag_for(
    key: str, status: FlagStatus, hits: list[Any], spec: FlagSpec, dataset_key: str
) -> Flag:
    """Build one :class:`Flag` from the hits of ``dataset_key`` and its static spec."""
    name = _overlay_name(hits) or "unnamed"
    if status == "yes":
        explanation = spec.explanation_yes.format(name=name, label=spec.label)
        severity = spec.severity
    elif status == "no":
        explanation = spec.explanation_no.format(name=name, label=spec.label)
        severity = "info"
    else:
        explanation = spec.explanation_unknown.format(name=name, label=spec.label)
        severity = "info"
    return Flag(
        key=key,
        label=spec.label,
        status=status,
        severity=severity,
        explanation=explanation,
        impact=spec.impact,
        source_dataset=dataset_key,
        attributes=_attributes(hits, spec),
        citation=spec.citation,
    )


def build_flags(lookup: SiteLookup, catalog: Catalog) -> list[Flag]:
    """One flag per catalogue flag key, in :data:`FLAG_ORDER`, then any extra catalogue keys."""
    by_key = {d.flag_key: d for d in catalog.flagged if d.flag_key}
    ordered = [k for k in FLAG_ORDER if k in by_key] + sorted(set(by_key) - set(FLAG_ORDER))
    flags: list[Flag] = []
    for key in ordered:
        dataset = by_key[key]
        hits = [o for o in lookup.overlays if o.dataset_key == dataset.key]
        if dataset.role == "boundary":
            # lookup_site already rejected points outside the City; the flag only says whether
            # that check could run.
            status: FlagStatus = "yes" if dataset.key in lookup.loaded_datasets else "unknown"
        else:
            status = lookup.flag_status(dataset.key)
        spec = FLAG_SPECS.get(key) or _default_spec(key, dataset.title)
        flags.append(flag_for(key, status, hits, spec, dataset.key))
    return flags


def computed_flags(sb9: Sb9Section, adu: AduSection) -> list[Flag]:
    """The ``sb9`` and ``adu`` flags the contract adds to the overlay flags."""
    sb9_status: FlagStatus = "no" if sb9.eligibility in ("unlikely", "not_applicable") else "yes"
    sb9_severity: Severity = (
        "info" if sb9.eligibility in ("likely", "not_applicable") else "caution"
    )
    sb9_flag = Flag(
        key="sb9",
        label="SB 9 two-unit development / urban lot split",
        status=sb9_status,
        severity=sb9_severity,
        explanation=" ".join(sb9.reasons) or f"SB 9 eligibility: {sb9.eligibility}.",
        impact={
            "likely": "A second primary unit and/or a ministerial lot split are likely available on top of base zoning.",
            "conditional": "SB 9 is available only if the hazard or coastal conditions listed are satisfied.",
            "unlikely": "SB 9 is excluded for this parcel; use base zoning and ADU allowances instead.",
            "not_applicable": "SB 9 applies only to single-family zones; this zone uses its own density rules.",
        }[sb9.eligibility],
        source_dataset=COMPUTED_SOURCE,
        attributes={"eligibility": sb9.eligibility},
        citation=sb9.citation,
    )
    adu_flag = Flag(
        key="adu",
        label="Accessory dwelling unit allowed",
        status="yes" if adu.allowed else "no",
        severity="info",
        explanation=(
            "State ADU law and LAMC 12.22 A.33 allow at least one accessory dwelling unit (and a "
            "junior ADU on single-family lots) in addition to the base density."
            if adu.allowed
            else "The rule pack has no ADU allowance for this zone; ADUs are still permitted by "
            "state law on any lot with residential use, so verify with LADBS."
        ),
        impact=" ".join(adu.notes)
        if adu.notes
        else "ADU rows in the envelope list the size, height and setback allowances.",
        source_dataset=COMPUTED_SOURCE,
        attributes={"item_count": len(adu.items)},
        citation=adu.citation,
    )
    return [sb9_flag, adu_flag]


def _flag_map(flags: list[Flag]) -> dict[str, Flag]:
    return {f.key: f for f in flags}


def _is_yes(flags: dict[str, Flag], key: str) -> bool:
    flag = flags.get(key)
    return flag is not None and flag.status == "yes"


def _name_if_yes(flags: dict[str, Flag], key: str) -> str | None:
    flag = flags.get(key)
    if flag is None or flag.status != "yes":
        return None
    name = flag.attributes.get("name")
    return str(name) if name else flag.label


def site_facts_from(lookup: SiteLookup, flags: list[Flag]) -> SiteFacts:
    """Derive the ``lapc_rules.SiteFacts`` for the envelope from the parcel and the flags.

    ``near_major_transit`` is ``None`` (unknown) when the transit layer is not loaded, so the
    rules engine reports the AB 2097 note instead of deciding. Boolean hazards (including the
    FEMA flood zone, an SB 9 condition) are ``True`` only for status ``yes``; ``unknown`` stays
    ``False`` and the report's "Not evaluated" warning covers the gap.
    """
    by_key = _flag_map(flags)
    transit = by_key.get("major_transit_stop")
    near_transit: bool | None
    if transit is None or transit.status == "unknown":
        near_transit = None
    else:
        near_transit = transit.status == "yes"
    parcel = lookup.parcel
    return SiteFacts(
        lot_area_sqft=parcel.lot_area_sqft,
        lot_width_ft=parcel.lot_width_ft,
        lot_depth_ft=parcel.lot_depth_ft,
        hillside_area=_is_yes(by_key, "hillside_area"),
        hcr=_is_yes(by_key, "hcr"),
        vhfhsz=_is_yes(by_key, "vhfhsz"),
        alquist_priolo=_is_yes(by_key, "alquist_priolo"),
        liquefaction=_is_yes(by_key, "liquefaction"),
        flood_zone=_is_yes(by_key, "flood_zone"),
        hpoz=_is_yes(by_key, "hpoz"),
        historic_resource=_is_yes(by_key, "historic_resource"),
        specific_plan=_name_if_yes(by_key, "specific_plan"),
        coastal_zone=_is_yes(by_key, "coastal_zone"),
        cpio=_name_if_yes(by_key, "cpio"),
        ico=_name_if_yes(by_key, "ico"),
        near_major_transit=near_transit,
        average_slope_pct=None,
    )
