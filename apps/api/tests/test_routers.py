"""Router tests with the FastAPI TestClient in fixtures mode."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE

from lapc_api.schemas import DISCLAIMER
from lapc_geo import GeocodeFailed


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ok",
        "data_mode": "fixtures",
        "rules_version": body["rules_version"],
        "summary_backend": "template",
        "jobs_mode": "inline",
        "app_db": "sqlite",
        "storage": "local",
        "vision_backend": "deterministic",
        "auth_mode": "none",
        "billing_mode": "off",
    }
    assert body["rules_version"]


def test_rules_r1_1(client: TestClient) -> None:
    response = client.get("/rules/R1-1", params={"lot_area_sqft": 6000})
    assert response.status_code == 200
    body = response.json()
    assert body["zone"]["zone_class"] == "R1"
    assert body["zone"]["zone_description"] == "R1 One-Family Zone (LAMC 12.08)"
    assert body["envelope"]["rules_pack"] == "la_city_residential_zoning"
    keys = {i["key"] for i in body["envelope"]["items"]}
    assert {
        "max_height_ft",
        "front_setback_ft",
        "side_setback_ft",
        "rear_setback_ft",
        "max_rfa_sqft",
    } <= keys
    rfa = next(i for i in body["envelope"]["items"] if i["key"] == "max_rfa_sqft")
    assert rfa["value"] == 2700  # 0.45 x 6,000
    assert body["sb9"]["eligibility"] == "likely"
    assert body["adu"]["allowed"] is True
    assert body["disclaimer"] == DISCLAIMER
    assert body["site"]["lot_area_sqft"] == 6000


def test_rules_hillside_query_and_bracketed_zone(client: TestClient) -> None:
    response = client.get(
        "/rules/[Q]R1-1-HCR",
        params={"hillside": "true", "hcr": "true", "lot_area_sqft": 8000, "average_slope_pct": 40},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["zone"]["qualifiers"] == ["Q"] and body["zone"]["overlays"] == ["HCR"]
    far = next(i for i in body["envelope"]["items"] if i["key"] == "max_far")
    assert far["value"] == 0.4 and far["conditions"] == "hillside_area=true"
    assert any(i["key"] == "hcr_regulations" for i in body["envelope"]["items"])


def test_rules_unknown_zone(client: TestClient) -> None:
    response = client.get("/rules/C2-1")
    assert response.status_code == 200
    body = response.json()
    assert body["zone"]["is_residential"] is False
    assert body["envelope"]["items"] == []
    assert body["sb9"]["eligibility"] == "not_applicable"


def test_rules_rejects_bad_query(client: TestClient) -> None:
    assert client.get("/rules/R1-1", params={"lot_area_sqft": -5}).status_code == 422
    assert client.get("/rules/R1-1", params={"hillside": "maybe"}).status_code == 422


@pytest.mark.parametrize(
    "param", ["lot_area_sqft", "lot_width_ft", "lot_depth_ft", "average_slope_pct"]
)
@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e12"])
def test_rules_rejects_non_finite_floats(client: TestClient, param: str, value: str) -> None:
    """``inf`` used to reach ``math.floor`` in density_limit and surface as a 500."""
    for zone in ("R2-1", "R1-1"):
        assert client.get(f"/rules/{zone}", params={param: value}).status_code == 422, (
            param,
            value,
        )
    assert client.get("/rules/R2-1", params={param: "5000"}).status_code == 200


def test_rules_flood_zone_makes_sb9_conditional(client: TestClient) -> None:
    body = client.get("/rules/R1-1", params={"flood_zone": "true"}).json()
    assert body["sb9"]["eligibility"] == "conditional"
    assert any("65913.4(a)(6)(G)" in r for r in body["sb9"]["reasons"])
    assert body["sb9"]["summary"]


def test_feasibility_does_not_block_the_event_loop(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A slow geocoder must not stall other requests (the report is built in the threadpool)."""
    import asyncio
    import threading
    import time

    import httpx

    from lapc_api.main import create_app
    from lapc_geo import GeocodeResult

    class SlowGeocoder:
        name = "slow"

        def geocode(self, address: str) -> GeocodeResult:
            time.sleep(1.0)
            raise GeocodeFailed(f"slow geocoder gave up on {address!r}")

    app = create_app(settings)

    async def scenario() -> tuple[float, int, int]:
        async with app.router.lifespan_context(app):
            app.state.ctx.geocoder = SlowGeocoder()
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                post = asyncio.create_task(
                    c.post("/feasibility", json={"address": "1 Nowhere St, Los Angeles, CA 90001"})
                )
                # The POST starts on the first yield; if it blocked the loop, this sleep and
                # the health check would both wait for the whole geocode.
                started = time.perf_counter()
                await asyncio.sleep(0.05)
                health = await c.get("/health")
                elapsed = time.perf_counter() - started
                report = await post
                return elapsed, health.status_code, report.status_code

    elapsed, health_status, report_status = asyncio.run(scenario())
    assert health_status == 200 and report_status == 404
    assert elapsed < 0.5, f"/health waited {elapsed:.2f}s behind a blocking geocode"
    assert threading.active_count() >= 1


