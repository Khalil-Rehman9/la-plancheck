"""PostGIS-backed :class:`ParcelStore` (``psycopg`` 3).

Area fractions are computed server-side in EPSG:2229 with ``ST_Transform`` /
``ST_Intersection``; the 2 % sliver filter and sorting happen in Python so the behaviour matches
:class:`~lapc_geo.stores.geojson_store.GeoJsonStore` exactly.

The store holds one connection for the life of the process. Every query goes through
:meth:`PostgisStore._execute`, which serialises access (the API runs reports in a threadpool)
and reconnects once when the server dropped the connection (restart, failover, idle timeout,
pooler recycle), so a database blip does not turn into 500s until uvicorn restarts.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import tuple_row

from ..apn import apn_to_ain, normalize_apn
from ..catalog import Catalog, load_catalog
from ..geometry import SLIVER_FRACTION, build_overlay_hit, build_parcel, build_zoning_hit
from ..models import Dataset, OverlayHit, Parcel, ZoningHit
from ..schema import DEFAULT_SCHEMA, database_url, redact_url

log = logging.getLogger(__name__)

_FRACTION_SQL = """
WITH p AS (
    SELECT ST_SetSRID(ST_GeomFromGeoJSON(%(g)s), 4326) AS g4326,
           ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%(g)s), 4326), 2229) AS g2229
)
SELECT t.source_id, t.attributes,
       CASE WHEN ST_Dimension(t.geom) < 2 THEN 1.0
            ELSE ST_Area(ST_Intersection(ST_Transform(t.geom, 2229), p.g2229))
                 / NULLIF(ST_Area(p.g2229), 0)
       END AS fraction
