"""Re-record the offline fixtures from the live services: ``python -m lapc_geo.record_fixtures``.

For every site in ``fixtures/sites.json``: geocode the address, fetch the parcel polygon at that
point, then query every catalogue layer with the parcel geometry. Features are merged (by source
id) into ``fixtures/<key>.geojson``; ``geocodes.json`` is rewritten; each site gets
``verified: true`` + ``recorded_at`` and an ``observed`` block (what the recorded data actually
says) next to the hand-entered ``expected`` block, which is left untouched for a human to compare.

This cannot run from the build environment (GeoHub / Census / Nominatim are blocked there); the
tests drive it with a fake :class:`~lapc_geo.arcgis.FeatureSource` and a stub geocoder.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shapely.geometry import Point, shape

from .arcgis import ArcGISClient, FeatureSource, point_filter, polygon_filter
from .catalog import Catalog, load_catalog
from .geocode import Geocoder, get_geocoder
from .load import source_id_for
from .models import Dataset, GeocodeResult
from .paths import default_fixtures_dir
from .stores.geojson_store import GeoJsonStore

log = logging.getLogger(__name__)


@dataclass
class RecordSummary:
    """What :func:`record_fixtures` wrote."""

    recorded_at: str
    sites: dict[str, dict[str, Any]] = field(default_factory=dict)
    feature_counts: dict[str, int] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)


def read_sites(path: Path) -> dict[str, Any]:
    """Load ``sites.json`` (``{"provenance": ..., "sites": [...]}``)."""
    return json.loads(path.read_text(encoding="utf-8"))


def _feature_collection(
    dataset: Dataset, features: list[dict[str, Any]], recorded_at: str
) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "lapc_dataset_key": dataset.key,
        "lapc_recorded_at": recorded_at,
        "lapc_source_url": dataset.service_url,
        "features": features,
    }


def _pick_parcel(features: list[dict[str, Any]], point: Point) -> dict[str, Any] | None:
    """Smallest polygon containing the point (mirrors the stores' behaviour)."""
    containing = []
    for feature in features:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        geom = shape(geometry)
        if not geom.is_valid:
            geom = geom.buffer(0)
        if geom.intersects(point):
            containing.append((geom.area, feature))
    if not containing:
        return None
    containing.sort(key=lambda item: item[0])
    return containing[0][1]


def record_fixtures(
    *,
    sites_path: Path | None = None,
    fixtures_dir: Path | None = None,
    catalog: Catalog | None = None,
    source: FeatureSource,
    geocoder: Geocoder,
    now: datetime | None = None,
) -> RecordSummary:
    """Record fixtures for every site (see module docstring); returns a :class:`RecordSummary`."""
    fixtures_dir = fixtures_dir or default_fixtures_dir()
    sites_path = sites_path or fixtures_dir / "sites.json"
    catalog = catalog or load_catalog()
    recorded_at = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    summary = RecordSummary(recorded_at=recorded_at)

    sites_doc = read_sites(sites_path)
    parcels_ds = catalog.parcels
    merged: dict[str, dict[str, dict[str, Any]]] = {d.key: {} for d in catalog.loadable}
    geocodes: dict[str, dict[str, Any]] = {}
    site_geocodes: dict[str, GeocodeResult] = {}

    for site in sites_doc.get("sites", []):
        site_id, address = site["id"], site["address"]
        try:
            result = geocoder.geocode(address)
        except Exception as exc:  # noqa: BLE001 - keep recording the other sites
            summary.failures[site_id] = f"geocode failed: {exc}"
            log.error("%s: geocode failed: %s", site_id, exc)
            continue
        site_geocodes[site_id] = result
        geocodes[address] = {
            "lon": result.lon,
            "lat": result.lat,
            "matched_address": result.matched_address,
            "geocoder": result.geocoder,
            "recorded_at": recorded_at,
        }
        point = Point(result.lon, result.lat)
        parcel_features = list(
            source.iter_features(
                parcels_ds.service_url or "", geometry=point_filter(result.lon, result.lat)
            )
        )
        parcel = _pick_parcel(parcel_features, point)
        if parcel is None:
            summary.failures[site_id] = "no parcel at geocoded point"
            log.error("%s: no parcel at (%s, %s)", site_id, result.lon, result.lat)
            continue
        merged[parcels_ds.key][source_id_for(parcels_ds, parcel)] = parcel
        parcel_geometry = parcel["geometry"]

        for dataset in catalog.loadable:
            if dataset.key == parcels_ds.key or not dataset.service_url:
                continue
            geometry_filter = (
                point_filter(result.lon, result.lat)
                if dataset.role == "boundary"
                else polygon_filter(parcel_geometry)
            )
            try:
                features = list(
                    source.iter_features(
                        dataset.service_url, where=dataset.where or "1=1", geometry=geometry_filter
                    )
                )
            except Exception as exc:  # noqa: BLE001 - record what we can, report the rest
                summary.failures[f"{site_id}/{dataset.key}"] = str(exc)
                log.error("%s: %s query failed: %s", site_id, dataset.key, exc)
                continue
            for feature in features:
                merged[dataset.key][source_id_for(dataset, feature)] = feature
            log.info("%s: %s -> %d features", site_id, dataset.key, len(features))

    fixtures_dir.mkdir(parents=True, exist_ok=True)
    for dataset in catalog.loadable:
        features = list(merged[dataset.key].values())
        (fixtures_dir / dataset.fixture_filename).write_text(
            json.dumps(_feature_collection(dataset, features, recorded_at), indent=1) + "\n",
            encoding="utf-8",
        )
        summary.feature_counts[dataset.key] = len(features)

    (fixtures_dir / "geocodes.json").write_text(
        json.dumps(
            {
                "recorded_at": recorded_at,
                "note": "Recorded by `python -m lapc_geo.record_fixtures`; keys are matched after normalize_address().",
                "geocodes": geocodes,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    store = GeoJsonStore(fixtures_dir, catalog=catalog)
    for site in sites_doc.get("sites", []):
        site_id = site["id"]
        result = site_geocodes.get(site_id)
        if result is None or site_id in summary.failures:
            site["verified"] = False
            continue
        parcel = store.parcel_at_point(result.lon, result.lat)
        observed: dict[str, Any] = {"zone_string": None, "apn": None, "flags_yes": []}
        if parcel is not None:
            zoning = store.zoning_for(parcel.geometry)
            overlays = store.overlays_for(parcel.geometry)
            observed = {
                "zone_string": zoning[0].zone_string if zoning else None,
                "zones": [
                    {"zone_string": z.zone_string, "area_fraction": z.area_fraction} for z in zoning
                ],
                "apn": parcel.apn,
                "lot_area_sqft": parcel.lot_area_sqft,
                "flags_yes": sorted({o.dataset_key for o in overlays}),
            }
        site["verified"] = True
        site["recorded_at"] = recorded_at
        site["observed"] = observed
        site["geocode"] = {"lon": result.lon, "lat": result.lat, "geocoder": result.geocoder}
        summary.sites[site_id] = observed
        expected_zone = (site.get("expected", {}).get("zone_string") or "").strip().upper()
        if expected_zone != (observed.get("zone_string") or "").strip().upper():
            log.warning(
                "%s: expected zone %r but recorded %r — review sites.json",
                site_id,
                site.get("expected", {}).get("zone_string"),
                observed.get("zone_string"),
            )

    sites_doc["recorded_at"] = recorded_at
    sites_path.write_text(json.dumps(sites_doc, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(prog="python -m lapc_geo.record_fixtures", description=__doc__)
    parser.add_argument("--fixtures-dir", type=Path, default=None)
    parser.add_argument("--sites", type=Path, default=None, help="path to sites.json")
    parser.add_argument(
        "--geocoder", default=None, help="census | nominatim (default: LAPC_GEOCODER)"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    with ArcGISClient() as client:
        summary = record_fixtures(
            sites_path=args.sites,
            fixtures_dir=args.fixtures_dir,
            source=client,
            geocoder=get_geocoder(args.geocoder),
        )
    for key, count in summary.feature_counts.items():
        print(f"{key:26} {count:>6d} features")
    for site, observed in summary.sites.items():
        print(f"{site}: zone={observed.get('zone_string')} flags={observed.get('flags_yes')}")
    for what, error in summary.failures.items():
        print(f"FAILED {what}: {error}")
    return 1 if summary.failures else 0


if __name__ == "__main__":
    sys.exit(main())
