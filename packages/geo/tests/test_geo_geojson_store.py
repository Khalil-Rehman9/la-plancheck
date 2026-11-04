"""GeoJsonStore: point/APN lookups for the three sites, area fractions, sliver filtering."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import box, mapping

from lapc_geo import GeoJsonStore, ParcelStore, load_catalog
from lapc_geo.catalog import Catalog
from lapc_geo.geometry import (
    SLIVER_FRACTION,
    area_fractions,
    area_sqft,
    min_rotated_rectangle_dims,
    project_2229,
    unproject_2229,
)

SITE_POINTS = {
    "getty_house": (-118.3185, 34.0652),
    "ennis_house": (-118.2935, 34.1163),
    "venice_ofw": (-118.4780, 33.9850),
}


def _site(sites: list[dict[str, Any]], site_id: str) -> dict[str, Any]:
    return next(s for s in sites if s["id"] == site_id)


@pytest.mark.parametrize("site_id", list(SITE_POINTS))
def test_point_lookup_returns_expected_parcel_and_zone(
    store: GeoJsonStore, sites: list[dict[str, Any]], site_id: str
) -> None:
    expected = _site(sites, site_id)["expected"]
    lon, lat = SITE_POINTS[site_id]
    parcel = store.parcel_at_point(lon, lat)
    assert parcel is not None
    assert parcel.apn == expected["apn"]
    assert parcel.ain == expected["apn"].replace("-", "")
    assert parcel.geometry["type"] in ("Polygon", "MultiPolygon")
    assert abs(parcel.centroid[0] - lon) < 1e-3 and abs(parcel.centroid[1] - lat) < 1e-3
    assert parcel.lot_area_sqft == pytest.approx(expected["lot_area_sqft_approx"], rel=0.05)
    assert parcel.lot_area_source == "assessor"
    assert parcel.dimensions_source == "min_rotated_rectangle"
    zoning = store.zoning_for(parcel.geometry)
    assert [z.zone_string for z in zoning] == [expected["zone_string"]]
    assert zoning[0].zone_class == expected["zone_class"]
    assert zoning[0].height_district == expected["height_district"]
    assert zoning[0].area_fraction == 1.0


@pytest.mark.parametrize("site_id", list(SITE_POINTS))
def test_overlays_match_expected_flags(
    store: GeoJsonStore, sites: list[dict[str, Any]], site_id: str
) -> None:
    expected = _site(sites, site_id)["expected"]
    lon, lat = SITE_POINTS[site_id]
    parcel = store.parcel_at_point(lon, lat)
    assert parcel is not None
    hit_keys = {o.dataset_key for o in store.overlays_for(parcel.geometry)}
    assert set(expected["flags_yes"]) <= hit_keys
    assert not (set(expected["flags_no"]) & hit_keys)


def test_overlay_names_come_from_catalogue_name_field(store: GeoJsonStore) -> None:
    parcel = store.parcel_at_point(*SITE_POINTS["getty_house"])
    assert parcel is not None
    by_key = {o.dataset_key: o for o in store.overlays_for(parcel.geometry)}
    assert by_key["hpoz"].name == "Windsor Square"
    assert by_key["community_plan_area"].name == "Wilshire"
    parcel = store.parcel_at_point(*SITE_POINTS["ennis_house"])
    assert parcel is not None
    by_key = {o.dataset_key: o for o in store.overlays_for(parcel.geometry)}
    assert by_key["historic_resource"].name == "Ennis House"
    assert by_key["historic_resource"].attributes["HCM_NUMBER"] == 149


def test_lot_dimensions_for_venice_lot(store: GeoJsonStore) -> None:
    parcel = store.parcel_at_point(*SITE_POINTS["venice_ofw"])
    assert parcel is not None
    assert parcel.lot_width_ft == pytest.approx(30, abs=0.5)
    assert parcel.lot_depth_ft == pytest.approx(90, abs=0.5)
    assert parcel.use_type == "Residential"
    assert parcel.situs_address and "OCEAN FRONT WALK" in parcel.situs_address


def test_point_outside_any_parcel_returns_none(store: GeoJsonStore) -> None:
    assert store.parcel_at_point(-118.40, 34.10) is None


@pytest.mark.parametrize("form", ["5503-016-001", "5503016001", "5503 016 001", " 5503-016-001 "])
def test_apn_lookup_normalisation_forms(store: GeoJsonStore, form: str) -> None:
    parcel = store.parcel_by_apn(form)
    assert parcel is not None and parcel.apn == "5503-016-001"


def test_apn_lookup_misses(store: GeoJsonStore) -> None:
    assert store.parcel_by_apn("9999-999-999") is None
    assert store.parcel_by_apn("not-an-apn") is None


def test_within_city_and_loaded_datasets(store: GeoJsonStore, catalog: Catalog) -> None:
    assert store.within_city(*SITE_POINTS["getty_house"]) is True
    assert store.within_city(-118.4985, 34.0094) is False  # Santa Monica pier
    assert store.within_city(-118.14, 34.15) is False  # Pasadena
    loaded = store.loaded_datasets()
    with_file = {d.key for d in catalog if (store.fixtures_dir / d.fixture_filename).exists()}
    assert loaded == with_file | {"hcr"}  # a missing fixture file means "not loaded"
    assert "hcr" in loaded  # derived from zoning, which is loaded
    # Layers nobody checked at the three sites ship no file, so they resolve to unknown, not no.
    assert {"liquefaction", "alquist_priolo", "flood_zone", "major_transit_stop"}.isdisjoint(loaded)
    assert store.feature_count("parcels") == 3 and store.feature_count("liquefaction") == 0
    vintage = store.vintage()
    assert set(vintage) == set(catalog.keys)
    assert all(v is None for v in vintage.values())  # hand-built fixtures are unrecorded
    assert isinstance(store, ParcelStore)


def test_missing_fixture_file_means_not_loaded(tmp_path: Path, catalog: Catalog) -> None:
    empty_store = GeoJsonStore(tmp_path, catalog=catalog)
    assert empty_store.loaded_datasets() == set()
    assert empty_store.parcel_at_point(0, 0) is None
    assert empty_store.parcel_by_apn("5503-016-001") is None
    assert empty_store.within_city(0, 0) is None
    assert empty_store.zoning_for(mapping(box(0, 0, 1, 1))) == []
    assert empty_store.overlays_for(mapping(box(0, 0, 1, 1))) == []


# -- area fraction math on a synthetic split-zoned parcel --------------------------------------


def _ft_box(x0: float, y0: float, x1: float, y1: float) -> dict[str, Any]:
    """Rectangle given in EPSG:2229 feet, returned as a GeoJSON geometry in EPSG:4326."""
    return mapping(unproject_2229(box(x0, y0, x1, y1)))


def _write_fc(path: Path, features: list[dict[str, Any]]) -> None:
    path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "lapc_recorded_at": "2025-01-01", "features": features}
        )
    )


def _feature(geometry: dict[str, Any], **props: Any) -> dict[str, Any]:
    return {"type": "Feature", "properties": props, "geometry": geometry}


@pytest.fixture
def split_zoned_store(tmp_path: Path) -> GeoJsonStore:
    """A 100x100 ft parcel: 70 % R1-1, 29 % R3-1, 1 % (a sliver) RD1.5-1-O."""
    base_x, base_y = 6_465_000.0, 1_846_000.0  # roughly Windsor Square in EPSG:2229
    parcel = _ft_box(base_x, base_y, base_x + 100, base_y + 100)
    zones = [
        _feature(
            _ft_box(base_x - 500, base_y - 500, base_x + 70, base_y + 500),
            ZONE_CMPLT="R1-1",
            ZONE_CLASS="R1",
            HEIGHT_DIST="1",
        ),
        _feature(
            _ft_box(base_x + 70, base_y - 500, base_x + 99, base_y + 500),
            ZONE_CMPLT="R3-1",
            ZONE_CLASS="R3",
            HEIGHT_DIST="1",
        ),
        _feature(
            _ft_box(base_x + 99, base_y - 500, base_x + 500, base_y + 500),
            ZONE_CMPLT="RD1.5-1-O",
            ZONE_CLASS="RD1.5",
            HEIGHT_DIST="1",
        ),
    ]
    _write_fc(tmp_path / "zoning.geojson", zones)
    _write_fc(
        tmp_path / "parcels.geojson",
        [_feature(parcel, AIN="1234567890", APN="1234-567-890", Shape_Area=10_000.0)],
    )
    _write_fc(
        tmp_path / "hillside_area.geojson",
        [_feature(_ft_box(base_x + 50, base_y - 500, base_x + 500, base_y + 500), HILLSIDE="Yes")],
    )
    _write_fc(
        tmp_path / "hpoz.geojson",
        [_feature(_ft_box(base_x + 99.5, base_y, base_x + 200, base_y + 100), NAME="Sliver HPOZ")],
    )
    return GeoJsonStore(tmp_path, catalog=load_catalog())


def test_split_zoning_fractions_sorted_and_sliver_dropped(split_zoned_store: GeoJsonStore) -> None:
    parcel = split_zoned_store.parcel_by_apn("1234567890")
    assert parcel is not None
    assert parcel.lot_area_sqft == pytest.approx(10_000.0, rel=0.01)
    assert parcel.lot_area_source == "assessor"
    zoning = split_zoned_store.zoning_for(parcel.geometry)
    assert [z.zone_string for z in zoning] == ["R1-1", "R3-1"]
    assert zoning[0].area_fraction == pytest.approx(0.70, abs=0.005)
    assert zoning[1].area_fraction == pytest.approx(0.29, abs=0.005)
    assert sum(z.area_fraction for z in zoning) <= 1.0


def test_overlay_fraction_and_sliver_filter(split_zoned_store: GeoJsonStore) -> None:
    parcel = split_zoned_store.parcel_by_apn("1234-567-890")
    assert parcel is not None
    overlays = {o.dataset_key: o for o in split_zoned_store.overlays_for(parcel.geometry)}
    assert overlays["hillside_area"].area_fraction == pytest.approx(0.5, abs=0.005)
    assert "hpoz" not in overlays  # 0.5 % of the lot is a sliver
    assert split_zoned_store.vintage()["zoning"] == "2025-01-01"
    assert split_zoned_store.vintage()["hcr"] == "2025-01-01"
    assert split_zoned_store.loaded_datasets() == {
        "zoning",
        "parcels",
        "hillside_area",
        "hpoz",
        "hcr",
    }


def test_geometry_helpers_round_trip() -> None:
    parcel = _ft_box(6_465_000, 1_846_000, 6_465_050, 1_846_150)
    assert area_sqft(parcel) == pytest.approx(7_500, rel=1e-3)
    assert min_rotated_rectangle_dims(parcel) == pytest.approx((50, 150), abs=0.05)
    projected = project_2229(unproject_2229(box(0, 0, 10, 10)))
    assert projected.area == pytest.approx(100, rel=1e-6)


def test_area_fractions_edge_cases() -> None:
    parcel = _ft_box(0, 0, 100, 100)
    whole = _ft_box(-10, -10, 110, 110)
    tiny = _ft_box(0, 0, 1, 100)  # 1 %
    disjoint = _ft_box(200, 200, 300, 300)
    point = {"type": "Point", "coordinates": unproject_2229(box(0, 0, 100, 100)).centroid.coords[0]}
    out = area_fractions(
        parcel, [("whole", whole), ("tiny", tiny), ("far", disjoint), ("pt", point)]
    )
    assert [(k, round(f, 2)) for k, f in out] == [("whole", 1.0), ("pt", 1.0)]
    assert area_fractions(parcel, [("tiny", tiny)], sliver_fraction=0.0)[0][1] == pytest.approx(
        0.01, abs=1e-3
    )
    assert SLIVER_FRACTION == 0.02