FROM {table} t, p
WHERE ST_Intersects(t.geom, p.g4326)
"""


class PostgisStore:
    """Queries the tables created by ``python -m lapc_geo.schema`` and filled by ``lapc_geo.load``."""

    mode = "postgis"

    def __init__(
        self,
        url: str | None = None,
        *,
        catalog: Catalog | None = None,
        schema: str = DEFAULT_SCHEMA,
        connect_timeout: int = 5,
    ) -> None:
        self.url = url or database_url()
        self.catalog = catalog or load_catalog()
        self.schema = schema
        self._connect_timeout = connect_timeout
        self._lock = threading.Lock()
        self._conn: psycopg.Connection[tuple[Any, ...]] | None = self._connect()

    def _connect(self) -> psycopg.Connection[tuple[Any, ...]]:
        return psycopg.connect(
            self.url,
            connect_timeout=self._connect_timeout,
            autocommit=True,
            row_factory=tuple_row,
        )

    def _connection(self) -> psycopg.Connection[tuple[Any, ...]]:
        """The live connection, (re)opened when missing, closed or broken."""
        conn = self._conn
        if conn is None or conn.closed or conn.broken:
            if conn is not None:
                log.warning("PostGIS connection to %s was lost; reconnecting", redact_url(self.url))
                self._discard()
            conn = self._conn = self._connect()
        return conn

    def _discard(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except psycopg.Error:  # pragma: no cover - closing a dead socket may itself fail
                pass

    def _execute(self, query: Any, params: Any = None) -> list[tuple[Any, ...]]:
        """Run ``query`` and fetch every row, reconnecting once if the connection dropped.

        ``psycopg.OperationalError`` covers ``AdminShutdown`` ("terminating connection due to
        administrator command") and "the connection is closed"; the statement is retried on a
        fresh connection exactly once, then the error propagates.
        """
        with self._lock:
            for attempt in (1, 2):
                try:
                    return self._connection().execute(query, params).fetchall()
                except psycopg.OperationalError as exc:
                    self._discard()
                    if attempt == 2:
                        raise
                    log.warning(
                        "PostGIS query failed (%s); retrying once on a new connection to %s",
                        exc,
                        redact_url(self.url),
                    )
        raise AssertionError("unreachable")  # pragma: no cover

    def _fetchone(self, query: Any, params: Any = None) -> tuple[Any, ...] | None:
        rows = self._execute(query, params)
        return rows[0] if rows else None

    def close(self) -> None:
        """Close the connection (safe to call when it is already gone)."""
        with self._lock:
            self._discard()

    def __enter__(self) -> PostgisStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- availability ------------------------------------------------------------------------
    @classmethod
    def is_available(
        cls, url: str | None = None, *, schema: str = DEFAULT_SCHEMA, connect_timeout: int = 3
    ) -> bool:
        """True when the database is reachable and ``<schema>.zoning`` has at least one row."""
        try:
            with psycopg.connect(url or database_url(), connect_timeout=connect_timeout) as conn:
                exists = conn.execute(
                    "SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.zoning",)
                ).fetchone()
                if not exists or not exists[0]:
                    return False
                row = conn.execute(
                    sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(schema, "zoning"))
                ).fetchone()
                return row is not None
        except psycopg.Error as exc:
            log.info("PostGIS not available at %s: %s", redact_url(url or database_url()), exc)
            return False

    def _table_exists_name(self, name: str) -> bool:
        row = self._fetchone("SELECT to_regclass(%s) IS NOT NULL", (f"{self.schema}.{name}",))
        return bool(row and row[0])

    def _table_exists(self, dataset: Dataset) -> bool:
        return self._table_exists_name(dataset.table)

    # -- introspection -----------------------------------------------------------------------
    def _vintage_rows(self) -> dict[str, tuple[str | None, int]]:
        if not self._table_exists_name("dataset_vintage"):
            return {}
        rows = self._execute(
            sql.SQL("SELECT dataset_key, loaded_at, feature_count FROM {}").format(
                sql.Identifier(self.schema, "dataset_vintage")
            )
        )
        return {
            key: (loaded_at.isoformat(timespec="seconds") if loaded_at else None, count or 0)
            for key, loaded_at, count in rows
        }

    def loaded_datasets(self) -> set[str]:
        """Keys with a ``dataset_vintage`` row, plus derived datasets whose source is loaded."""
        loaded = set(self._vintage_rows())
        for dataset in self.catalog:
            if dataset.is_derived and dataset.derived_from in loaded:
                loaded.add(dataset.key)
        return loaded

    def vintage(self) -> dict[str, str | None]:
        """``loaded_at`` per dataset from ``dataset_vintage`` (``None`` when never loaded)."""
        rows = self._vintage_rows()
        out: dict[str, str | None] = {}
        for dataset in self.catalog:
            source = dataset.derived_from if dataset.is_derived else dataset.key
            out[dataset.key] = rows.get(source or dataset.key, (None, 0))[0]
        return out

    # -- parcels -----------------------------------------------------------------------------
    def _parcel_from_row(self, row: tuple[Any, ...]) -> Parcel:
        source_id, attributes, geom_json = row
        geometry = json.loads(geom_json) if isinstance(geom_json, str) else geom_json
        attrs = dict(attributes or {})
        dataset = self.catalog.parcels
        if source_id and dataset.fields.get("ain", "AIN") not in attrs:
            attrs.setdefault(dataset.fields.get("ain", "AIN"), source_id)
        return build_parcel(attrs, geometry, dataset=dataset, source_dataset=dataset.key)

    def parcel_at_point(self, lon: float, lat: float) -> Parcel | None:
        """``ST_Contains`` lookup; the smallest containing polygon wins."""
        dataset = self.catalog.parcels
        if not self._table_exists(dataset):
            return None
        query = sql.SQL(
            """
            SELECT source_id, attributes, ST_AsGeoJSON(geom)
            FROM {} WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326))
            ORDER BY ST_Area(geom) ASC LIMIT 1
            """
        ).format(sql.Identifier(self.schema, dataset.table))
        row = self._fetchone(query, (lon, lat))
        return self._parcel_from_row(row) if row else None

    def parcel_by_apn(self, apn: str) -> Parcel | None:
        """Match the canonical APN or 10-digit AIN against ``source_id`` / attributes."""
        dataset = self.catalog.parcels
        if not self._table_exists(dataset):
            return None
        try:
            canonical = normalize_apn(apn)
        except ValueError:
            return None
        ain = apn_to_ain(canonical)
        f = dataset.fields
        query = sql.SQL(
            """
            SELECT source_id, attributes, ST_AsGeoJSON(geom) FROM {table}
            WHERE source_id = %(ain)s OR source_id = %(apn)s
               OR attributes->>%(ain_field)s = %(ain)s
               OR regexp_replace(COALESCE(attributes->>%(apn_field)s, ''), '\\D', '', 'g') = %(ain)s
            ORDER BY ST_Area(geom) ASC LIMIT 1
            """
        ).format(table=sql.Identifier(self.schema, dataset.table))
        row = self._fetchone(
            query,
            {
                "ain": ain,
                "apn": canonical,
                "ain_field": f.get("ain", "AIN"),
                "apn_field": f.get("apn", "APN"),
            },
        )
        return self._parcel_from_row(row) if row else None

    # -- intersections -----------------------------------------------------------------------
    def _fractions(
        self, dataset: Dataset, geometry: dict[str, Any]
    ) -> list[tuple[dict[str, Any], float]]:
        if not self._table_exists(dataset):
            return []
        query = sql.SQL(_FRACTION_SQL).format(table=sql.Identifier(self.schema, dataset.table))
        rows = self._execute(query, {"g": json.dumps(geometry)})
        out: list[tuple[dict[str, Any], float]] = []
        for _source_id, attributes, fraction in rows:
            if fraction is None:
                continue
            fraction = min(1.0, max(0.0, float(fraction)))
            if fraction < SLIVER_FRACTION:
                continue
            out.append((dict(attributes or {}), round(fraction, 4)))
        out.sort(key=lambda item: item[1], reverse=True)
        return out

    def zoning_for(self, geometry: dict[str, Any]) -> list[ZoningHit]:
        """Zoning hits by area fraction desc (slivers dropped)."""
        dataset = self.catalog.zoning
        return [
            build_zoning_hit(attrs, fraction, dataset)
            for attrs, fraction in self._fractions(dataset, geometry)
        ]

    def overlays_for(self, geometry: dict[str, Any]) -> list[OverlayHit]:
        """One hit per intersecting feature of every loaded overlay / hazard table."""
        loaded = self.loaded_datasets()
        hits: list[OverlayHit] = []
        for dataset in self.catalog.overlays:
            if dataset.key not in loaded:
                continue
            for attrs, fraction in self._fractions(dataset, geometry):
                hits.append(build_overlay_hit(attrs, fraction, dataset))
        return hits

    def within_city(self, lon: float, lat: float) -> bool | None:
        """``ST_Intersects`` against the boundary table; ``None`` when it is not loaded."""
        boundary = self.catalog.boundary
        if boundary is None or boundary.key not in self.loaded_datasets():
            return None
        query = sql.SQL(
            "SELECT 1 FROM {} WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)) LIMIT 1"
        ).format(sql.Identifier(self.schema, boundary.table))
        return self._fetchone(query, (lon, lat)) is not None
