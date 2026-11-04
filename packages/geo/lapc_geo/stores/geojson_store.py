"""Offline :class:`ParcelStore` backed by the recorded GeoJSON fixtures (Shapely STRtree)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely import STRtree
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from ..apn import normalize_apn
from ..catalog import Catalog, load_catalog
from ..geometry import area_fractions, build_overlay_hit, build_parcel, build_zoning_hit, to_shape
from ..models import Dataset, OverlayHit, Parcel, ZoningHit
from ..paths import default_fixtures_dir

log = logging.getLogger(__name__)


@dataclass
class _Layer:
    dataset: Dataset
    geoms: list[BaseGeometry] = field(default_factory=list)
    attrs: list[dict[str, Any]] = field(default_factory=list)
    tree: STRtree | None = None
    recorded_at: str | None = None

    def query(self, geom: BaseGeometry) -> list[int]:
        """Indices of features whose geometry intersects ``geom``."""
        if self.tree is None:
            return []
        return [int(i) for i in self.tree.query(geom, predicate="intersects")]


def read_feature_collection(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Return ``(features, recorded_at)`` from a fixture GeoJSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    features = data.get("features") or []
    recorded_at = data.get("lapc_recorded_at")
    return features, recorded_at


class GeoJsonStore:
    """Loads ``<fixtures_dir>/<key>.geojson`` for every catalogue dataset that has a file.

    Datasets without a file are *not loaded* (their flags resolve to ``unknown``); a file with
    zero features is loaded and resolves to ``no``.
    """

    mode = "fixtures"

    def __init__(
        self, fixtures_dir: str | Path | None = None, catalog: Catalog | None = None
    ) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else default_fixtures_dir()
        self.catalog = catalog or load_catalog()
        self._layers: dict[str, _Layer] = {}
        for dataset in self.catalog.loadable:
            path = self.fixtures_dir / dataset.fixture_filename
            if not path.exists():
                continue
            self._layers[dataset.key] = self._load_layer(dataset, path)

    @staticmethod
    def _load_layer(dataset: Dataset, path: Path) -> _Layer:
        features, recorded_at = read_feature_collection(path)
        layer = _Layer(dataset=dataset, recorded_at=recorded_at)
        for feature in features:
            geometry = feature.get("geometry")
            if not geometry:
                continue
            geom = to_shape(shape(geometry))
            if geom.is_empty:
                continue
            layer.geoms.append(geom)
            layer.attrs.append(dict(feature.get("properties") or {}))
        if layer.geoms:
            layer.tree = STRtree(layer.geoms)
        log.debug("fixture %s: %d features", path.name, len(layer.geoms))
        return layer

    # -- introspection -----------------------------------------------------------------------
    def loaded_datasets(self) -> set[str]:
        """Keys with a fixture file, plus derived datasets whose source is loaded."""
        loaded = set(self._layers)
        for dataset in self.catalog:
            if dataset.is_derived and dataset.derived_from in loaded:
                loaded.add(dataset.key)
        return loaded

    def vintage(self) -> dict[str, str | None]:
        """``lapc_recorded_at`` of each fixture (``None`` for hand-built or missing files)."""
        out: dict[str, str | None] = {}
        for dataset in self.catalog:
            if dataset.is_derived and dataset.derived_from:
                layer = self._layers.get(dataset.derived_from)
            else:
                layer = self._layers.get(dataset.key)
            out[dataset.key] = layer.recorded_at if layer else None
        return out

    def feature_count(self, key: str) -> int:
        """Number of features loaded for ``key`` (0 when not loaded)."""
        layer = self._layers.get(key)
        return len(layer.geoms) if layer else 0

    # -- parcels -----------------------------------------------------------------------------
    def _parcel_layer(self) -> _Layer | None:
        return self._layers.get(self.catalog.parcels.key)

    def _make_parcel(self, layer: _Layer, index: int) -> Parcel:
        return build_parcel(
            layer.attrs[index],
            layer.geoms[index],
            dataset=layer.dataset,
            source_dataset=layer.dataset.key,
        )

    def parcel_at_point(self, lon: float, lat: float) -> Parcel | None:
        """Smallest parcel polygon containing the point (handles stacked condo parcels)."""
        layer = self._parcel_layer()
        if layer is None:
            return None
        point = Point(lon, lat)
        hits = [i for i in layer.query(point) if layer.geoms[i].intersects(point)]
        if not hits:
            return None
        best = min(hits, key=lambda i: layer.geoms[i].area)
        return self._make_parcel(layer, best)

    def parcel_by_apn(self, apn: str) -> Parcel | None:
        """Match ``apn`` (any accepted form) against the layer's APN / AIN attributes."""
        layer = self._parcel_layer()
        if layer is None:
            return None
        try:
            wanted = normalize_apn(apn)
        except ValueError:
            return None
        fields = layer.dataset.fields
        names = [fields.get("apn", "APN"), fields.get("ain", "AIN")]
        for index, attrs in enumerate(layer.attrs):
            for name in names:
                value = attrs.get(name)
                if value in (None, ""):
                    continue
                try:
                    if normalize_apn(str(value)) == wanted:
                        return self._make_parcel(layer, index)
                except ValueError:
                    continue
        return None

    # -- intersections -----------------------------------------------------------------------
    def _fractions(
        self, layer: _Layer, geometry: dict[str, Any] | BaseGeometry
    ) -> list[tuple[int, float]]:
        geom = to_shape(geometry)
        candidates = ((i, layer.geoms[i]) for i in layer.query(geom))
        return area_fractions(geom, candidates)

    def zoning_for(self, geometry: dict[str, Any]) -> list[ZoningHit]:
        """Zoning hits sorted by area fraction (slivers < 2 % dropped)."""
        layer = self._layers.get(self.catalog.zoning.key)
        if layer is None:
            return []
        return [
            build_zoning_hit(layer.attrs[i], fraction, layer.dataset)
            for i, fraction in self._fractions(layer, geometry)
        ]

    def overlays_for(self, geometry: dict[str, Any]) -> list[OverlayHit]:
        """One :class:`OverlayHit` per intersecting overlay / hazard feature."""
        hits: list[OverlayHit] = []
        for dataset in self.catalog.overlays:
            layer = self._layers.get(dataset.key)
            if layer is None:
                continue
            for i, fraction in self._fractions(layer, geometry):
                hits.append(build_overlay_hit(layer.attrs[i], fraction, dataset))
        return hits

    def within_city(self, lon: float, lat: float) -> bool | None:
        """Point-in-boundary test; ``None`` when the boundary fixture is absent."""
        boundary = self.catalog.boundary
        layer = self._layers.get(boundary.key) if boundary else None
        if layer is None:
            return None
        point = Point(lon, lat)
        return any(layer.geoms[i].intersects(point) for i in layer.query(point))
