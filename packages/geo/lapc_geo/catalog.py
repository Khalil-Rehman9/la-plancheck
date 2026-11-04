"""Dataset catalogue (``datasets.yaml``) loader and the ``--verify`` / ``--discover`` CLI.

``python -m lapc_geo.catalog --verify [--discover] [--out report.json]``

* ``--verify`` hits every ``service_url`` with ``f=pjson`` and checks that the layer exists and
  exposes the fields the catalogue relies on.
* ``--discover`` additionally searches the LA GeoHub Hub API and ArcGIS Online for the entry's
  ``search_terms`` when verification fails and proposes candidate URLs.

The CLI writes a JSON report (and prints a summary). It never rewrites ``datasets.yaml``: a human
reviews the proposals and edits the YAML, then flips ``service_url_verified`` to ``true``.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, overload

import yaml

from .arcgis import ArcGISClient, ArcGISError
from .models import Dataset
from .paths import PACKAGE_DIR

log = logging.getLogger(__name__)

DEFAULT_CATALOG_PATH = PACKAGE_DIR / "datasets.yaml"
GEOHUB_SEARCH_URL = "https://geohub.lacity.org/api/search/v1/collections/all/items"
AGO_SEARCH_URL = "https://www.arcgis.com/sharing/rest/search"
_REST_URL = re.compile(r"https?://[^\s\"'<>]+/rest/services/[^\s\"'<>]+", re.IGNORECASE)


class Catalog(Sequence[Dataset]):
    """Ordered collection of :class:`Dataset` entries with key lookup."""

    def __init__(self, datasets: Sequence[Dataset], path: Path | None = None) -> None:
        self._items = list(datasets)
        self._by_key = {d.key: d for d in self._items}
        if len(self._by_key) != len(self._items):
            raise ValueError("duplicate dataset keys in catalogue")
        self.path = path

    @overload
    def __getitem__(self, index: int) -> Dataset: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[Dataset]: ...

    @overload
    def __getitem__(self, index: str) -> Dataset: ...

    def __getitem__(self, index: int | slice | str) -> Dataset | Sequence[Dataset]:
        if isinstance(index, str):
            return self._by_key[index]
        return self._items[index]

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[Dataset]:
        return iter(self._items)

    def __contains__(self, item: object) -> bool:
        if isinstance(item, str):
            return item in self._by_key
        return item in self._items

    def get(self, key: str) -> Dataset | None:
        """Return the dataset with ``key`` or ``None``."""
        return self._by_key.get(key)

    @property
    def keys(self) -> list[str]:
        """Dataset keys in catalogue order."""
        return [d.key for d in self._items]

    def by_role(self, *roles: str) -> list[Dataset]:
        """Datasets whose role is one of ``roles``."""
        return [d for d in self._items if d.role in roles]

    @property
    def zoning(self) -> Dataset:
        """The zoning dataset."""
        return self.by_role("zoning")[0]

    @property
    def parcels(self) -> Dataset:
        """The parcels dataset."""
        return self.by_role("parcels")[0]

    @property
    def boundary(self) -> Dataset | None:
        """The City boundary dataset, if present."""
        found = self.by_role("boundary")
        return found[0] if found else None

    @property
    def overlays(self) -> list[Dataset]:
        """Overlay and hazard datasets (each drives one report flag)."""
        return self.by_role("overlay", "hazard")

    @property
    def flagged(self) -> list[Dataset]:
        """Every dataset that carries a ``flag_key`` (overlays, hazards and the boundary)."""
        return [d for d in self._items if d.flag_key]

    @property
    def loadable(self) -> list[Dataset]:
        """Datasets the loader downloads (everything that is not derived)."""
        return [d for d in self._items if d.is_loadable]

    def to_records(self) -> list[dict[str, Any]]:
        """Plain dicts (for ``GET /datasets`` and the docs page)."""
        return [d.model_dump(mode="json") for d in self._items]


def load_catalog(path: str | Path | None = None) -> Catalog:
    """Load and validate ``datasets.yaml`` (the packaged file by default)."""
    catalog_path = Path(path) if path else DEFAULT_CATALOG_PATH
    with catalog_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    entries = raw.get("datasets") if isinstance(raw, dict) else raw
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{catalog_path}: expected a top-level 'datasets' list")
    datasets = [Dataset.model_validate(entry) for entry in entries]
    return Catalog(datasets, path=catalog_path)


# --------------------------------------------------------------------------------------------
# verification / discovery
# --------------------------------------------------------------------------------------------


@dataclass
class VerifyResult:
    """Outcome of verifying one catalogue entry."""

    key: str
    service_url: str | None
    ok: bool
    status: str
    layer_name: str | None = None
    geometry_type: str | None = None
    missing_fields: list[str] = field(default_factory=list)
    available_fields: list[str] = field(default_factory=list)
    error: str | None = None
    proposals: list[dict[str, Any]] = field(default_factory=list)


def verify_dataset(dataset: Dataset, client: ArcGISClient) -> VerifyResult:
    """Hit ``service_url?f=pjson`` and check the catalogue's field names exist on the layer."""
    if not dataset.is_loadable or dataset.service_url is None:
        return VerifyResult(dataset.key, None, True, "derived (nothing to verify)")
    try:
        info = client.layer_info(dataset.service_url)
    except (ArcGISError, Exception) as exc:  # noqa: BLE001 - we report, not crash
        return VerifyResult(dataset.key, dataset.service_url, False, "unreachable", error=str(exc))
    available = [f.get("name", "") for f in info.get("fields") or [] if isinstance(f, dict)]
    lower = {name.lower() for name in available}
    missing = [name for name in dataset.fields.values() if name.lower() not in lower]
    # Shape_Area is often exposed as Shape__Area on hosted services; accept either spelling.
    missing = [
        m
        for m in missing
        if m.lower().replace("__", "_") not in {a.replace("__", "_") for a in lower}
    ]
    ok = not missing
    return VerifyResult(
        key=dataset.key,
        service_url=dataset.service_url,
        ok=ok,
        status="ok" if ok else "missing_fields",
        layer_name=info.get("name"),
        geometry_type=info.get("geometryType"),
        missing_fields=missing,
        available_fields=available,
    )


