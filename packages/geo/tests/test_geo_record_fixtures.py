"""record_fixtures with a fake FeatureSource and a stub geocoder (cannot run live here)."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from lapc_geo_testhelpers import FakeFeatureSource, fixture_source

from lapc_geo import GeoJsonStore
from lapc_geo.catalog import Catalog
from lapc_geo.models import GeocodeFailed, GeocodeResult
from lapc_geo.record_fixtures import record_fixtures

GEOCODES = {
    "605 S Irving Blvd, Los Angeles, CA 90005": (-118.3185, 34.0652),
    "2607 Glendower Ave, Los Angeles, CA 90027": (-118.2935, 34.1163),
    "2509 Ocean Front Walk, Los Angeles, CA 90291": (-118.4780, 33.9850),
}


class StubGeocoder:
    name = "census"

    def __init__(self, fail: set[str] | None = None) -> None:
        self.fail = fail or set()

    def geocode(self, address: str) -> GeocodeResult:
        if address in self.fail:
            raise GeocodeFailed("stub failure")
        lon, lat = GEOCODES[address]
        return GeocodeResult(lon=lon, lat=lat, matched_address=address.upper(), geocoder=self.name)


@pytest.fixture
def work_dir(tmp_path: Path, fixtures_dir: Path) -> Path:
    shutil.copy(fixtures_dir / "sites.json", tmp_path / "sites.json")
    return tmp_path


def test_record_fixtures_writes_every_dataset_and_marks_sites_verified(
    work_dir: Path, catalog: Catalog
) -> None:
    source = fixture_source(catalog)
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    summary = record_fixtures(
        sites_path=work_dir / "sites.json",
        fixtures_dir=work_dir,
        catalog=catalog,
        source=source,
        geocoder=StubGeocoder(),
        now=now,
    )
    assert not summary.failures
    assert summary.recorded_at == "2026-01-02T03:04:05+00:00"
    for dataset in catalog.loadable:
        path = work_dir / dataset.fixture_filename
        assert path.exists(), dataset.key
        doc = json.loads(path.read_text())
        assert doc["lapc_dataset_key"] == dataset.key
        assert doc["lapc_recorded_at"] == summary.recorded_at
    assert summary.feature_counts["parcels"] == 3
    assert summary.feature_counts["liquefaction"] == 0  # empty file -> flag resolves to "no"
    assert summary.feature_counts["community_plan_area"] == 3  # merged across sites, deduped by id

    geocodes = json.loads((work_dir / "geocodes.json").read_text())
    assert set(geocodes["geocodes"]) == set(GEOCODES)
    assert geocodes["geocodes"]["605 S Irving Blvd, Los Angeles, CA 90005"]["geocoder"] == "census"

    sites = json.loads((work_dir / "sites.json").read_text())
    assert sites["recorded_at"] == summary.recorded_at
    for site in sites["sites"]:
        assert site["verified"] is True and site["recorded_at"] == summary.recorded_at
        assert site["observed"]["zone_string"] == site["expected"]["zone_string"]
        assert set(site["expected"]["flags_yes"]) <= set(site["observed"]["flags_yes"])
        assert site["expected"]["apn"] == site["observed"]["apn"]  # expected block untouched

    # the recorded directory is itself a working store
    store = GeoJsonStore(work_dir, catalog=catalog)
    assert store.vintage()["zoning"] == summary.recorded_at
    assert store.parcel_by_apn("4226-013-012") is not None


def test_record_fixtures_queries_each_layer_with_parcel_geometry(
    work_dir: Path, catalog: Catalog
) -> None:
    source = fixture_source(catalog)
    record_fixtures(
        sites_path=work_dir / "sites.json",
        fixtures_dir=work_dir,
        catalog=catalog,
        source=source,
        geocoder=StubGeocoder(),
    )
    parcel_calls = [c for c in source.calls if c["url"] == catalog.parcels.service_url]
    assert len(parcel_calls) == 3 and all(c["geometry"]["type"] == "point" for c in parcel_calls)
    zoning_calls = [c for c in source.calls if c["url"] == catalog.zoning.service_url]
    assert len(zoning_calls) == 3 and all(c["geometry"]["type"] == "polygon" for c in zoning_calls)
    boundary_calls = [c for c in source.calls if c["url"] == catalog.boundary.service_url]  # type: ignore[union-attr]
    assert all(c["geometry"]["type"] == "point" for c in boundary_calls)
    flood_calls = [c for c in source.calls if c["url"] == catalog["flood_zone"].service_url]
    assert flood_calls and flood_calls[0]["where"] == catalog["flood_zone"].where


def test_record_fixtures_reports_failures_and_keeps_going(work_dir: Path, catalog: Catalog) -> None:
    source = fixture_source(catalog)
    failing = "2509 Ocean Front Walk, Los Angeles, CA 90291"
    summary = record_fixtures(
        sites_path=work_dir / "sites.json",
        fixtures_dir=work_dir,
        catalog=catalog,
        source=source,
        geocoder=StubGeocoder(fail={failing}),
    )
    assert "venice_ofw" in summary.failures and "geocode failed" in summary.failures["venice_ofw"]
    assert set(summary.sites) == {"getty_house", "ennis_house"}
    sites = {s["id"]: s for s in json.loads((work_dir / "sites.json").read_text())["sites"]}
    assert sites["venice_ofw"]["verified"] is False
    assert sites["getty_house"]["verified"] is True
    assert summary.feature_counts["parcels"] == 2


def test_record_fixtures_no_parcel_at_point(work_dir: Path, catalog: Catalog) -> None:
    source = FakeFeatureSource({})  # every layer empty
    summary = record_fixtures(
        sites_path=work_dir / "sites.json",
        fixtures_dir=work_dir,
        catalog=catalog,
        source=source,
        geocoder=StubGeocoder(),
    )
    assert set(summary.failures) == {"getty_house", "ennis_house", "venice_ofw"}
    assert all("no parcel" in v for v in summary.failures.values())
