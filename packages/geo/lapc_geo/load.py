"""Download catalogue layers through :mod:`lapc_geo.arcgis` and upsert them into PostGIS.

``python -m lapc_geo.load --all | --dataset <key> [--bbox city|xmin,ymin,xmax,ymax] [--force]``

* Pages are staged with ``COPY`` into a temp table and merged with
  ``INSERT ... SELECT ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(...), 4326)) ON CONFLICT``.
* Parcels (and anything else with ``--bbox``) are requested with an envelope filter covering the
  City, then rows that do not ``ST_Intersects`` the City boundary are deleted.
* Loads are resumable per dataset: the next ``resultOffset`` is stored in ``geo.load_progress``
  after every page, and a completed load records ``geo.dataset_vintage``.
* Rows not touched by a completed full reload (``loaded_at`` older than the load start) are swept.

The live services could not be reached from the build environment; this module is exercised
against the local PostGIS with a fake :class:`~lapc_geo.arcgis.FeatureSource` in the tests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import sql

from .arcgis import DEFAULT_PAGE_SIZE, ArcGISClient, FeatureSource, envelope_filter
from .catalog import Catalog, load_catalog
from .models import Dataset
from .schema import DEFAULT_SCHEMA, apply_schema, database_url

log = logging.getLogger(__name__)

#: Approximate EPSG:4326 extent of the City of Los Angeles (San Pedro to Sylmar), padded ~0.01 deg.
CITY_BBOX: tuple[float, float, float, float] = (-118.6682, 33.7037, -118.1553, 34.3373)


def source_id_for(dataset: Dataset, feature: dict[str, Any]) -> str:
    """Stable per-feature id: AIN/APN for parcels, else the feature id / OBJECTID, else a hash."""
    props = feature.get("properties") or {}
    if dataset.role == "parcels":
        for name in (dataset.fields.get("ain", "AIN"), dataset.fields.get("apn", "APN")):
            value = props.get(name)
            if value not in (None, ""):
                return str(value)
    for candidate in (
        feature.get("id"),
        props.get("OBJECTID"),
        props.get("FID"),
        props.get("objectid"),
    ):
        if candidate not in (None, ""):
            return str(candidate)
    digest = hashlib.sha1(
        json.dumps([props, feature.get("geometry")], sort_keys=True, default=str).encode()
    ).hexdigest()
    return f"sha1:{digest}"


def upsert_features(
    conn: psycopg.Connection,
    dataset: Dataset,
    features: Iterable[dict[str, Any]],
    *,
    schema: str = DEFAULT_SCHEMA,
) -> int:
    """Stage ``features`` with COPY and merge them into ``<schema>.<key>``; returns rows staged."""
    table = sql.Identifier(schema, dataset.table)
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE IF NOT EXISTS lapc_stage "
            "(source_id text, attributes text, geom_json text) ON COMMIT DROP"
        )
        cur.execute("TRUNCATE lapc_stage")
        staged = 0
        with cur.copy("COPY lapc_stage (source_id, attributes, geom_json) FROM STDIN") as copy:
            for feature in features:
                geometry = feature.get("geometry")
                if not geometry:
                    continue
                copy.write_row(
                    (
                        source_id_for(dataset, feature),
                        json.dumps(feature.get("properties") or {}, default=str),
                        json.dumps(geometry),
                    )
                )
                staged += 1
        if staged:
            cur.execute(
                sql.SQL(
                    """
                    INSERT INTO {table} (source_id, attributes, geom, loaded_at)
                    SELECT DISTINCT ON (source_id) source_id, attributes::jsonb,
                           ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(geom_json), 4326)), now()
                    FROM lapc_stage
                    ORDER BY source_id
                    ON CONFLICT (source_id) DO UPDATE
                        SET attributes = EXCLUDED.attributes,
                            geom = EXCLUDED.geom,
                            loaded_at = EXCLUDED.loaded_at
                    """
                ).format(table=table)
            )
    return staged


def record_vintage(
    conn: psycopg.Connection,
    dataset: Dataset,
    *,
    schema: str = DEFAULT_SCHEMA,
    loaded_at: datetime | None = None,
) -> int:
    """Count the dataset's rows and upsert ``<schema>.dataset_vintage``; returns the count."""
    count_row = conn.execute(
        sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, dataset.table))
    ).fetchone()
    count = int(count_row[0]) if count_row else 0
    conn.execute(
        sql.SQL(
            """
            INSERT INTO {} (dataset_key, loaded_at, feature_count, source_url)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (dataset_key) DO UPDATE
                SET loaded_at = EXCLUDED.loaded_at,
                    feature_count = EXCLUDED.feature_count,
                    source_url = EXCLUDED.source_url
            """
        ).format(sql.Identifier(schema, "dataset_vintage")),
        (dataset.key, loaded_at or datetime.now(UTC), count, dataset.service_url),
    )
    return count


