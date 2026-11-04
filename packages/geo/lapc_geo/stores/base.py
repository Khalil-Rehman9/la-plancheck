"""The :class:`ParcelStore` protocol every data backend implements."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from ..models import OverlayHit, Parcel, ZoningHit


@runtime_checkable
class ParcelStore(Protocol):
    """Spatial queries the feasibility lookup needs (contracts section 2).

    ``mode`` is ``"postgis"`` or ``"fixtures"`` and is copied into ``SiteLookup.data_mode``.
    """

    mode: str

    def parcel_at_point(self, lon: float, lat: float) -> Parcel | None:
        """The parcel polygon containing the EPSG:4326 point (smallest when nested), or ``None``."""
        ...

    def parcel_by_apn(self, apn: str) -> Parcel | None:
        """The parcel whose APN/AIN matches ``apn`` in any accepted form, or ``None``."""
        ...

    def zoning_for(self, geometry: dict[str, Any]) -> list[ZoningHit]:
        """Zoning polygons intersecting the geometry, by area fraction desc, slivers dropped."""
        ...

    def overlays_for(self, geometry: dict[str, Any]) -> list[OverlayHit]:
        """Overlay / hazard polygons intersecting the geometry (one hit per feature)."""
        ...

    def vintage(self) -> dict[str, str | None]:
        """Dataset key -> ISO timestamp of the data (``None`` when unknown / not loaded)."""
        ...

    def loaded_datasets(self) -> set[str]:
        """Dataset keys this store can answer for (flags for others are ``unknown``)."""
        ...

    def within_city(self, lon: float, lat: float) -> bool | None:
        """``True``/``False`` against the City boundary layer; ``None`` when it is not loaded."""
        ...