def test_datasets(client: TestClient) -> None:
    response = client.get("/datasets")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == len(body["datasets"]) >= 20
    assert body["data_mode"] == "fixtures"
    keys = {d["key"] for d in body["datasets"]}
    assert {"zoning", "parcels", "hillside_area", "hpoz", "coastal_zone"} <= keys
    assert "zoning" in body["loaded"]
    zoning = next(d for d in body["datasets"] if d["key"] == "zoning")
    assert {
        "title",
        "publisher",
        "service_url",
        "service_url_verified",
        "fields",
        "role",
        "license",
        "redistribution",
        "refresh",
    } <= set(zoning)


def test_feasibility_validation_errors(client: TestClient) -> None:
    assert client.post("/feasibility", json={}).status_code == 422
    assert client.post("/feasibility", json={"address": "", "apn": ""}).status_code == 422
    assert (
        client.post(
            "/feasibility", json={"address": GETTY_HOUSE, "apn": "5503-016-001"}
        ).status_code
        == 422
    )
    assert client.post("/feasibility", json={"address": GETTY_HOUSE, "bogus": 1}).status_code == 422
    assert client.post("/feasibility", json={"address": 123}).status_code == 422
    assert (
        client.post(
            "/feasibility", content="not json", headers={"content-type": "application/json"}
        ).status_code
        == 422
    )


def test_feasibility_geocode_failed(client: TestClient) -> None:
    response = client.post(
        "/feasibility", json={"address": "1 Nowhere Lane, Los Angeles, CA 90000"}
    )
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert detail["code"] == "geocode_failed"
    assert "no fixture geocode" in detail["message"]


def test_feasibility_parcel_not_found(client: TestClient) -> None:
    response = client.post("/feasibility", json={"apn": "9999-999-999"})
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert detail["code"] == "parcel_not_found"
    assert "9999-999-999" in detail["message"]


def test_feasibility_outside_city(client: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from lapc_geo import GeocodeResult

    ctx = client.app.state.ctx  # type: ignore[attr-defined]

    class FarAway:
        name = "stub"

        def geocode(self, address: str) -> GeocodeResult:
            return GeocodeResult(
                lon=-122.4194, lat=37.7749, matched_address="San Francisco", geocoder="stub"
            )

    monkeypatch.setattr(ctx, "geocoder", FarAway())
    response = client.post("/feasibility", json={"address": "1 Market St, San Francisco, CA"})
    assert response.status_code == 404
    # The fixture boundary is hand-built, so the API must not claim the point is outside the City.
    detail = response.json()["detail"]
    assert detail["code"] == "outside_fixture_coverage"
    assert "offline fixture data" in detail["message"]
    assert "make seed" in detail["message"]


def test_cors_allows_the_web_origin(client: TestClient) -> None:
    response = client.options(
        "/feasibility",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_openapi_documents_the_contract(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {"/feasibility", "/health", "/rules/{zone_string}", "/datasets"}
    assert "404" in schema["paths"]["/feasibility"]["post"]["responses"]
    assert "FeasibilityReport" in schema["components"]["schemas"]
