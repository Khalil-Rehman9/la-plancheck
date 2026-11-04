"""Geocoders against mocked transports, the fixture geocoder and the chain."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from lapc_geo import (
    CensusGeocoder,
    ChainGeocoder,
    FixtureGeocoder,
    GeocodeFailed,
    Geocoder,
    NominatimGeocoder,
    get_geocoder,
)
from lapc_geo.geocode import normalize_address

ADDRESS = "605 S Irving Blvd, Los Angeles, CA 90005"


def _census_payload(matches: list[dict]) -> dict:
    return {"result": {"input": {}, "addressMatches": matches}}


def test_normalize_address_equivalence() -> None:
    a = normalize_address("605 S. Irving Boulevard, Los Angeles, California 90005, USA")
    b = normalize_address("605 s irving blvd los angeles ca 90005")
    assert a == b == "605 s irving blvd los angeles ca 90005"
    assert normalize_address("2607 Glendower Avenue") == "2607 glendower ave"


def test_census_geocoder_parses_first_match() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "geocoding.geo.census.gov"
        assert request.url.params["benchmark"] == "Public_AR_Current"
        assert request.url.params["address"] == ADDRESS
        return httpx.Response(
            200,
            json=_census_payload(
                [
                    {
                        "matchedAddress": "605 S IRVING BLVD, LOS ANGELES, CA, 90005",
                        "coordinates": {"x": -118.3185, "y": 34.0652},
                    },
                    {"matchedAddress": "other", "coordinates": {"x": 0, "y": 0}},
                ]
            ),
        )

    geocoder = CensusGeocoder(httpx.Client(transport=httpx.MockTransport(handler)))
    result = geocoder.geocode(ADDRESS)
    assert result.geocoder == "census"
    assert result.point == (-118.3185, 34.0652)
    assert result.matched_address.startswith("605 S IRVING")


def test_census_geocoder_no_match_and_http_error() -> None:
    empty = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=_census_payload([])))
    )
    with pytest.raises(GeocodeFailed, match="no match"):
        CensusGeocoder(empty).geocode(ADDRESS)
    broken = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(502)))
    with pytest.raises(GeocodeFailed, match="request failed"):
        CensusGeocoder(broken).geocode(ADDRESS)


def test_nominatim_geocoder_sends_user_agent_and_parses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["User-Agent"] == "la-plancheck-test (dev@example.com)"
        p = request.url.params
        assert p["format"] == "jsonv2" and p["limit"] == "1" and p["countrycodes"] == "us"
        return httpx.Response(
            200,
            json=[
                {
                    "lat": "34.1163",
                    "lon": "-118.2935",
                    "display_name": "Ennis House, Glendower Avenue, Los Angeles",
                    "importance": 0.61,
                }
            ],
        )

    geocoder = NominatimGeocoder(
        httpx.Client(transport=httpx.MockTransport(handler)),
        user_agent="la-plancheck-test (dev@example.com)",
    )
    result = geocoder.geocode("2607 Glendower Ave, Los Angeles, CA 90027")
    assert result.geocoder == "nominatim" and result.score == 0.61
    assert result.lat == 34.1163 and result.lon == -118.2935


def test_nominatim_rate_limit_one_per_second() -> None:
    now = {"t": 0.0}
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now["t"] += s

    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=[{"lat": "1", "lon": "2", "display_name": "x"}])
        )
    )
    geocoder = NominatimGeocoder(client, user_agent="t", sleep=sleep, clock=lambda: now["t"])
    geocoder.geocode("a")
    now["t"] += 0.2
    geocoder.geocode("b")
    assert len(slept) == 1 and abs(slept[0] - 0.8) < 1e-9


def test_nominatim_user_agent_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAPC_NOMINATIM_USER_AGENT", "from-env")
    assert NominatimGeocoder(httpx.Client()).user_agent == "from-env"


def test_nominatim_empty_result_fails() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    with pytest.raises(GeocodeFailed):
        NominatimGeocoder(client, user_agent="t").geocode("nowhere")


def test_fixture_geocoder_matches_normalised_forms(fixture_geocoder: FixtureGeocoder) -> None:
    result = fixture_geocoder.geocode("605 S. IRVING BOULEVARD, LOS ANGELES, CA 90005, USA")
    assert result.geocoder == "fixture"
    assert result.point == (-118.3185, 34.0652)
    with pytest.raises(GeocodeFailed):
        fixture_geocoder.geocode("1 Nowhere St, Los Angeles, CA")


def test_fixture_geocoder_missing_file(tmp_path: Path) -> None:
    geocoder = FixtureGeocoder(tmp_path / "geocodes.json")
    with pytest.raises(GeocodeFailed):
        geocoder.geocode(ADDRESS)


def test_chain_falls_back_and_aggregates_errors(fixture_geocoder: FixtureGeocoder) -> None:
    failing = CensusGeocoder(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    )
    chain = ChainGeocoder([failing, fixture_geocoder])
    assert chain.name == "census+fixture"
    assert chain.geocode(ADDRESS).geocoder == "fixture"
    with pytest.raises(GeocodeFailed) as exc:
        ChainGeocoder([failing]).geocode(ADDRESS)
    assert "census:" in str(exc.value)
    with pytest.raises(ValueError):
        ChainGeocoder([])


def test_get_geocoder_selection(monkeypatch: pytest.MonkeyPatch, fixtures_dir: Path) -> None:
    monkeypatch.delenv("LAPC_GEOCODER", raising=False)
    default = get_geocoder()
    assert isinstance(default, ChainGeocoder) and default.name == "census+nominatim"
    assert isinstance(get_geocoder("nominatim"), NominatimGeocoder)
    fixture = get_geocoder("fixture", fixtures_dir=fixtures_dir)
    assert isinstance(fixture, FixtureGeocoder) and isinstance(fixture, Geocoder)
    monkeypatch.setenv("LAPC_GEOCODER", "fixture")
    assert isinstance(get_geocoder(), FixtureGeocoder)
    with pytest.raises(ValueError):
        get_geocoder("google")