def clip_to_boundary(
    conn: psycopg.Connection, dataset: Dataset, boundary: Dataset, *, schema: str = DEFAULT_SCHEMA
) -> int:
    """Delete rows of ``dataset`` that do not intersect any boundary polygon; returns rows deleted."""
    exists = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.{boundary.table}",)
    ).fetchone()
    if not exists or not exists[0]:
        log.warning("boundary table %s.%s missing; skipping clip", schema, boundary.table)
        return 0
    has_rows = conn.execute(
        sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(schema, boundary.table))
    ).fetchone()
    if not has_rows:
        log.warning("boundary table %s.%s empty; skipping clip", schema, boundary.table)
        return 0
    cur = conn.execute(
        sql.SQL(
            """
            DELETE FROM {target} t
            WHERE NOT EXISTS (SELECT 1 FROM {boundary} b WHERE ST_Intersects(t.geom, b.geom))
            """
        ).format(
            target=sql.Identifier(schema, dataset.table),
            boundary=sql.Identifier(schema, boundary.table),
        )
    )
    return cur.rowcount or 0


def _progress(conn: psycopg.Connection, key: str, schema: str) -> tuple[int, datetime] | None:
    row = conn.execute(
        sql.SQL("SELECT next_offset, started_at FROM {} WHERE dataset_key = %s").format(
            sql.Identifier(schema, "load_progress")
        ),
        (key,),
    ).fetchone()
    return (int(row[0]), row[1]) if row else None


def _set_progress(conn: psycopg.Connection, dataset: Dataset, offset: int, schema: str) -> None:
    conn.execute(
        sql.SQL(
            """
            INSERT INTO {} (dataset_key, next_offset, source_url)
            VALUES (%s, %s, %s)
            ON CONFLICT (dataset_key) DO UPDATE
                SET next_offset = EXCLUDED.next_offset, updated_at = now()
            """
        ).format(sql.Identifier(schema, "load_progress")),
        (dataset.key, offset, dataset.service_url),
    )


def _clear_progress(conn: psycopg.Connection, key: str, schema: str) -> None:
    conn.execute(
        sql.SQL("DELETE FROM {} WHERE dataset_key = %s").format(
            sql.Identifier(schema, "load_progress")
        ),
        (key,),
    )


def load_dataset(
    conn: psycopg.Connection,
    dataset: Dataset,
    source: FeatureSource,
    *,
    schema: str = DEFAULT_SCHEMA,
    bbox: tuple[float, float, float, float] | None = None,
    boundary: Dataset | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    resume: bool = True,
    sweep_stale: bool = True,
) -> int:
    """Download ``dataset`` page by page and upsert it; returns the final row count.

    ``bbox`` adds an envelope filter to the query; ``boundary`` (a loaded dataset) triggers the
    post-load ``ST_Intersects`` clip. With ``resume`` the load continues from the stored offset.
    """
    if not dataset.is_loadable or not dataset.service_url:
        log.info("%s: derived dataset, nothing to load", dataset.key)
        return 0
    conn.autocommit = False
    progress = _progress(conn, dataset.key, schema) if resume else None
    if progress:
        offset, started_at = progress
        log.info("%s: resuming at offset %d", dataset.key, offset)
    else:
        offset, started_at = 0, datetime.now(UTC)
        _clear_progress(conn, dataset.key, schema)
        _set_progress(conn, dataset, 0, schema)
        conn.commit()
    geometry = envelope_filter(*bbox) if bbox else None
    where = dataset.where or "1=1"
    loaded = 0
    t0 = time.monotonic()
    while True:
        features, exceeded = source.query_page(
            dataset.service_url,
            where=where,
            geometry=geometry,
            offset=offset,
            page_size=page_size,
        )
        if features:
            loaded += upsert_features(conn, dataset, features, schema=schema)
        offset += len(features)
        _set_progress(conn, dataset, offset, schema)
        conn.commit()
        log.info(
            "%s: %d features so far (offset %d, %.0fs)",
            dataset.key,
            loaded,
            offset,
            time.monotonic() - t0,
        )
        if not features or (not exceeded and len(features) < page_size):
            break

    if sweep_stale:
        swept = conn.execute(
            sql.SQL("DELETE FROM {} WHERE loaded_at < %s").format(
                sql.Identifier(schema, dataset.table)
            ),
            (started_at,),
        ).rowcount
        if swept:
            log.info("%s: swept %d stale rows", dataset.key, swept)
    if boundary is not None and boundary.key != dataset.key:
        removed = clip_to_boundary(conn, dataset, boundary, schema=schema)
        log.info("%s: removed %d features outside the City boundary", dataset.key, removed)
    count = record_vintage(conn, dataset, schema=schema)
    _clear_progress(conn, dataset.key, schema)
    conn.commit()
    log.info("%s: done, %d rows", dataset.key, count)
    return count


