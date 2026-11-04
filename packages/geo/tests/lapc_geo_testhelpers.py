"""Test doubles shared by the ``lapc_geo`` tests (importable as ``lapc_geo_testhelpers``)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from lapc_geo.catalog import Catalog
from lapc_geo.paths import DEFAULT_FIXTURES_DIR
from lapc_geo.stores.geojson_store import read_feature_collection

FIXTURES_DIR = DEFAULT_FIXTURES_DIR


class FakeFeatureSource:
    """In-memory :class:`lapc_geo.arcgis.FeatureSource` keyed by service URL."""

    def __init__(self, data: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.data = data or {}
        self.calls: list[dict[str, Any]] = []

    def layer_info(self, service_url: str) -> dict[str, Any]:
        return {"name": service_url.rsplit("/", 2)[-2], "fields": []}

    def query_page(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        offset: int = 0,
        page_size: int = 1000,
    ) -> tuple[list[dict[str, Any]], bool]:
        self.calls.append(
            {"url": service_url, "where": where, "geometry": geometry, "offset": offset}
        )
        features = self.data.get(service_url, [])
        page = features[offset : offset + page_size]
        return page, offset + len(page) < len(features)

    def iter_features(
        self,
        service_url: str,
        *,
        where: str = "1=1",
        geometry: dict[str, Any] | None = None,
        out_fields: str = "*",
        page_size: int = 1000,
    ) -> Iterator[dict[str, Any]]:
        self.calls.append({"url": service_url, "where": where, "geometry": geometry})
        return iter(self.data.get(service_url, []))


def fixture_source(catalog: Catalog, fixtures_dir: Path = FIXTURES_DIR) -> FakeFeatureSource:
    """A fake source that serves the shipped fixtures for every catalogue service URL."""
    data: dict[str, list[dict[str, Any]]] = {}
    for dataset in catalog.loadable:
        path = fixtures_dir / dataset.fixture_filename
        if path.exists() and dataset.service_url:
            data[dataset.service_url], _ = read_feature_collection(path)
    return FakeFeatureSource(data)
