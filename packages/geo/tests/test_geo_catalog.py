"""datasets.yaml loads, is complete and internally consistent; verify/discover CLI helpers."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import httpx
import pytest

from lapc_geo import Dataset
from lapc_geo.arcgis import make_client
from lapc_geo.catalog import (
    Catalog,
    discover_candidates,
    main,
    verify_catalog,
    verify_dataset,
    write_report,
)
from lapc_geo.models import FLAG_KEYS

REQUIRED_FLAGS = {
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
    "community_plan_area",
    "council_district",
    "major_transit_stop",
    "city_boundary",
    "methane_zone",
}


def test_catalog_loads_and_has_required_roles(catalog: Catalog) -> None:
    assert len(catalog) >= 20
    assert catalog.zoning.key == "zoning"
    assert catalog.parcels.key == "parcels"
    assert catalog.boundary is not None and catalog.boundary.key == "city_boundary"
    assert "zoning" in catalog and catalog["zoning"] is catalog[0]


def test_every_entry_has_required_fields(catalog: Catalog) -> None:
    for dataset in catalog:
        assert dataset.title and dataset.publisher and dataset.license
        assert dataset.portal_url, dataset.key
        assert dataset.search_terms, dataset.key
        assert dataset.redistribution in ("ok", "attribution", "runtime_only")
        if dataset.is_derived:
            assert dataset.derived_from in catalog
        else:
            assert dataset.service_url and dataset.service_url.startswith("https://")
            assert "/rest/services/" in dataset.service_url
            assert dataset.service_url_verified is False, "cannot be verified from this environment"


def test_flag_keys_unique_and_cover_contract(catalog: Catalog) -> None:
    flags = [d.flag_key for d in catalog.flagged]
    duplicates = [k for k, n in Counter(flags).items() if n > 1]
    assert not duplicates
    assert set(flags) <= set(FLAG_KEYS)
    assert REQUIRED_FLAGS <= set(flags)


def test_overlay_datasets_use_flag_key_as_dataset_key(catalog: Catalog) -> None:
    for dataset in catalog.overlays:
        assert dataset.key == dataset.flag_key


def test_zoning_and_parcel_field_mappings(catalog: Catalog) -> None:
    assert catalog.zoning.fields["zone_string"] == "ZONE_CMPLT"
    assert catalog.zoning.fields["zone_class"] == "ZONE_CLASS"
    assert catalog.zoning.fields["height_district"] == "HEIGHT_DIST"
    assert catalog.parcels.fields["apn"] == "APN" and catalog.parcels.fields["ain"] == "AIN"
    assert catalog.parcels.fields["situs_address"] == "SitusFullAddress"


def test_hcr_is_derived_from_zoning(catalog: Catalog) -> None:
    hcr = catalog["hcr"]
    assert hcr.is_derived and hcr.derived_from == "zoning" and not hcr.is_loadable
    assert hcr not in catalog.loadable


def test_dataset_model_rejects_overlay_without_flag() -> None:
    base = dict(
        key="x",
        title="t",
        publisher="p",
        service_url="https://h/rest/services/x/FeatureServer/0",
        role="overlay",
        license="l",
        redistribution="ok",
        refresh="weekly",
    )
    with pytest.raises(ValueError):
        Dataset.model_validate(base)
    with pytest.raises(ValueError):
        Dataset.model_validate({**base, "flag_key": "not_a_flag"})
    ok = Dataset.model_validate({**base, "flag_key": "hpoz"})
    assert ok.table == "x" and ok.fixture_filename == "x.geojson"


def test_catalog_rejects_duplicate_keys(catalog: Catalog) -> None:
    with pytest.raises(ValueError):
        Catalog([catalog.zoning, catalog.zoning])


def test_to_records_is_json_serialisable(catalog: Catalog) -> None:
    records = catalog.to_records()
    assert json.dumps(records)
    assert records[0]["key"] == "zoning"


def _mock_transport(handler):  # type: ignore[no-untyped-def]
    return make_client(httpx.MockTransport(handler), attempts=1)


def test_verify_dataset_ok_and_missing_fields(catalog: Catalog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["f"] == "pjson"
        return httpx.Response(
            200,
            json={
                "name": "Zoning",
                "geometryType": "esriGeometryPolygon",
                "fields": [{"name": "ZONE_CMPLT"}, {"name": "ZONE_CLASS"}, {"name": "HEIGHT_DIST"}],
            },
        )

    result = verify_dataset(catalog.zoning, _mock_transport(handler))
    assert result.ok is False and result.missing_fields == ["ZONE_SMRY"]
    assert result.layer_name == "Zoning"

    def handler_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": "B", "fields": [{"name": "CITY"}]})

    assert verify_dataset(catalog["city_boundary"], _mock_transport(handler_ok)).ok is True
    assert verify_dataset(catalog["hcr"], _mock_transport(handler_ok)).ok is True


def test_verify_unreachable_then_discover_proposes_urls(catalog: Catalog, tmp_path: Path) -> None:
    proposed = "https://services5.arcgis.com/abc/arcgis/rest/services/Hillside_Area/FeatureServer/0"

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "geohub.lacity.org":
            assert request.url.params["q"]
            return httpx.Response(
                200,
                json={"features": [{"properties": {"title": "Hillside Area", "url": proposed}}]},
            )
        if host == "www.arcgis.com":
            return httpx.Response(200, json={"results": [{"title": "Other", "url": proposed}]})
        return httpx.Response(404, json={"error": {"code": 404, "message": "nope"}})

    client = _mock_transport(handler)
    results = verify_catalog(Catalog([catalog["hillside_area"]]), client, discover=True)
    assert results[0].ok is False and results[0].status == "unreachable"
    assert results[0].proposals and results[0].proposals[0]["url"] == proposed
    assert len({p["url"] for p in results[0].proposals}) == len(results[0].proposals)

    report = write_report(results, tmp_path / "r.json", catalog.path)
    assert report["summary"] == {"total": 1, "ok": 0, "failed": 1}
    assert json.loads((tmp_path / "r.json").read_text())["results"][0]["key"] == "hillside_area"
    # the YAML is never touched
    assert "service_url_verified: true" not in Path(catalog.path).read_text()


def test_discover_without_results_returns_empty(catalog: Catalog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    assert discover_candidates(catalog["hpoz"], _mock_transport(handler)) == []


def test_cli_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "zoning" in out and "UNVERIFIED" in out
