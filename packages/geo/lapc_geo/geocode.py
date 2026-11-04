"""Address geocoders: US Census (free, no key), Nominatim (free, strict usage policy),
recorded fixtures, and a fallback chain.

Terms (see ``docs/DATA_SOURCES.md``):

* Census Geocoder: public US federal service, no key; be gentle (batch endpoint exists for bulk).
* Nominatim: max 1 request/second, an identifying ``User-Agent`` is mandatory, no heavy use;
  production deployments should use a paid geocoder.

Live calls could not be exercised from the build environment; the parsers follow the published
response shapes and are tested against mocked transports.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx

from .models import GeocodeFailed, GeocodeResult
from .paths import default_fixtures_dir

log = logging.getLogger(__name__)

CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
DEFAULT_NOMINATIM_USER_AGENT = "la-plancheck-dev"
NOMINATIM_MIN_INTERVAL_S = 1.0

_ABBREVIATIONS = {
    "street": "st",
    "avenue": "ave",
    "boulevard": "blvd",
    "drive": "dr",
    "road": "rd",
    "place": "pl",
    "court": "ct",
    "lane": "ln",
    "terrace": "ter",
    "highway": "hwy",
    "parkway": "pkwy",
    "circle": "cir",
    "way": "way",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
    "california": "ca",
    "apartment": "apt",
    "suite": "ste",
}
_PUNCT = re.compile(r"[^\w\s]")
_SPACES = re.compile(r"\s+")


def normalize_address(address: str) -> str:
    """Lower-case, strip punctuation, drop the country and abbreviate street words.

    ``"605 S. Irving Boulevard, Los Angeles, CA 90005, USA"`` and
    ``"605 s irving blvd los angeles ca 90005"`` normalise to the same string.
    """
    text = _PUNCT.sub(" ", (address or "").lower())
    tokens = [_ABBREVIATIONS.get(tok, tok) for tok in _SPACES.split(text) if tok]
    while tokens and tokens[-1] in ("usa", "us", "united", "states"):
        tokens.pop()
    return " ".join(tokens)


@runtime_checkable
class Geocoder(Protocol):
    """Anything that turns an address into a :class:`GeocodeResult`."""

    name: str

    def geocode(self, address: str) -> GeocodeResult:
        """Resolve ``address``; raise :class:`GeocodeFailed` when it cannot."""
        ...


class CensusGeocoder:
    """US Census Bureau one-line address geocoder (``benchmark=Public_AR_Current``)."""

    name = "census"

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        benchmark: str = "Public_AR_Current",
        timeout_s: float = 20.0,
    ) -> None:
        self._client = client or httpx.Client(timeout=timeout_s)
        self.benchmark = benchmark

    def geocode(self, address: str) -> GeocodeResult:
        """Geocode via ``/locations/onelineaddress``; the first match wins."""
        params = {"address": address, "benchmark": self.benchmark, "format": "json"}
        try:
            response = self._client.get(CENSUS_URL, params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GeocodeFailed(f"census geocoder request failed: {exc}") from exc
        matches = (payload.get("result") or {}).get("addressMatches") or []
        if not matches:
            raise GeocodeFailed(f"census geocoder found no match for {address!r}")
        best = matches[0]
        coords = best.get("coordinates") or {}
        try:
            lon, lat = float(coords["x"]), float(coords["y"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GeocodeFailed("census geocoder returned no coordinates") from exc
        return GeocodeResult(
            lon=lon,
            lat=lat,
            matched_address=best.get("matchedAddress") or address,
            geocoder=self.name,
            score=None,
            raw=best,
        )


class NominatimGeocoder:
    """OpenStreetMap Nominatim search, throttled to one request per second."""

    name = "nominatim"

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        user_agent: str | None = None,
        min_interval_s: float = NOMINATIM_MIN_INTERVAL_S,
        sleep: Any = time.sleep,
        clock: Any = time.monotonic,
        timeout_s: float = 20.0,
    ) -> None:
        self.user_agent = (
            user_agent
            or os.environ.get("LAPC_NOMINATIM_USER_AGENT")
            or DEFAULT_NOMINATIM_USER_AGENT
        )
        self._client = client or httpx.Client(timeout=timeout_s)
        self.min_interval_s = min_interval_s
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            elapsed = self._clock() - self._last_request_at
            if elapsed < self.min_interval_s:
                self._sleep(self.min_interval_s - elapsed)
        self._last_request_at = self._clock()

    def geocode(self, address: str) -> GeocodeResult:
        """Geocode via ``/search?format=jsonv2&limit=1&countrycodes=us``."""
        params = {"q": address, "format": "jsonv2", "limit": "1", "countrycodes": "us"}
        headers = {"User-Agent": self.user_agent}
        self._throttle()
        try:
            response = self._client.get(NOMINATIM_URL, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GeocodeFailed(f"nominatim request failed: {exc}") from exc
        if not isinstance(payload, list) or not payload:
            raise GeocodeFailed(f"nominatim found no match for {address!r}")
        best = payload[0]
        try:
            lon, lat = float(best["lon"]), float(best["lat"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GeocodeFailed("nominatim returned no coordinates") from exc
        importance = best.get("importance")
        return GeocodeResult(
            lon=lon,
            lat=lat,
            matched_address=best.get("display_name") or address,
            geocoder=self.name,
            score=float(importance) if importance is not None else None,
            raw=best,
        )


class FixtureGeocoder:
    """Looks addresses up in ``fixtures/geocodes.json`` (normalised matching, offline)."""

    name = "fixture"

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_fixtures_dir() / "geocodes.json"
        self._entries: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            data = json.loads(self.path.read_text())
            entries = data.get("geocodes", data) if isinstance(data, dict) else {}
            for address, entry in entries.items():
                self._entries[normalize_address(address)] = {"address": address, **entry}

    def geocode(self, address: str) -> GeocodeResult:
        """Return the recorded coordinates for ``address`` or raise :class:`GeocodeFailed`."""
        entry = self._entries.get(normalize_address(address))
        if entry is None:
            raise GeocodeFailed(f"no fixture geocode for {address!r} in {self.path}")
        return GeocodeResult(
            lon=float(entry["lon"]),
            lat=float(entry["lat"]),
            matched_address=entry.get("matched_address") or entry["address"],
            geocoder=self.name,
            score=entry.get("score"),
            raw={k: v for k, v in entry.items() if k not in ("lon", "lat")},
        )


class ChainGeocoder:
    """Try each geocoder in order; raise :class:`GeocodeFailed` listing every failure."""

    def __init__(self, geocoders: list[Geocoder]) -> None:
        if not geocoders:
            raise ValueError("ChainGeocoder needs at least one geocoder")
        self.geocoders = list(geocoders)
        self.name = "+".join(g.name for g in self.geocoders)

    def geocode(self, address: str) -> GeocodeResult:
        """Return the first successful result."""
        errors: list[str] = []
        for geocoder in self.geocoders:
            try:
                return geocoder.geocode(address)
            except GeocodeFailed as exc:
                log.info("geocoder %s failed for %r: %s", geocoder.name, address, exc)
                errors.append(f"{geocoder.name}: {exc}")
        raise GeocodeFailed("; ".join(errors))


def get_geocoder(name: str | None = None, *, fixtures_dir: str | Path | None = None) -> Geocoder:
    """Build the geocoder selected by ``name`` or ``LAPC_GEOCODER`` (default ``census``).

    ``census`` returns a chain that falls back to Nominatim; ``nominatim`` and ``fixture`` are
    used alone. The Nominatim ``User-Agent`` comes from ``LAPC_NOMINATIM_USER_AGENT``.
    """
    selected = (name or os.environ.get("LAPC_GEOCODER") or "census").strip().lower()
    if selected == "census":
        return ChainGeocoder([CensusGeocoder(), NominatimGeocoder()])
    if selected == "nominatim":
        return NominatimGeocoder()
    if selected in ("fixture", "fixtures"):
        path = Path(fixtures_dir) / "geocodes.json" if fixtures_dir else None
        return FixtureGeocoder(path)
    raise ValueError(f"unknown geocoder {selected!r}; expected census, nominatim or fixture")
