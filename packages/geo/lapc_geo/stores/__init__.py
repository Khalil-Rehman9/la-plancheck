"""Parcel stores: offline GeoJSON fixtures and PostGIS, plus the mode-aware factory."""

from .base import ParcelStore
from .factory import get_store
from .geojson_store import GeoJsonStore
from .postgis_store import PostgisStore

__all__ = ["GeoJsonStore", "ParcelStore", "PostgisStore", "get_store"]
