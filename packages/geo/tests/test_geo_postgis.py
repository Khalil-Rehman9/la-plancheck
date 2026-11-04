"""PostGIS loader + store against DATABASE_URL (skipped cleanly when unreachable).

The shipped fixtures are loaded into a throwaway ``geo_test`` schema through the real
``lapc_geo.load`` code path (fake FeatureSource) and the PostgisStore must give the same answers
as the GeoJsonStore.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from lapc_geo_testhelpers import FakeFeatureSource, fixture_source

from lapc_geo import GeoJsonStore, PostgisStore, get_store, lookup_site
from lapc_geo.catalog import Catalog
from lapc_geo.load import CITY_BBOX, load_all, load_dataset, parse_bbox
from lapc_geo.schema import apply_schema, drop_schema

pytestmark = pytest.mark.postgis
SCHEMA = "geo_test"
SITE_POINTS = {
    "getty_house": (-118.3185, 34.0652),
    "ennis_house": (-118.2935, 34.1163),
    "venice_ofw": (-118.4780, 33.9850),
}


@pytest.fixture(scope="module")
def loaded_db(database_url: str, catalog: Catalog) -> Iterator[tuple[str, dict[str, int]]]:
    drop_schema(database_url, SCHEMA)
    apply_schema(database_url, catalog, SCHEMA)
    source = fixture_source(catalog)
    with psycopg.connect(database_url) as conn:
        counts = load_all(conn, catalog, source, schema=SCHEMA, page_size=2, include_optional=True)
    yield database_url, counts
    drop_schema(database_url, SCHEMA)


@pytest.fixture(scope="module")
def pg_store(loaded_db: tuple[str, dict[str, int]], catalog: Catalog) -> Iterator[PostgisStore]:
    with PostgisStore(loaded_db[0], catalog=catalog, schema=SCHEMA) as store:
        yield store


def test_load_all_counts_and_vintage(
    loaded_db: tuple[str, dict[str, int]], pg_store: PostgisStore, catalog: Catalog
) -> None:
    _, counts = loaded_db
    assert counts["parcels"] == 3 and counts["zoning"] == 3 and counts["city_boundary"] == 1
    assert counts["liquefaction"] == 0
    assert set(counts) == {d.key for d in catalog.loadable}
    vintage = pg_store.vintage()
    assert vintage["zoning"] and vintage["hcr"] == vintage["zoning"]
    assert pg_store.loaded_datasets() == set(catalog.keys)
    assert PostgisStore.is_available(loaded_db[0], schema=SCHEMA) is True
    assert PostgisStore.is_available(loaded_db[0], schema="geo_definitely_missing") is False


@pytest.mark.parametrize("site_id", list(SITE_POINTS))
def test_postgis_matches_geojson_store(
    pg_store: PostgisStore, store: GeoJsonStore, site_id: str
) -> None:
    lon, lat = SITE_POINTS[site_id]
    pg_parcel, fx_parcel = pg_store.parcel_at_point(lon, lat), store.parcel_at_point(lon, lat)
    assert pg_parcel is not None and fx_parcel is not None
    assert pg_parcel.apn == fx_parcel.apn and pg_parcel.ain == fx_parcel.ain
    assert pg_parcel.lot_area_sqft == pytest.approx(fx_parcel.lot_area_sqft, rel=1e-3)
    assert pg_parcel.lot_area_source == fx_parcel.lot_area_source
    assert pg_parcel.lot_width_ft == pytest.approx(fx_parcel.lot_width_ft, abs=0.1)
    pg_zones = [(z.zone_string, z.area_fraction) for z in pg_store.zoning_for(pg_parcel.geometry)]
    fx_zones = [(z.zone_string, z.area_fraction) for z in store.zoning_for(fx_parcel.geometry)]
    assert pg_zones == fx_zones
    pg_over = sorted((o.dataset_key, o.name) for o in pg_store.overlays_for(pg_parcel.geometry))
    fx_over = sorted((o.dataset_key, o.name) for o in store.overlays_for(fx_parcel.geometry))
    assert pg_over == fx_over


def test_postgis_apn_forms_and_boundary(pg_store: PostgisStore) -> None:
    for form in ("4226-013-012", "4226013012", "4226 013 012"):
        parcel = pg_store.parcel_by_apn(form)
        assert parcel is not None and parcel.apn == "4226-013-012"
    assert pg_store.parcel_by_apn("0000-000-000") is None
    assert pg_store.parcel_by_apn("junk") is None
    assert pg_store.parcel_at_point(-118.40, 34.10) is None
    assert pg_store.within_city(-118.3185, 34.0652) is True
    assert pg_store.within_city(-118.4985, 34.0094) is False


def test_lookup_site_through_postgis(pg_store: PostgisStore) -> None:
    result = lookup_site(apn="5589-009-001", store=pg_store)
    assert result.data_mode == "postgis"
    assert result.primary_zone is not None and result.primary_zone.zone_string == "R1-1"
    assert result.flag_status("hillside_area") == "yes"
    assert result.flag_status("historic_resource") == "yes"
    assert result.flag_status("hpoz") == "no"
    assert result.data_vintage["parcels"] is not None


def test_store_recovers_after_the_server_drops_its_connection(
    loaded_db: tuple[str, dict[str, int]], catalog: Catalog
) -> None:
    """After ``pg_terminate_backend`` the next query reconnects instead of failing forever."""
    url, _ = loaded_db
    lon, lat = SITE_POINTS["getty_house"]
    with PostgisStore(url, catalog=catalog, schema=SCHEMA) as store:
        assert store.parcel_at_point(lon, lat) is not None
        pid = store._conn.info.backend_pid
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
        parcel = store.parcel_at_point(lon, lat)  # retried on a fresh connection
        assert parcel is not None and parcel.apn == "5503-016-001"
        assert store._conn is not None and store._conn.info.backend_pid != pid
        assert store.within_city(lon, lat) is True
        store.close()
        store.close()  # idempotent
        assert store.loaded_datasets()  # reopens lazily after close


def test_get_store_modes(loaded_db: tuple[str, dict[str, int]], catalog: Catalog) -> None:
    url = loaded_db[0]
    auto = get_store("auto", url=url, catalog=catalog, schema=SCHEMA)
    assert isinstance(auto, PostgisStore)
    auto.close()
    assert isinstance(get_store("fixtures", url=url, catalog=catalog, schema=SCHEMA), GeoJsonStore)
    fallback = get_store("auto", url=url, catalog=catalog, schema="geo_definitely_missing")
    assert isinstance(fallback, GeoJsonStore)
    with pytest.raises(RuntimeError):
        get_store("postgis", url=url, catalog=catalog, schema="geo_definitely_missing")
    with pytest.raises(ValueError):
        get_store("nope")


def test_reload_is_idempotent_and_sweeps_stale_rows(database_url: str, catalog: Catalog) -> None:
    schema = "geo_test_reload"
    drop_schema(database_url, schema)
    apply_schema(database_url, catalog, schema)
    source = fixture_source(catalog)
    hpoz = catalog["hpoz"]
    url = hpoz.service_url or ""
    try:
        with psycopg.connect(database_url) as conn:
            assert load_dataset(conn, hpoz, source, schema=schema) == 1
            assert load_dataset(conn, hpoz, source, schema=schema) == 1  # upsert, no duplicates
            # upstream drops the feature -> a full reload sweeps it
            empty = FakeFeatureSource({url: []})
            assert load_dataset(conn, hpoz, empty, schema=schema) == 0
            progress = conn.execute(
                f"SELECT count(*) FROM {schema}.load_progress"  # noqa: S608 - test-only identifier
            ).fetchone()
            assert progress is not None and progress[0] == 0
    finally:
        drop_schema(database_url, schema)


def test_resume_continues_from_stored_offset(database_url: str, catalog: Catalog) -> None:
    schema = "geo_test_resume"
    drop_schema(database_url, schema)
    apply_schema(database_url, catalog, schema)
    source = fixture_source(catalog)
    parcels = catalog.parcels
    try:
        with psycopg.connect(database_url) as conn:
            conn.execute(
                f"INSERT INTO {schema}.load_progress (dataset_key, next_offset) VALUES (%s, %s)",  # noqa: S608
                (parcels.key, 2),
            )
            conn.commit()
            count = load_dataset(
                conn, parcels, source, schema=schema, page_size=2, sweep_stale=False
            )
        assert count == 1  # only the third parcel was fetched
        assert source.calls[0]["offset"] == 2
    finally:
        drop_schema(database_url, schema)


def test_parcels_are_clipped_to_city_boundary(database_url: str, catalog: Catalog) -> None:
    schema = "geo_test_clip"
    drop_schema(database_url, schema)
    apply_schema(database_url, catalog, schema)
    source = fixture_source(catalog)
    parcels_url = catalog.parcels.service_url or ""
    outside = {
        "type": "Feature",
        "properties": {"AIN": "9999999999", "APN": "9999-999-999"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-118.14, 34.15],
                    [-118.139, 34.15],
                    [-118.139, 34.151],
                    [-118.14, 34.151],
                    [-118.14, 34.15],
                ]
            ],
        },
    }
    source.data[parcels_url] = [*source.data[parcels_url], outside]
    try:
        with psycopg.connect(database_url) as conn:
            counts = load_all(
                conn,
                catalog,
                source,
                schema=schema,
                keys=["city_boundary", "parcels"],
                bbox=CITY_BBOX,
            )
        assert counts["parcels"] == 3  # Pasadena parcel removed
        assert any(
            c["geometry"] and c["geometry"]["type"] == "envelope"
            for c in source.calls
            if c["url"] == parcels_url
        )
    finally:
        drop_schema(database_url, schema)


def test_parse_bbox() -> None:
    assert parse_bbox("city") == CITY_BBOX
    assert parse_bbox("-1,2,3,4") == (-1.0, 2.0, 3.0, 4.0)
    assert parse_bbox(None) is None