def load_all(
    conn: psycopg.Connection,
    catalog: Catalog,
    source: FeatureSource,
    *,
    schema: str = DEFAULT_SCHEMA,
    keys: Sequence[str] | None = None,
    bbox: tuple[float, float, float, float] | None = CITY_BBOX,
    page_size: int = DEFAULT_PAGE_SIZE,
    resume: bool = True,
    include_optional: bool = False,
) -> dict[str, int]:
    """Load the boundary first, then every other loadable dataset; returns key -> row count.

    Parcels are always requested with ``bbox`` and clipped to the boundary; other layers are
    loaded whole (they are City-wide already) unless ``keys`` restricts the run.
    """
    selected = [d for d in catalog.loadable if (keys is None or d.key in keys)]
    if keys is None and not include_optional:
        selected = [d for d in selected if not d.optional]
    boundary = catalog.boundary
    ordered = sorted(selected, key=lambda d: 0 if d.role == "boundary" else 1)
    results: dict[str, int] = {}
    for dataset in ordered:
        use_bbox = bbox if dataset.role == "parcels" else None
        clip = boundary if dataset.role == "parcels" else None
        results[dataset.key] = load_dataset(
            conn,
            dataset,
            source,
            schema=schema,
            bbox=use_bbox,
            boundary=clip,
            page_size=page_size,
            resume=resume,
        )
    return results


def parse_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    """``"city"`` -> :data:`CITY_BBOX`; ``"xmin,ymin,xmax,ymax"`` -> tuple; ``None`` -> ``None``."""
    if value is None:
        return None
    if value.strip().lower() == "city":
        return CITY_BBOX
    parts = [float(p) for p in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be 'city' or xmin,ymin,xmax,ymax")
    return (parts[0], parts[1], parts[2], parts[3])


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point (see module docstring)."""
    parser = argparse.ArgumentParser(prog="python -m lapc_geo.load", description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="load every non-optional dataset")
    group.add_argument("--dataset", action="append", help="dataset key (repeatable)")
    parser.add_argument(
        "--bbox", type=parse_bbox, default="city", help="'city' or xmin,ymin,xmax,ymax"
    )
    parser.add_argument("--force", action="store_true", help="ignore stored progress and restart")
    parser.add_argument("--include-optional", action="store_true")
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--schema", default=DEFAULT_SCHEMA)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    catalog = load_catalog()
    url = args.database_url or database_url()
    apply_schema(url, catalog, args.schema)
    bbox = parse_bbox(args.bbox) if isinstance(args.bbox, str) else args.bbox
    keys = None if args.all else list(args.dataset)
    unknown = [k for k in (keys or []) if k not in catalog]
    if unknown:
        parser.error(f"unknown dataset keys: {unknown}")
    with ArcGISClient() as client, psycopg.connect(url) as conn:
        results = load_all(
            conn,
            catalog,
            client,
            schema=args.schema,
            keys=keys,
            bbox=bbox,
            page_size=args.page_size,
            resume=not args.force,
            include_optional=args.include_optional,
        )
    for key, count in results.items():
        print(f"{key:26} {count:>10,d} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
