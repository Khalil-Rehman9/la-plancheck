"""lookup_site happy paths, each error, and the derived HCR flag."""

from __future__ import annotations

from typing import Any

import pytest

from lapc_geo import (
    FixtureGeocoder,
    GeocodeFailed,
    GeoJsonStore,
    OutsideCityOfLA,
    ParcelNotFound,
    SiteLookup,
    ZoningHit,
    lookup_site,
)
from lapc_geo.catalog import Catalog
from lapc_geo.lookup import derive_hcr, zone_suffixes
from lapc_geo.models import GeocodeResult


class StubGeocoder:
    name = "stub"

    def __init__(self, lon: float, lat: float) -> None:
        self.lon, self.lat = lon, lat

    def geocode(self, address: str) -> GeocodeResult:
        return GeocodeResult(
            lon=self.lon, lat=self.lat, matched_address=address, geocoder=self.name
        )


@pytest.mark.parametrize(
    "site_id",
    ["getty_house", "ennis_house", "venice_ofw"],
)
def test_lookup_by_address_matches_expected(
    store: GeoJsonStore,
    fixture_geocoder: FixtureGeocoder,
    sites: list[dict[str, Any]],
    catalog: Catalog,
    site_id: str,
) -> None:
    site = next(s for s in sites if s["id"] == site_id)
    result = lookup_site(address=site["address"], store=store, geocoder=fixture_geocoder)
    assert isinstance(result, SiteLookup)
    assert result.data_mode == "fixtures"
    assert result.geocode is not None and result.geocode.geocoder == "fixture"
    assert result.parcel.apn == site["expected"]["apn"]
    assert result.primary_zone is not None
    assert result.primary_zone.zone_string == site["expected"]["zone_string"]
    for key in site["expected"]["flags_yes"]:
        assert result.flag_status(key) == "yes", key
    for key in site["expected"]["flags_no"]:
        assert result.flag_status(key) == "no", key
    assert result.flag_status("rent_stabilization") == "unknown"  # no dataset in the catalogue
    # No hand-built geometry exists for these layers, so the fixtures must not assert "no".
    for key in ("liquefaction", "alquist_priolo", "flood_zone", "major_transit_stop"):
        assert result.flag_status(key) == "unknown", key
    assert set(result.data_vintage) == set(catalog.keys)
    assert set(result.loaded_datasets) == set(store.loaded_datasets()) < set(catalog.keys)
    assert result.model_dump_json()  # serialisable for the API


def test_lookup_by_apn_forms(store: GeoJsonStore) -> None:
    for form in ("5589-009-001", "5589009001", "5589 009 001"):
        result = lookup_site(apn=form, store=store)
        assert result.parcel.apn == "5589-009-001"
        assert result.geocode is None
        assert result.flag_status("hillside_area") == "yes"
        assert result.flag_status("vhfhsz") == "yes"
        assert result.flag_status("hpoz") == "no"


def test_lookup_requires_address_or_apn(store: GeoJsonStore) -> None:
    with pytest.raises(ValueError):
        lookup_site(store=store)


def test_lookup_parcel_not_found_by_apn(store: GeoJsonStore) -> None:
    with pytest.raises(ParcelNotFound):
        lookup_site(apn="1111-222-333", store=store)


def test_lookup_parcel_not_found_at_point(store: GeoJsonStore) -> None:
    # inside the City polygon, but no fixture parcel there
    with pytest.raises(ParcelNotFound):
        lookup_site(address="x", store=store, geocoder=StubGeocoder(-118.40, 34.10))


def test_lookup_outside_city(store: GeoJsonStore) -> None:
    with pytest.raises(OutsideCityOfLA):
        lookup_site(
            address="Santa Monica Pier", store=store, geocoder=StubGeocoder(-118.4985, 34.0094)
        )


def test_lookup_outside_hand_built_boundary_names_the_fixture_coverage(store: GeoJsonStore) -> None:
    """Pacific Palisades is inside the City, but outside the hand-built fixture boundary."""
    from lapc_geo import OutsideFixtureCoverage

    with pytest.raises(OutsideFixtureCoverage) as excinfo:
        lookup_site(
            address="1341 Charmel Pl, Los Angeles, CA 90272",
            store=store,
            geocoder=StubGeocoder(-118.55104, 34.06217),
        )
    assert "offline fixture data" in str(excinfo.value)
    assert "make seed" in str(excinfo.value)


def test_lookup_geocode_failed(store: GeoJsonStore, fixture_geocoder: FixtureGeocoder) -> None:
    with pytest.raises(GeocodeFailed):
        lookup_site(address="1 Nowhere Rd, Los Angeles, CA", store=store, geocoder=fixture_geocoder)


def test_zone_suffixes_and_hcr_derivation(catalog: Catalog) -> None:
    assert zone_suffixes("[Q]R1-1-HCR") == ["1", "HCR"]
    assert zone_suffixes("(T)(Q)R4-2") == ["2"]
    assert zone_suffixes("R1-1") == ["1"]
    assert derive_hcr([], catalog) is None
    plain = ZoningHit(zone_string="R1-1", zone_class="R1", area_fraction=1.0)
    assert derive_hcr([plain], catalog) is None
    hcr = ZoningHit(zone_string="[Q]R1-1-HCR", zone_class="R1", area_fraction=0.6)
    hit = derive_hcr([plain, hcr], catalog)
    assert hit is not None and hit.dataset_key == "hcr" and hit.area_fraction == 0.6
    assert hit.attributes["derived_from"] == "zoning"
    assert hit.attributes["zone_strings"] == ["[Q]R1-1-HCR"]


def test_lookup_adds_derived_hcr_overlay(
    store: GeoJsonStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    hcr_zone = [
        ZoningHit(zone_string="R1-1-HCR", zone_class="R1", height_district="1", area_fraction=1.0)
    ]
    monkeypatch.setattr(store, "zoning_for", lambda geometry: list(hcr_zone))
    result = lookup_site(apn="5589-009-001", store=store)
    assert result.flag_status("hcr") == "yes"
    assert result.data_vintage["hcr"] == result.data_vintage["zoning"]
