"""Pydantic models and exceptions shared across ``lapc_geo``.

The shapes here are pinned by ``docs/dev/PHASE1_CONTRACTS.md`` section 2; other packages
(``lapc_api``) build on them, so additive changes only.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DatasetRole = Literal["zoning", "parcels", "overlay", "hazard", "boundary"]
Redistribution = Literal["ok", "attribution", "runtime_only"]
Refresh = Literal["weekly", "monthly", "quarterly", "annual", "as_published"]
GeometryKind = Literal["polygon", "multipolygon", "point", "line", "derived"]

#: Report flag keys an overlay/hazard/boundary dataset may drive (contracts section 2).
FLAG_KEYS: tuple[str, ...] = (
    "hillside_area",
    "hcr",
    "vhfhsz",
    "alquist_priolo",
    "fault_rupture_study_area",
    "liquefaction",
    "landslide",
    "hpoz",
    "historic_resource",
    "specific_plan",
    "coastal_zone",
    "cpio",
    "ico",
    "community_plan_area",
    "council_district",
    "major_transit_stop",
    "city_boundary",
    "flood_zone",
    "methane_zone",
    "oil_field",
    "rent_stabilization",
)


class LapcGeoError(Exception):
    """Base class for every error raised by ``lapc_geo``."""


class ParcelNotFound(LapcGeoError):
    """No parcel polygon contains the point / matches the APN."""


class GeocodeFailed(LapcGeoError):
    """Every configured geocoder failed to resolve the address."""


class OutsideCityOfLA(LapcGeoError):
    """The geocoded point falls outside the City of Los Angeles boundary."""


class OutsideFixtureCoverage(OutsideCityOfLA):
    """The point is outside the hand-built fixture boundary, which covers only the sample sites.

    Raised instead of :class:`OutsideCityOfLA` when the store's boundary layer was never recorded
    from the live service, so "outside the boundary" says nothing about the real City limits.
    """


class Dataset(BaseModel):
    """One entry of ``datasets.yaml`` (see the entry shape in the contracts)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    title: str
    publisher: str
    portal_url: str | None = None
    service_url: str | None = None
    alternate_service_urls: list[str] = Field(default_factory=list)
    service_url_verified: bool = False
    search_terms: list[str] = Field(default_factory=list)
    geometry: GeometryKind = "polygon"
    fields: dict[str, str] = Field(default_factory=dict)
    role: DatasetRole
    flag_key: str | None = None
    license: str
    redistribution: Redistribution
    refresh: Refresh
    notes: str | None = None
    optional: bool = False
    derived_from: str | None = None
    where: str | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Dataset:
        if self.role in ("overlay", "hazard", "boundary") and self.flag_key is None:
            raise ValueError(f"dataset {self.key!r} with role {self.role!r} needs a flag_key")
        if self.flag_key is not None and self.flag_key not in FLAG_KEYS:
            raise ValueError(f"dataset {self.key!r} has unknown flag_key {self.flag_key!r}")
        if self.is_derived and self.derived_from is None:
            raise ValueError(f"derived dataset {self.key!r} needs derived_from")
        if not self.is_derived and self.service_url is None:
            raise ValueError(f"dataset {self.key!r} needs a service_url (or geometry: derived)")
        return self

    @property
    def is_derived(self) -> bool:
        """True for flags computed from another layer (e.g. ``hcr`` from the zoning suffix)."""
        return self.geometry == "derived"

    @property
    def is_loadable(self) -> bool:
        """True when the loader should download this dataset into PostGIS."""
        return not self.is_derived and self.service_url is not None

    @property
    def table(self) -> str:
        """Unqualified PostGIS table name (``geo.<table>``)."""
        return self.key

    @property
    def fixture_filename(self) -> str:
        """File name of the recorded GeoJSON fixture for this dataset."""
        return f"{self.key}.geojson"

    @property
    def name_field(self) -> str | None:
        """Attribute used as the human-readable overlay name, if the catalogue declares one."""
        return self.fields.get("name")


class GeocodeResult(BaseModel):
    """A resolved address."""

    lon: float
    lat: float
    matched_address: str
    geocoder: str
    score: float | None = None
    raw: dict[str, Any] = Field(default_factory=dict)

    @property
    def point(self) -> tuple[float, float]:
        """``(lon, lat)`` tuple."""
        return (self.lon, self.lat)


class Parcel(BaseModel):
    """An Assessor parcel in EPSG:4326."""

    apn: str
    ain: str | None = None
    situs_address: str | None = None
    use_type: str | None = None
    use_description: str | None = None
    lot_area_sqft: float
    lot_area_source: Literal["assessor", "geometry"]
    lot_width_ft: float | None = None
    lot_depth_ft: float | None = None
    dimensions_source: Literal["min_rotated_rectangle"] | None = None
    geometry: dict[str, Any]
    centroid: tuple[float, float]
    source_dataset: str = "parcels"
    attributes: dict[str, Any] = Field(default_factory=dict)


class ZoningHit(BaseModel):
    """One zoning polygon intersecting the parcel."""

    zone_string: str
    zone_class: str
    height_district: str | None = None
    area_fraction: float = Field(ge=0.0, le=1.0)
    attributes: dict[str, Any] = Field(default_factory=dict)


class OverlayHit(BaseModel):
    """One overlay / hazard polygon intersecting the parcel."""

    dataset_key: str
    name: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    area_fraction: float = Field(ge=0.0, le=1.0)


class SiteLookup(BaseModel):
    """Everything the rules engine and the report need to know about a site."""

    parcel: Parcel
    zoning: list[ZoningHit]
    overlays: list[OverlayHit]
    data_mode: str
    data_vintage: dict[str, str | None]
    geocode: GeocodeResult | None = None
    loaded_datasets: list[str] = Field(default_factory=list)

    @property
    def primary_zone(self) -> ZoningHit | None:
        """The zoning hit covering the largest share of the parcel."""
        return self.zoning[0] if self.zoning else None

    def flag_status(self, flag_key: str) -> Literal["yes", "no", "unknown"]:
        """``yes`` if an overlay for ``flag_key`` hits, ``no`` if its dataset is loaded, else ``unknown``."""
        if any(o.dataset_key == flag_key for o in self.overlays):
            return "yes"
        if flag_key in self.loaded_datasets:
            return "no"
        return "unknown"
