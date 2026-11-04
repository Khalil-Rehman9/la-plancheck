"""Orchestrates one feasibility pre-check: geocode/APN -> parcel -> zoning -> flags -> envelope ->
SB 9 / ADU -> summary.

Everything except the summary is deterministic. ``lapc_geo`` errors (``ParcelNotFound``,
``GeocodeFailed``, ``OutsideCityOfLA``) propagate to the router, which maps them to 404s.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from starlette.concurrency import run_in_threadpool

from lapc_geo import (
    ChainGeocoder,
    FixtureGeocoder,
    Geocoder,
    ParcelStore,
    SiteLookup,
    get_geocoder,
    get_store,
    load_catalog,
    lookup_site,
)
from lapc_geo.catalog import Catalog
from lapc_rules import (
    DEFAULT_PACK_ID,
    ParsedZone,
    RulePack,
    SiteFacts,
    adu_allowances,
    build_envelope,
    load_packs,
    parse_zone_string,
    sb9_eligibility,
    sb9_summary,
)

from ..agent.summary import SummaryWriter, select_summary_writer
from ..schemas import (
    AduSection,
    DataSection,
    EnvelopeSection,
    FeasibilityReport,
    FeasibilityRequest,
    Location,
    ParcelInfo,
    ParsedZoneInfo,
    ReportInput,
    RulesResponse,
    Sb9Section,
    ZoneShare,
    ZoningInfo,
)
from ..settings import Settings
from .flags import build_flags, computed_flags, site_facts_from

log = logging.getLogger(__name__)

FIXTURE_UNVERIFIED_WARNING = (
    "Data mode is 'fixtures': parcel, zoning and overlay answers come from the recorded GeoJSON "
    "fixtures in packages/geo/fixtures, whose expected values are unverified against the live "
    "GeoHub / LA County services."
)


def load_rule_pack(settings: Settings) -> RulePack:
    """Load the residential rule pack from ``settings.rules_dir`` (the default pack when several)."""
    packs = load_packs(settings.rules_dir)
    if DEFAULT_PACK_ID in packs:
        return packs[DEFAULT_PACK_ID]
    return next(iter(packs.values()))


def build_geocoder(settings: Settings, store: ParcelStore) -> Geocoder:
    """The geocoder for ``settings``; in fixtures mode the recorded geocodes are tried first.

    That keeps the fixture addresses resolvable offline while other addresses still reach the
    configured live geocoder (Census, then Nominatim).
    """
    fixtures_path = settings.fixtures_dir / "geocodes.json"
    configured = get_geocoder(settings.geocoder, fixtures_dir=settings.fixtures_dir)
    if settings.geocoder == "fixture" or store.mode != "fixtures":
        return configured
    return ChainGeocoder([FixtureGeocoder(fixtures_path), configured])


@dataclass
class ReportContext:
    """Long-lived collaborators created once at startup and shared by every request."""

    settings: Settings
    catalog: Catalog
    store: ParcelStore
    geocoder: Geocoder
    pack: RulePack
    summary_writer: SummaryWriter

    @classmethod
    def from_settings(cls, settings: Settings) -> ReportContext:
        """Build the store, geocoder, rule pack and summary writer for ``settings``."""
        settings.apply_to_environment()
        catalog = load_catalog()
        store = get_store(
            settings.data_mode,
            url=settings.database_url,
            fixtures_dir=settings.fixtures_dir,
            catalog=catalog,
        )
        geocoder = build_geocoder(settings, store)
        pack = load_rule_pack(settings)
        writer = select_summary_writer(settings, pack)
        log.info(
            "report context ready: data_mode=%s geocoder=%s rules=%s@%s summary=%s",
            store.mode,
            geocoder.name,
            pack.pack_id,
            pack.version,
            writer.name,
        )
        return cls(
            settings=settings,
            catalog=catalog,
            store=store,
            geocoder=geocoder,
            pack=pack,
            summary_writer=writer,
        )


# --------------------------------------------------------------------------- building blocks


def zone_description(pack: RulePack, parsed: ParsedZone) -> str:
    """``"R1 One-Family Zone (LAMC 12.08)"`` or a fallback for zones the pack does not cover."""
    zone = pack.get_zone(parsed.zone_class)
    if zone is not None:
        return zone.description()
    if not parsed.zone_class:
        return "No zoning polygon found for this parcel"
    return f"{parsed.zone_class} zone (not covered by the {pack.pack_id} rule pack)"


def _parsed_zone_info(pack: RulePack, parsed: ParsedZone) -> ParsedZoneInfo:
    return ParsedZoneInfo(**parsed.model_dump(), zone_description=zone_description(pack, parsed))


def _zoning_info(lookup: SiteLookup, parsed: ParsedZone, pack: RulePack) -> ZoningInfo:
    return ZoningInfo(
        zone_string=parsed.raw,
        zone_class=parsed.zone_class,
        zone_family=parsed.zone_family,
        height_district=parsed.height_district,
        qualifiers=parsed.qualifiers,
        overlays=parsed.overlays,
        split_zoning=len(lookup.zoning) > 1,
        zones=[
            ZoneShare(zone_string=z.zone_string, area_fraction=z.area_fraction)
            for z in lookup.zoning
        ],
        zone_description=zone_description(pack, parsed),
        is_residential=parsed.is_residential,
    )


def _parcel_info(lookup: SiteLookup) -> ParcelInfo:
    parcel = lookup.parcel
    return ParcelInfo(
        apn=parcel.apn,
        ain=parcel.ain,
        situs_address=parcel.situs_address,
        use_type=parcel.use_type,
        use_description=parcel.use_description,
        lot_area_sqft=parcel.lot_area_sqft,
        lot_area_source=parcel.lot_area_source,
        lot_width_ft=parcel.lot_width_ft,
        lot_depth_ft=parcel.lot_depth_ft,
        dimensions_source=parcel.dimensions_source,
        geometry=parcel.geometry,
        centroid=parcel.centroid,
    )


def _location(lookup: SiteLookup) -> Location:
    if lookup.geocode is not None:
        return Location(
            matched_address=lookup.geocode.matched_address,
            lon=lookup.geocode.lon,
            lat=lookup.geocode.lat,
            geocoder=lookup.geocode.geocoder,
        )
    lon, lat = lookup.parcel.centroid
    return Location(matched_address=lookup.parcel.situs_address, lon=lon, lat=lat, geocoder="apn")


def _sb9_section(parsed: ParsedZone, facts: SiteFacts, pack: RulePack) -> Sb9Section:
    eligibility, reasons, citation = sb9_eligibility(parsed, facts, pack)
    return Sb9Section(
        eligibility=eligibility,
        reasons=reasons,
        citation=citation,
        summary=sb9_summary(pack) if eligibility != "not_applicable" else None,
    )


def _adu_section(parsed: ParsedZone, facts: SiteFacts, pack: RulePack) -> AduSection:
    items = adu_allowances(parsed, facts, pack)
    notes: list[str] = []
    citation = items[0].citation if items else None
    if items:
        notes.append(
            "ADU and JADU allowances are state minimums; LAMC 12.22 A.33 may be more permissive. "
            "An 800 sq ft ADU must be allowed even where it exceeds floor-area or coverage limits."
        )
        if facts.hpoz or facts.historic_resource:
            notes.append(
                "In an HPOZ or on a designated historic resource the ADU is still allowed but its "
                "design is reviewed by the Office of Historic Resources."
            )
        if facts.hillside_area:
            notes.append(
                "On hillside lots the ADU counts toward the Baseline Hillside Ordinance floor area "
                "except for the 800 sq ft the state guarantees."
            )
    else:
        notes.append(
            f"The rule pack has no ADU rule for zone {parsed.zone_class or 'unknown'}; state law still "
            "allows ADUs on lots with residential use - verify with LADBS."
        )
    return AduSection(allowed=bool(items), items=items, notes=notes, citation=citation)


def _envelope_section(pack: RulePack, parsed: ParsedZone, facts: SiteFacts) -> EnvelopeSection:
    envelope = build_envelope(pack, parsed, facts)
    return EnvelopeSection(**envelope.model_dump())


def report_warnings(
    lookup: SiteLookup, parsed: ParsedZone, envelope: EnvelopeSection, flags: list[Any]
) -> list[str]:
    """Deterministic caveats about the data and the rules behind the report."""
    warnings: list[str] = []
    if lookup.data_mode == "fixtures":
        warnings.append(FIXTURE_UNVERIFIED_WARNING)
    if not lookup.zoning:
        warnings.append(
            "No zoning polygon intersects this parcel; the envelope could not be computed."
        )
    elif len(lookup.zoning) > 1:
        shares = ", ".join(f"{z.zone_string} ({z.area_fraction:.0%})" for z in lookup.zoning)
        warnings.append(
            f"Split zoning: the parcel intersects {len(lookup.zoning)} zoning polygons ({shares}). "
            f"The envelope uses the primary zone {parsed.raw}; the other zone's rules apply to its "
            "part of the lot."
        )
    if parsed.zone_class and not parsed.is_residential:
        warnings.append(
            f"Zone {parsed.zone_class} is not covered by the residential rule pack; no envelope "
            "rules were evaluated."
        )
    if parsed.qualifiers:
        warnings.append(
            f"The zone carries {', '.join('[' + q + ']' for q in parsed.qualifiers)} qualifying "
            "conditions; read the Q/T ordinance for site-specific limits not modelled here."
        )
    if parsed.d_limitation:
        warnings.append(
            "The height district carries a D limitation (development ordinance) that may cap "
            "height or floor area below the figures shown."
        )
    if lookup.parcel.lot_area_source == "geometry":
        warnings.append(
            "Lot area was computed from the parcel polygon (EPSG:2229), not from Assessor records."
        )
    unverified = [i for i in envelope.items if i.review_status == "needs_verification"]
    if unverified:
        warnings.append(
            f"{len(unverified)} of {len(envelope.items)} envelope values have review_status "
            "'needs_verification' against the current LAMC text."
        )
    unknown = [f.key for f in flags if f.status == "unknown"]
    if unknown:
        warnings.append(
            "Not evaluated (layer not loaded in the current store): " + ", ".join(unknown) + "."
        )
    vintage = lookup.data_vintage
    missing_vintage = [k for k in ("zoning", "parcels") if vintage.get(k) is None]
    if missing_vintage:
        warnings.append(
            "Data vintage unknown for: " + ", ".join(missing_vintage) + " (not recorded)."
        )
    return warnings


# --------------------------------------------------------------------------- public API


def assemble_report(request: FeasibilityRequest, ctx: ReportContext) -> FeasibilityReport:
    """The deterministic part of the report (everything but the summary)."""
    lookup = lookup_site(
        address=request.address,
        apn=request.apn,
        store=ctx.store,
        geocoder=ctx.geocoder,
        catalog=ctx.catalog,
    )
    primary = lookup.primary_zone
    parsed = parse_zone_string(
        primary.zone_string if primary else "", known_zones=ctx.pack.zone_codes()
    )
    flags = build_flags(lookup, ctx.catalog)
    facts = site_facts_from(lookup, flags)
    envelope = _envelope_section(ctx.pack, parsed, facts)
    sb9 = _sb9_section(parsed, facts, ctx.pack)
    adu = _adu_section(parsed, facts, ctx.pack)
    flags.extend(computed_flags(sb9, adu))
    return FeasibilityReport(
        input=ReportInput(address=request.address, apn=request.apn),
        location=_location(lookup),
        parcel=_parcel_info(lookup),
        zoning=_zoning_info(lookup, parsed, ctx.pack),
        flags=flags,
        envelope=envelope,
        sb9=sb9,
        adu=adu,
        summary=None,
        data=DataSection(mode=lookup.data_mode, vintage=lookup.data_vintage),  # type: ignore[arg-type]
        warnings=report_warnings(lookup, parsed, envelope, flags),
    )


async def build_report(request: FeasibilityRequest, ctx: ReportContext) -> FeasibilityReport:
    """Build the full report, including the summary when ``request.include_summary`` is set.

    :func:`assemble_report` is synchronous and blocking (live geocoder HTTP calls with 20 s
    timeouts, PostGIS queries), so it runs in Starlette's worker threadpool and leaves the event
    loop free to serve other requests.
    """
    report = await run_in_threadpool(assemble_report, request, ctx)
    if request.include_summary:
        report.summary = await ctx.summary_writer.write(report)
    return report


def rules_for_zone(zone_string: str, facts: SiteFacts, ctx: ReportContext) -> RulesResponse:
    """``GET /rules/{zone_string}``: envelope, SB 9 and ADU for an arbitrary zone string."""
    parsed = parse_zone_string(zone_string, known_zones=ctx.pack.zone_codes())
    return RulesResponse(
        zone=_parsed_zone_info(ctx.pack, parsed),
        site=facts.model_dump(),
        envelope=_envelope_section(ctx.pack, parsed, facts),
        sb9=_sb9_section(parsed, facts, ctx.pack),
        adu=_adu_section(parsed, facts, ctx.pack),
    )
