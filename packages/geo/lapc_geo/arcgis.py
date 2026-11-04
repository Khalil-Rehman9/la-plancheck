"""Paginated ArcGIS REST ``query`` client (FeatureServer / MapServer layers).

* ``f=geojson``, ``outSR=4326``; pages with ``resultOffset`` / ``resultRecordCount`` and keeps
  going while the service reports ``exceededTransferLimit``.
* Optional geometry filter (envelope, point or polygon in EPSG:4326) and ``where`` clause.
* Retries transient failures with ``tenacity``; polite minimum spacing between requests.
* Everything goes through one :class:`FeatureSource` protocol so loaders can be tested with a
  fake, and through ``httpx`` so transports can be mocked.

NOTE: the real services (GeoHub, LA County eGIS, CGS, FEMA) could not be reached from the
build environment; the request/response shapes follow the ArcGIS REST API documentation and
were exercised against mocked transports only.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from typing import Any, Protocol

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 1000
DEFAULT_TIMEOUT_S = 90.0
DEFAULT_MIN_INTERVAL_S = 0.25
USER_AGENT = "la-plancheck/0.1 (+https://github.com/la-plancheck)"


class ArcGISError(RuntimeError):
    """The service returned an ArcGIS JSON error or malformed payload."""


class ArcGISTransientError(ArcGISError):
    """A retryable failure (5xx, timeouts, ArcGIS error codes >= 500)."""


class FeatureSource(Protocol):
    """Minimal interface the loaders and fixture recorder depend on (mockable)."""

    def layer_info(self, service_url: str) -> dict[str, Any]:
        """Return the layer metadata (``f=pjson`` of the layer URL)."""
        ...

    def query_page(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        offset: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Return one page of GeoJSON features and the ``exceededTransferLimit`` flag."""
        ...

    def iter_features(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Iterator[dict[str, Any]]:
        """Yield GeoJSON features (EPSG:4326) for the query."""
        ...


def envelope_filter(xmin: float, ymin: float, xmax: float, ymax: float) -> dict[str, Any]:
    """Build an EPSG:4326 envelope geometry filter."""
    return {"type": "envelope", "bbox": [xmin, ymin, xmax, ymax]}


def point_filter(lon: float, lat: float) -> dict[str, Any]:
    """Build an EPSG:4326 point geometry filter (``esriSpatialRelIntersects``)."""
    return {"type": "point", "coordinates": [lon, lat]}


def polygon_filter(geojson_geometry: dict[str, Any]) -> dict[str, Any]:
    """Build a geometry filter from a GeoJSON Polygon/MultiPolygon."""
    return {"type": "polygon", "geometry": geojson_geometry}


def geojson_to_esri_polygon(geometry: dict[str, Any]) -> dict[str, Any]:
    """Convert a GeoJSON Polygon/MultiPolygon to an Esri polygon JSON with ``rings``."""
    gtype = geometry.get("type")
    coords = geometry.get("coordinates", [])
    if gtype == "Polygon":
        rings = [list(map(list, ring)) for ring in coords]
    elif gtype == "MultiPolygon":
        rings = [list(map(list, ring)) for poly in coords for ring in poly]
    else:
        raise ValueError(f"geometry filter needs a Polygon/MultiPolygon, got {gtype!r}")
    return {"rings": rings, "spatialReference": {"wkid": 4326}}


def geometry_params(geometry: dict[str, Any] | None, spatial_rel: str) -> dict[str, str]:
    """Translate one of the ``*_filter`` dicts into ArcGIS query parameters."""
    if geometry is None:
        return {}
    kind = geometry["type"]
    params = {"inSR": "4326", "spatialRel": spatial_rel}
    if kind == "envelope":
        params["geometry"] = ",".join(str(v) for v in geometry["bbox"])
        params["geometryType"] = "esriGeometryEnvelope"
    elif kind == "point":
        lon, lat = geometry["coordinates"]
        params["geometry"] = f"{lon},{lat}"
        params["geometryType"] = "esriGeometryPoint"
    elif kind == "polygon":
        params["geometry"] = json.dumps(geojson_to_esri_polygon(geometry["geometry"]))
        params["geometryType"] = "esriGeometryPolygon"
    else:
        raise ValueError(f"unknown geometry filter type {kind!r}")
    return params


def _raise_for_arcgis_error(payload: Any, url: str) -> None:
    if isinstance(payload, dict) and "error" in payload:
        err = payload["error"]
        code = int(err.get("code", 0) or 0) if isinstance(err, dict) else 0
        message = err.get("message", err) if isinstance(err, dict) else err
        if code >= 500 or code == 429:
            raise ArcGISTransientError(f"{url}: ArcGIS error {code}: {message}")
        raise ArcGISError(f"{url}: ArcGIS error {code}: {message}")


class ArcGISClient:
    """HTTP client for ArcGIS REST layers.

    Parameters
    ----------
    client:
        An ``httpx.Client``; pass one with ``transport=httpx.MockTransport(...)`` in tests.
    min_interval_s:
        Minimum spacing between requests (polite rate limiting).
    spatial_rel:
        Default ``spatialRel`` for geometry filters.
    attempts:
        Total attempts per request (transport errors, 5xx and 429 are retried with backoff).
    sleep / clock:
        Injectable for tests; ``sleep`` is also handed to tenacity so retries do not block.
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        min_interval_s: float = DEFAULT_MIN_INTERVAL_S,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        spatial_rel: str = "esriSpatialRelIntersects",
        attempts: int = 4,
        sleep: Any = time.sleep,
        clock: Any = time.monotonic,
    ) -> None:
        self._client = client or httpx.Client(
            timeout=timeout_s, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self._owns_client = client is None
        self.min_interval_s = min_interval_s
        self.spatial_rel = spatial_rel
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self.request_count = 0
        self._retrying = Retrying(
            reraise=True,
            stop=stop_after_attempt(attempts),
            wait=wait_exponential(multiplier=0.5, min=0.5, max=8),
            retry=retry_if_exception_type((httpx.TransportError, ArcGISTransientError)),
            sleep=sleep,
        )

    def close(self) -> None:
        """Close the underlying ``httpx.Client`` if this instance created it."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> ArcGISClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- low level ---------------------------------------------------------------------------
    def _throttle(self) -> None:
        if self._last_request_at is not None and self.min_interval_s > 0:
            elapsed = self._clock() - self._last_request_at
            if elapsed < self.min_interval_s:
                self._sleep(self.min_interval_s - elapsed)
        self._last_request_at = self._clock()

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """GET ``url`` and return parsed JSON, retrying transport errors and 5xx responses."""
        return self._retrying(self._get_json_once, url, params)

    def _get_json_once(self, url: str, params: dict[str, Any] | None) -> Any:
        self._throttle()
        self.request_count += 1
        response = self._client.get(url, params=params)
        if response.status_code >= 500 or response.status_code == 429:
            raise ArcGISTransientError(f"{url}: HTTP {response.status_code}")
        if response.status_code >= 400:
            raise ArcGISError(f"{url}: HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ArcGISError(f"{url}: response is not JSON") from exc
        _raise_for_arcgis_error(payload, url)
        return payload

    # -- FeatureSource -----------------------------------------------------------------------
    def layer_info(self, service_url: str) -> dict[str, Any]:
        """Return layer metadata (``?f=pjson``)."""
        payload = self.get_json(service_url.rstrip("/"), {"f": "pjson"})
        if not isinstance(payload, dict) or "fields" not in payload and "type" not in payload:
            raise ArcGISError(f"{service_url}: not an ArcGIS layer description")
        return payload

    def count(
        self, service_url: str, *, where: str = "1=1", geometry: dict[str, Any] | None = None
    ) -> int:
        """Return the number of features matching the filter (``returnCountOnly``)."""
        params: dict[str, Any] = {"where": where, "returnCountOnly": "true", "f": "json"}
        params.update(geometry_params(geometry, self.spatial_rel))
        payload = self.get_json(service_url.rstrip("/") + "/query", params)
        return int(payload.get("count", 0))

    def query_page(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        offset: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Fetch one page; return ``(features, exceeded_transfer_limit)``."""
        params: dict[str, Any] = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
            "resultOffset": str(offset),
            "resultRecordCount": str(page_size),
        }
        params.update(geometry_params(geometry, self.spatial_rel))
        payload = self.get_json(service_url.rstrip("/") + "/query", params)
        if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
            raise ArcGISError(f"{service_url}: expected a GeoJSON FeatureCollection")
        features = payload.get("features") or []
        exceeded = bool(
            payload.get("exceededTransferLimit")
            or (payload.get("properties") or {}).get("exceededTransferLimit")
        )
        return features, exceeded

    def iter_features(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        page_size: int = DEFAULT_PAGE_SIZE,
        start_offset: int = 0,
        on_page: Any = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield every GeoJSON feature, paging until the service stops reporting more.

        ``on_page(next_offset, n_features)`` is called after each page (used for resumable loads).
        """
        offset = start_offset
        while True:
            features, exceeded = self.query_page(
                service_url,
                where=where,
                geometry=geometry,
                out_fields=out_fields,
                offset=offset,
                page_size=page_size,
            )
            yield from features
            offset += len(features)
            if on_page is not None:
                on_page(offset, len(features))
            log.debug("%s: fetched %d features (offset now %d)", service_url, len(features), offset)
            if not features or (not exceeded and len(features) < page_size):
                break

    def fetch_all(self, service_url: str, **kwargs: Any) -> list[dict[str, Any]]:
        """Materialise :meth:`iter_features` into a list."""
        return list(self.iter_features(service_url, **kwargs))


def make_client(transport: httpx.BaseTransport | None = None, **kwargs: Any) -> ArcGISClient:
    """Convenience constructor; pass an ``httpx.MockTransport`` in tests."""
    if transport is None:
        return ArcGISClient(**kwargs)
    http = httpx.Client(transport=transport, headers={"User-Agent": USER_AGENT})
    kwargs.setdefault("min_interval_s", 0.0)
    return ArcGISClient(http, **kwargs)
