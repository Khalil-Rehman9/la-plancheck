"""APN normalisation, Parcel assembly from raw attributes, and schema SQL generation."""

from __future__ import annotations

import pytest
from shapely.geometry import box, mapping

from lapc_geo import Dataset, apn_to_ain, normalize_apn
from lapc_geo.apn import is_apn_like
from lapc_geo.catalog import Catalog
from lapc_geo.geometry import build_parcel, build_zoning_hit, unproject_2229
from lapc_geo.schema import connection_hint, dataset_table_sql, main, schema_sql


def test_connection_hint_names_a_foreign_postgres_on_the_port() -> None:
    hint = connection_hint(
        "postgresql://lapc:secret@localhost:5432/lapc",
        RuntimeError('connection failed: FATAL:  role "lapc" does not exist'),
    )
    assert "secret" not in hint
    assert "no 'lapc' role" in hint
    assert "LAPC_DB_PORT=5433" in hint


def test_connection_hint_for_nothing_listening() -> None:
    hint = connection_hint(
        "postgresql://lapc:lapc@localhost:5432/lapc", RuntimeError("connection refused")
    )
    assert "make infra" in hint


def test_schema_cli_reports_a_connection_failure_without_a_traceback(capsys) -> None:  # type: ignore[no-untyped-def]
    code = main(["--database-url", "postgresql://lapc:lapc@127.0.0.1:1/lapc"])
    assert code == 2
    assert "Could not connect" in capsys.readouterr().err


@pytest.mark.parametrize(
    "raw",
    ["5077-019-003", "5077019003", "5077 019 003", "5077-019 003", "  5077019003\n"],
)
def test_normalize_apn_forms(raw: str) -> None:
    assert normalize_apn(raw) == "5077-019-003"
    assert apn_to_ain(raw) == "5077019003"
    assert is_apn_like(raw)


@pytest.mark.parametrize("bad", ["", "5077-019", "50770190031", "abc", "5077-019-00x"])
def test_normalize_apn_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_apn(bad)
    assert not is_apn_like(bad)


def _lot(width_ft: float = 50, depth_ft: float = 150) -> dict:
    return mapping(
        unproject_2229(box(6_465_000, 1_846_000, 6_465_000 + width_ft, 1_846_000 + depth_ft))
    )


def test_build_parcel_prefers_assessor_area_when_plausible(catalog: Catalog) -> None:
    attrs = {
        "AIN": "5077019003",
        "APN": "5077-019-003",
        "SitusFullAddress": "1 MAIN ST",
        "UseType": "Residential",
        "UseDescription": "Single",
        "Shape_Area": 7_480.0,
    }
    parcel = build_parcel(attrs, _lot(), dataset=catalog.parcels)
    assert parcel.apn == "5077-019-003" and parcel.ain == "5077019003"
    assert parcel.lot_area_sqft == 7_480.0 and parcel.lot_area_source == "assessor"
    assert parcel.lot_width_ft == pytest.approx(50, abs=0.05)
    assert parcel.lot_depth_ft == pytest.approx(150, abs=0.05)
    assert parcel.situs_address == "1 MAIN ST" and parcel.use_type == "Residential"
    assert parcel.source_dataset == "parcels"


def test_build_parcel_falls_back_to_geometry_area() -> None:
    # Shape_Area in square metres / degrees (wrong unit) is rejected -> geometry area in EPSG:2229
    parcel = build_parcel({"APN": "5077019003", "Shape_Area": 695.0}, _lot())
    assert parcel.lot_area_source == "geometry"
    assert parcel.lot_area_sqft == pytest.approx(7_500, rel=1e-3)
    missing = build_parcel({"AIN": "5077019003"}, _lot())
    assert missing.apn == "5077-019-003" and missing.lot_area_source == "geometry"
    nothing = build_parcel({}, _lot())
    assert nothing.apn == "unknown" and nothing.ain is None


