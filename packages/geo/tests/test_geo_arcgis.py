"""ArcGIS REST client: pagination, exceededTransferLimit, geometry filters, retries, throttling."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from lapc_geo.arcgis import (
    ArcGISClient,
    ArcGISError,
    envelope_filter,
    geojson_to_esri_polygon,
    geometry_params,
    make_client,
    point_filter,
    polygon_filter,
)

URL = "https://example.com/arcgis/rest/services/Zoning/FeatureServer/0"


def _feature(i: int) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": i,
        "properties": {"OBJECTID": i, "ZONE_CMPLT": "R1-1"},
        "geometry": {"type": "Point", "coordinates": [-118.3 + i * 1e-4, 34.0]},
    }


def _paged_handler(total: int, page_cap: int, *, flag_style: str = "top"):
    """Server that honours resultOffset/resultRecordCount but caps pages at ``page_cap``."""
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        assert params["f"] == "geojson" and params["outSR"] == "4326"
        offset = int(params.get("resultOffset", 0))
        count = min(int(params.get("resultRecordCount", 1000)), page_cap)
        feats = [_feature(i) for i in range(offset, min(offset + count, total))]
        exceeded = offset + len(feats) < total
        body: dict[str, Any] = {"type": "FeatureCollection", "features": feats}
        if exceeded:
            if flag_style == "top":
                body["exceededTransferLimit"] = True
            else:
                body["properties"] = {"exceededTransferLimit": True}
        return httpx.Response(200, json=body)

    handler.seen = seen  # type: ignore[attr-defined]
    return handler


def test_pagination_follows_exceeded_transfer_limit() -> None:
    handler = _paged_handler(total=2500, page_cap=1000)
    client = make_client(httpx.MockTransport(handler))
    features = client.fetch_all(URL, page_size=1000)
    assert len(features) == 2500
    assert [f["id"] for f in features] == list(range(2500))
    assert [p["resultOffset"] for p in handler.seen] == ["0", "1000", "2000"]


def test_pagination_handles_server_capped_pages_with_properties_flag() -> None:
    # Service caps at 7 per page even though we ask for 100; the flag sits under "properties".
    handler = _paged_handler(total=20, page_cap=7, flag_style="properties")
    client = make_client(httpx.MockTransport(handler))
    features = client.fetch_all(URL, page_size=100)
    assert len(features) == 20
    assert len(handler.seen) == 3


def test_empty_layer_stops_after_one_request() -> None:
    handler = _paged_handler(total=0, page_cap=1000)
    client = make_client(httpx.MockTransport(handler))
    assert client.fetch_all(URL) == []
    assert len(handler.seen) == 1


def test_query_page_reports_flag_and_on_page_callback() -> None:
    handler = _paged_handler(total=3, page_cap=2)
    client = make_client(httpx.MockTransport(handler))
    feats, exceeded = client.query_page(URL, offset=0, page_size=2)
    assert len(feats) == 2 and exceeded is True
    seen_pages: list[tuple[int, int]] = []
    list(client.iter_features(URL, page_size=2, on_page=lambda off, n: seen_pages.append((off, n))))
    assert seen_pages == [(2, 2), (3, 1)]


def test_geometry_filters_become_arcgis_params() -> None:
    env = geometry_params(envelope_filter(-118.7, 33.7, -118.1, 34.4), "esriSpatialRelIntersects")
    assert env["geometryType"] == "esriGeometryEnvelope" and env["inSR"] == "4326"
    assert env["geometry"] == "-118.7,33.7,-118.1,34.4"
    pt = geometry_params(point_filter(-118.3, 34.06), "esriSpatialRelWithin")
    assert pt == {
        "inSR": "4326",
        "spatialRel": "esriSpatialRelWithin",
        "geometry": "-118.3,34.06",
        "geometryType": "esriGeometryPoint",
    }
    poly = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    params = geometry_params(polygon_filter(poly), "esriSpatialRelIntersects")
    assert params["geometryType"] == "esriGeometryPolygon"
    assert json.loads(params["geometry"])["rings"] == [[[0, 0], [1, 0], [1, 1], [0, 0]]]
    assert geometry_params(None, "x") == {}
    with pytest.raises(ValueError):
        geometry_params({"type": "circle"}, "x")


def test_multipolygon_rings_flatten() -> None:
    mp = {
        "type": "MultiPolygon",
        "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 0]]], [[[5, 5], [6, 5], [6, 6], [5, 5]]]],
    }
    assert len(geojson_to_esri_polygon(mp)["rings"]) == 2
    with pytest.raises(ValueError):
        geojson_to_esri_polygon({"type": "Point", "coordinates": [0, 0]})


def test_where_and_geometry_are_sent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        assert p["where"] == "ZONE_CLASS='R1'"
        assert p["geometryType"] == "esriGeometryPoint"
        return httpx.Response(200, json={"type": "FeatureCollection", "features": [_feature(1)]})

    client = make_client(httpx.MockTransport(handler))
    feats = client.fetch_all(URL, where="ZONE_CLASS='R1'", geometry=point_filter(-118.3, 34.0))
    assert len(feats) == 1


def test_retries_transient_errors_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)
        if calls["n"] == 2:
            return httpx.Response(200, json={"error": {"code": 500, "message": "busy"}})
        if calls["n"] == 3:
            raise httpx.ConnectError("boom")
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    slept: list[float] = []
    client = make_client(httpx.MockTransport(handler), attempts=5, sleep=slept.append)
    assert client.fetch_all(URL) == []
    assert calls["n"] == 4 and len(slept) == 3


def test_permanent_arcgis_error_is_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"error": {"code": 400, "message": "Invalid where"}})

    client = make_client(httpx.MockTransport(handler), attempts=3, sleep=lambda s: None)
    with pytest.raises(ArcGISError, match="400"):
        client.fetch_all(URL)
    assert calls["n"] == 1


def test_layer_info_and_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/query"):
            assert request.url.params["returnCountOnly"] == "true"
            return httpx.Response(200, json={"count": 42})
        return httpx.Response(200, json={"name": "Zoning", "fields": [{"name": "ZONE_CMPLT"}]})

    client = make_client(httpx.MockTransport(handler))
    assert client.layer_info(URL)["name"] == "Zoning"
    assert client.count(URL) == 42


def test_throttle_spaces_requests() -> None:
    now = {"t": 100.0}
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now["t"] += s

    handler = _paged_handler(total=3, page_cap=1)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = ArcGISClient(http, min_interval_s=0.5, sleep=sleep, clock=lambda: now["t"])
    client.fetch_all(URL, page_size=1)
    # 3 full pages + one trailing empty page (a full last page cannot be told from "more to come")
    assert client.request_count == 4
    assert len(slept) == 3 and all(abs(s - 0.5) < 1e-9 for s in slept)
