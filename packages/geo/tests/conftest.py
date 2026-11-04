"""Shared fixtures for the ``lapc_geo`` tests (offline by default)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from lapc_geo_testhelpers import FIXTURES_DIR

from lapc_geo import FixtureGeocoder, GeoJsonStore, load_catalog
from lapc_geo.catalog import Catalog


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return load_catalog()


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def sites(fixtures_dir: Path) -> list[dict[str, Any]]:
    return json.loads((fixtures_dir / "sites.json").read_text())["sites"]


@pytest.fixture(scope="session")
def store(fixtures_dir: Path, catalog: Catalog) -> GeoJsonStore:
    return GeoJsonStore(fixtures_dir, catalog=catalog)


@pytest.fixture(scope="session")
def fixture_geocoder(fixtures_dir: Path) -> FixtureGeocoder:
    return FixtureGeocoder(fixtures_dir / "geocodes.json")


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ.get("DATABASE_URL") or "postgresql://lapc:lapc@localhost:5432/lapc"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``postgis`` tests cleanly when the database is unreachable."""
    if not any(item.get_closest_marker("postgis") for item in items):
        return
    from lapc_geo.stores.postgis_store import psycopg

    url = os.environ.get("DATABASE_URL") or "postgresql://lapc:lapc@localhost:5432/lapc"
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        reachable = True
    except Exception:  # noqa: BLE001 - any failure means "not reachable"
        reachable = False
    if reachable:
        return
    skip = pytest.mark.skip(reason=f"PostGIS not reachable at {url}")
    for item in items:
        if item.get_closest_marker("postgis"):
            item.add_marker(skip)