def _extract_rest_urls(payload: Any) -> list[str]:
    """Pull every ``.../rest/services/...`` URL out of an arbitrary JSON payload."""
    found: list[str] = []
    for match in _REST_URL.finditer(json.dumps(payload)):
        url = match.group(0).rstrip("/\\")
        if url not in found:
            found.append(url)
    return found


def discover_candidates(
    dataset: Dataset, client: ArcGISClient, *, limit: int = 5
) -> list[dict[str, Any]]:
    """Search GeoHub's Hub API and ArcGIS Online for ``search_terms`` and return candidate URLs.

    Each candidate is ``{"source", "term", "title", "url"}``. Nothing is written anywhere.
    """
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for term in dataset.search_terms or [dataset.title]:
        for source, url, params in (
            ("geohub", GEOHUB_SEARCH_URL, {"q": term, "limit": str(limit)}),
            (
                "arcgis_online",
                AGO_SEARCH_URL,
                {"q": f'{term} type:"Feature Service"', "f": "json", "num": str(limit)},
            ),
        ):
            try:
                payload = client.get_json(url, params)
            except Exception as exc:  # noqa: BLE001 - discovery is best-effort
                log.warning("%s search failed for %r: %s", source, term, exc)
                continue
            items = payload.get("features") or payload.get("results") or []
            for item in items:
                props = item.get("properties", item) if isinstance(item, dict) else {}
                title = props.get("title") or props.get("name")
                for rest_url in _extract_rest_urls(item):
                    if rest_url in seen:
                        continue
                    seen.add(rest_url)
                    candidates.append(
                        {"source": source, "term": term, "title": title, "url": rest_url}
                    )
    return candidates


def verify_catalog(
    catalog: Catalog, client: ArcGISClient, *, discover: bool = False
) -> list[VerifyResult]:
    """Verify every entry; optionally run discovery for the failures."""
    results: list[VerifyResult] = []
    for dataset in catalog:
        result = verify_dataset(dataset, client)
        if not result.ok and discover:
            result.proposals = discover_candidates(dataset, client)
        log.info("%-26s %s", dataset.key, result.status)
        results.append(result)
    return results


def write_report(
    results: list[VerifyResult], out: Path, catalog_path: Path | None
) -> dict[str, Any]:
    """Serialise results to ``out`` (JSON) and return the report dict."""
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "catalog": str(catalog_path) if catalog_path else None,
        "note": "This report never modifies datasets.yaml; apply proposals by hand and set service_url_verified: true.",
        "summary": {
            "total": len(results),
            "ok": sum(1 for r in results if r.ok),
            "failed": sum(1 for r in results if not r.ok),
        },
        "results": [asdict(r) for r in results],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point (see module docstring)."""
    parser = argparse.ArgumentParser(prog="python -m lapc_geo.catalog", description=__doc__)
    parser.add_argument("--catalog", type=Path, default=None, help="path to datasets.yaml")
    parser.add_argument("--verify", action="store_true", help="hit each service_url with f=pjson")
    parser.add_argument(
        "--discover", action="store_true", help="search GeoHub / ArcGIS Online for failed entries"
    )
    parser.add_argument(
        "--out", type=Path, default=Path("data/catalog_verify_report.json"), help="report path"
    )
    parser.add_argument("--list", action="store_true", help="print the catalogue as a table")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    catalog = load_catalog(args.catalog)
    if args.list or not args.verify:
        for d in catalog:
            flag = d.flag_key or "-"
            verified = "verified" if d.service_url_verified else "UNVERIFIED"
            print(f"{d.key:26} {d.role:9} {flag:26} {verified:10} {d.service_url or '(derived)'}")
        if not args.verify:
            return 0

    with ArcGISClient(timeout_s=30.0) as client:
        results = verify_catalog(catalog, client, discover=args.discover)
    report = write_report(results, args.out, catalog.path)
    for r in results:
        line = f"{r.key:26} {'OK ' if r.ok else 'FAIL'} {r.status}"
        if r.missing_fields:
            line += f" missing={r.missing_fields}"
        if r.error:
            line += f" ({r.error[:120]})"
        print(line)
        for p in r.proposals[:5]:
            print(f"    proposal [{p['source']}] {p['title']}: {p['url']}")
    print(f"\n{report['summary']['ok']}/{report['summary']['total']} ok; report -> {args.out}")
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
