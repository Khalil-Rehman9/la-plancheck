"""``lapc_geo`` – dataset catalogue, loaders, parcel stores and geocoders for la-plancheck.

Public API (pinned by ``docs/dev/PHASE1_CONTRACTS.md`` section 2)::

    from lapc_geo import (
        load_catalog, Dataset,
        get_store, ParcelStore,
        get_geocoder, Geocoder, GeocodeResult,
        Parcel, ZoningHit, OverlayHit, SiteLookup, lookup_site,
    )

Names are resolved lazily so that ``python -m lapc_geo.<module>`` CLIs do not import the whole
package (and every store backend) before the module they run.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, str] = {
    "apn_to_ain": ".apn",
    "normalize_apn": ".apn",
    "Catalog": ".catalog",
    "load_catalog": ".catalog",
    "CensusGeocoder": ".geocode",
    "ChainGeocoder": ".geocode",
    "FixtureGeocoder": ".geocode",
    "Geocoder": ".geocode",
    "NominatimGeocoder": ".geocode",
    "get_geocoder": ".geocode",
    "lookup_site": ".lookup",
    "FLAG_KEYS": ".models",
    "Dataset": ".models",
    "GeocodeFailed": ".models",
    "GeocodeResult": ".models",
    "LapcGeoError": ".models",
    "OutsideCityOfLA": ".models",
    "OutsideFixtureCoverage": ".models",
    "OverlayHit": ".models",
    "Parcel": ".models",
    "ParcelNotFound": ".models",
    "SiteLookup": ".models",
    "ZoningHit": ".models",
    "GeoJsonStore": ".stores",
    "ParcelStore": ".stores",
    "PostgisStore": ".stores",
    "get_store": ".stores",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module 'lapc_geo' has no attribute {name!r}")
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
