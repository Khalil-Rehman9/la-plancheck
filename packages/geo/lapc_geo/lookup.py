"""``lookup_site``: address or APN -> parcel -> zoning -> overlays (contracts section 2)."""

from __future__ import annotations

import logging
import re

from .catalog import Catalog, load_catalog
from .geocode import Geocoder, get_geocoder
from .models import (
    GeocodeResult,
    OutsideCityOfLA,
    OutsideFixtureCoverage,
    OverlayHit,
    Parcel,
    ParcelNotFound,
    SiteLookup,
    ZoningHit,
)
from .stores.base import ParcelStore
from .stores.factory import get_store

log = logging.getLogger(__name__)

_QUALIFIERS = re.compile(r"^(\[[QT]\]|\([QT]\))+")


def zone_suffixes(zone_string: str) -> list[str]:
    """Hyphen-separated tokens after the zone class, e.g. ``"[Q]R1-1-HCR" -> ["1", "HCR"]``."""
    cleaned = _QUALIFIERS.sub("", zone_string.strip())
    parts = [p.strip().upper() for p in cleaned.split("-") if p.strip()]
    return parts[1:]


def derive_hcr(zoning: list[ZoningHit], catalog: Catalog) -> OverlayHit | None:
    """Return the derived ``hcr`` overlay hit when any zoning hit carries the ``-HCR`` suffix.

    The HCR supplemental use district (LAMC 13.20) has no polygon layer of its own; it lives in
    the zoning string. The hit's ``area_fraction`` is the summed fraction of HCR-suffixed zones.
    """
    dataset = catalog.get("hcr")
    if dataset is None or not dataset.is_derived:
        return None
    matched = [z for z in zoning if "HCR" in zone_suffixes(z.zone_string)]
    if not matched:
        return None
    fraction = min(1.0, round(sum(z.area_fraction for z in matched), 4))
    return OverlayHit(
        dataset_key=dataset.key,
        name="Hillside Construction Regulation district",
        attributes={
            "derived_from": dataset.derived_from,
            "zone_strings": [z.zone_string for z in matched],
        },
        area_fraction=fraction,
    )


def _boundary_is_hand_built(store: ParcelStore) -> bool:
    """True when the store's boundary layer was never recorded from the live service."""
    vintage = getattr(store, "vintage", None)
    catalog = getattr(store, "catalog", None)
    boundary = getattr(catalog, "boundary", None)
    if not callable(vintage) or boundary is None:
        return False
    try:
        return vintage().get(boundary.key) is None
    except Exception:  # pragma: no cover - a store without vintages is treated as real data
        return False


def _check_within_city(store: ParcelStore, lon: float, lat: float, what: str) -> None:
    inside = store.within_city(lon, lat)
    if inside is False:
        if _boundary_is_hand_built(store):
            raise OutsideFixtureCoverage(
                f"{what} ({lon:.5f}, {lat:.5f}) is outside the area covered by the offline "
                "fixture data, which records only the three sample sites; it may well be inside "
                "the City of Los Angeles. Seed the real GIS layers (make seed) and run the API "
                "with LAPC_DATA_MODE=postgis to check any City address."
            )
        raise OutsideCityOfLA(
            f"{what} ({lon:.5f}, {lat:.5f}) is outside the City of Los Angeles boundary"
        )
    if inside is None:
        log.debug("city boundary dataset not loaded; skipping boundary check")


def lookup_site(
    address: str | None = None,
    apn: str | None = None,
    store: ParcelStore | None = None,
    geocoder: Geocoder | None = None,
    *,
    catalog: Catalog | None = None,
) -> SiteLookup:
    """Resolve a site by ``address`` (geocode -> point -> parcel) or ``apn`` (direct lookup).

    Raises :class:`GeocodeFailed`, :class:`OutsideCityOfLA` or :class:`ParcelNotFound`.
    ``store`` defaults to :func:`get_store` and ``geocoder`` to :func:`get_geocoder`.
    """
    if not address and not apn:
        raise ValueError("lookup_site needs an address or an apn")
    catalog = catalog or load_catalog()
    store = store or get_store(catalog=catalog)

    geocode: GeocodeResult | None = None
    parcel: Parcel | None
    if apn:
        parcel = store.parcel_by_apn(apn)
        if parcel is None:
            raise ParcelNotFound(f"no parcel with APN {apn!r} in the {store.mode} store")
        _check_within_city(store, parcel.centroid[0], parcel.centroid[1], f"parcel {parcel.apn}")
    else:
        assert address is not None
        geocoder = geocoder or get_geocoder()
        geocode = geocoder.geocode(address)
        _check_within_city(store, geocode.lon, geocode.lat, f"address {address!r}")
        parcel = store.parcel_at_point(geocode.lon, geocode.lat)
        if parcel is None:
            raise ParcelNotFound(
                f"no parcel contains the geocoded point for {address!r} "
                f"({geocode.lon:.5f}, {geocode.lat:.5f}) in the {store.mode} store"
            )

    zoning = store.zoning_for(parcel.geometry)
    overlays = store.overlays_for(parcel.geometry)
    hcr = derive_hcr(zoning, catalog)
    if hcr is not None:
        overlays.append(hcr)
    overlays.sort(key=lambda o: (o.dataset_key, -o.area_fraction))

    return SiteLookup(
        parcel=parcel,
        zoning=zoning,
        overlays=overlays,
        data_mode=store.mode,
        data_vintage=store.vintage(),
        geocode=geocode,
        loaded_datasets=sorted(store.loaded_datasets()),
    )
