"""``get_store(mode)`` – choose PostGIS or the GeoJSON fixtures per ``LAPC_DATA_MODE``."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from ..catalog import Catalog
from ..paths import default_fixtures_dir
from ..schema import DEFAULT_SCHEMA, database_url, redact_url
from .base import ParcelStore
from .geojson_store import GeoJsonStore
from .postgis_store import PostgisStore

log = logging.getLogger(__name__)

VALID_MODES = ("auto", "postgis", "fixtures")


def get_store(
    mode: str | None = None,
    *,
    url: str | None = None,
    fixtures_dir: str | Path | None = None,
    catalog: Catalog | None = None,
    schema: str = DEFAULT_SCHEMA,
) -> ParcelStore:
    """Return a :class:`ParcelStore` for ``mode`` (``auto`` / ``postgis`` / ``fixtures``).

    ``mode`` defaults to ``LAPC_DATA_MODE`` (then ``auto``). ``auto`` uses PostGIS when it is
    reachable and ``<schema>.zoning`` has rows, otherwise the fixtures. ``postgis`` raises
    ``RuntimeError`` when the database is not usable.
    """
    selected = (mode or os.environ.get("LAPC_DATA_MODE") or "auto").strip().lower()
    if selected not in VALID_MODES:
        raise ValueError(f"unknown data mode {selected!r}; expected one of {VALID_MODES}")
    db_url = url or database_url()
    fixtures = Path(fixtures_dir) if fixtures_dir else default_fixtures_dir()

    if selected == "fixtures":
        return GeoJsonStore(fixtures, catalog=catalog)
    available = PostgisStore.is_available(db_url, schema=schema)
    if selected == "postgis":
        if not available:
            raise RuntimeError(
                f"LAPC_DATA_MODE=postgis but {redact_url(db_url)} is unreachable or "
                f"{schema}.zoning is empty; run `make infra && make seed`"
            )
        return PostgisStore(db_url, catalog=catalog, schema=schema)
    if available:
        log.info("data mode auto -> postgis (%s)", redact_url(db_url))
        return PostgisStore(db_url, catalog=catalog, schema=schema)
    log.info("data mode auto -> fixtures (%s)", fixtures)
    return GeoJsonStore(fixtures, catalog=catalog)