@pytest.mark.parametrize(
    "attrs,apn,ain",
    [
        ({"AIN": 5503016001.0, "APN": None}, "5503-016-001", "5503016001"),  # float-serialised
        ({"AIN": 5503016001}, "5503-016-001", "5503016001"),
        ({"AIN": "55030160011"}, "55030160011", None),  # 11 digits: kept as text, no AIN
        ({"APN": "UNKNOWN"}, "UNKNOWN", None),
        ({"APN": "  "}, "unknown", None),
    ],
)
def test_build_parcel_tolerates_malformed_identifiers(
    attrs: dict, apn: str, ain: str | None
) -> None:
    """An odd County record must yield a Parcel, not a ValueError (-> HTTP 500 on address lookups)."""
    parcel = build_parcel(attrs, _lot())
    assert parcel.apn == apn and parcel.ain == ain


def test_redact_url_hides_passwords_everywhere_the_url_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from lapc_geo import get_store
    from lapc_geo.schema import redact_url
    from lapc_geo.stores.postgis_store import PostgisStore

    secret = "S3cretPassw0rd"
    url = f"postgresql://lapc:{secret}@127.0.0.1:1/lapc"
    assert redact_url(url) == "postgresql://lapc:***@127.0.0.1:1/lapc"
    assert redact_url("postgresql://lapc@localhost/lapc") == "postgresql://lapc@localhost/lapc"
    assert secret not in redact_url(f"host=db password={secret} dbname=lapc")
    assert redact_url("postgresql://u:p@[::1]:5432/x") == "postgresql://u:***@[::1]:5432/x"
    with caplog.at_level("INFO", logger="lapc_geo"):
        assert PostgisStore.is_available(url, connect_timeout=1) is False
        with pytest.raises(RuntimeError) as excinfo:
            get_store("postgis", url=url)
    assert secret not in str(excinfo.value) and "***" in str(excinfo.value)
    assert caplog.records and all(secret not in r.getMessage() for r in caplog.records)


def test_build_zoning_hit_derives_class_when_missing(catalog: Catalog) -> None:
    hit = build_zoning_hit({"ZONE_CMPLT": "[Q]R3-1-CDO", "HEIGHT_DIST": 1}, 0.5, catalog.zoning)
    assert hit.zone_class == "R3" and hit.height_district == "1" and hit.area_fraction == 0.5
    full = build_zoning_hit(
        {"ZONE_CMPLT": "RD1.5-1-O", "ZONE_CLASS": "RD1.5", "HEIGHT_DIST": "1"}, 1.0, catalog.zoning
    )
    assert full.zone_class == "RD1.5"


def test_schema_sql_has_one_table_per_loadable_dataset(catalog: Catalog) -> None:
    ddl = schema_sql(catalog)
    assert ddl.startswith("CREATE EXTENSION IF NOT EXISTS postgis;")
    assert "CREATE SCHEMA IF NOT EXISTS geo;" in ddl
    for dataset in catalog.loadable:
        assert f"CREATE TABLE IF NOT EXISTS geo.{dataset.key} (" in ddl
        assert "USING GIST (geom)" in dataset_table_sql(dataset.key)
    assert "geo.hcr" not in ddl  # derived
    assert "geometry(Geometry, 4326)" in ddl
    assert "attributes  jsonb" in ddl and "source_id   text" in ddl
    assert "CREATE TABLE IF NOT EXISTS geo.dataset_vintage" in ddl
    assert "feature_count" in ddl and "source_url" in ddl and "loaded_at" in ddl
    assert "CREATE TABLE IF NOT EXISTS geo.load_progress" in ddl


def test_schema_sql_custom_schema_and_identifier_guard(catalog: Catalog) -> None:
    ddl = schema_sql(catalog, schema="geo_test")
    assert "CREATE SCHEMA IF NOT EXISTS geo_test;" in ddl and "geo_test.zoning" in ddl
    with pytest.raises(ValueError):
        dataset_table_sql("bad;drop")


def test_schema_cli_print(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--print"]) == 0
    assert "geo.parcels" in capsys.readouterr().out


def test_dataset_properties() -> None:
    ds = Dataset(
        key="demo",
        title="Demo",
        publisher="p",
        service_url="https://x/rest/services/Demo/FeatureServer/0",
        role="hazard",
        flag_key="flood_zone",
        license="l",
        redistribution="ok",
        refresh="quarterly",
        fields={"name": "FLD_ZONE"},
    )
    assert ds.name_field == "FLD_ZONE" and ds.is_loadable and not ds.is_derived
