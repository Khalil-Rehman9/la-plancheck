"""Geometry helpers shared by the stores: EPSG:2229 areas, area fractions, parcel assembly.

All public geometry is GeoJSON in EPSG:4326. Measurements are made in EPSG:2229
(NAD83 / California zone 5, US survey feet) as the contracts require.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry

from .apn import apn_to_ain, normalize_apn
from .models import Dataset, OverlayHit, Parcel, ZoningHit

#: Zoning / overlay intersections covering less than this share of the parcel are dropped.
SLIVER_FRACTION = 0.02

#: Assessor Shape_Area is trusted only when within this relative tolerance of the geometry area.
ASSESSOR_AREA_TOLERANCE = 0.25

_TO_2229 = Transformer.from_crs("EPSG:4326", "EPSG:2229", always_xy=True)
_TO_4326 = Transformer.from_crs("EPSG:2229", "EPSG:4326", always_xy=True)


def to_shape(geometry: dict[str, Any] | BaseGeometry) -> BaseGeometry:
    """Accept a GeoJSON mapping or a Shapely geometry and return a (valid) Shapely geometry."""
    geom = geometry if isinstance(geometry, BaseGeometry) else shape(geometry)
    if not geom.is_valid:
        geom = geom.buffer(0)
    return geom


def _reproject(transformer: Transformer, geom: BaseGeometry) -> BaseGeometry:
    def _fn(coords: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geom, _fn)


def project_2229(geom: BaseGeometry) -> BaseGeometry:
    """Project an EPSG:4326 geometry to EPSG:2229 (US survey feet)."""
    return _reproject(_TO_2229, geom)


def unproject_2229(geom: BaseGeometry) -> BaseGeometry:
    """Project an EPSG:2229 geometry back to EPSG:4326."""
    return _reproject(_TO_4326, geom)


def area_sqft(geometry: dict[str, Any] | BaseGeometry) -> float:
    """Area of an EPSG:4326 polygon in square US survey feet (computed in EPSG:2229)."""
    return float(project_2229(to_shape(geometry)).area)


def min_rotated_rectangle_dims(geometry: dict[str, Any] | BaseGeometry) -> tuple[float, float]:
    """``(width_ft, depth_ft)`` of the minimum rotated rectangle, shorter side first.

    Used as an approximation of lot width/depth for rectangular-ish lots; the caller labels it
    ``dimensions_source="min_rotated_rectangle"``.
    """
    rect = project_2229(to_shape(geometry)).minimum_rotated_rectangle
    coords = list(rect.exterior.coords)
    side_a = math.dist(coords[0], coords[1])
    side_b = math.dist(coords[1], coords[2])
    short, long = sorted((side_a, side_b))
    return (round(short, 2), round(long, 2))


def area_fractions(
    parcel: dict[str, Any] | BaseGeometry,
    candidates: Iterable[tuple[Any, dict[str, Any] | BaseGeometry]],
    *,
    sliver_fraction: float = SLIVER_FRACTION,
) -> list[tuple[Any, float]]:
    """Share of ``parcel`` covered by each candidate geometry, in EPSG:2229.

    ``candidates`` yields ``(payload, geometry)`` pairs; the result is ``(payload, fraction)``
    sorted by fraction descending, with fractions below ``sliver_fraction`` dropped and the
    remainder clamped to ``[0, 1]``. Point/line candidates that touch the parcel are reported
    with fraction 1.0 (presence, not coverage).
    """
    parcel_ft = project_2229(to_shape(parcel))
    parcel_area = parcel_ft.area
    if parcel_area <= 0:
        return []
    out: list[tuple[Any, float]] = []
    for payload, geometry in candidates:
        cand = project_2229(to_shape(geometry))
        if cand.is_empty or not cand.intersects(parcel_ft):
            continue
        if cand.area == 0:
            out.append((payload, 1.0))
            continue
        fraction = cand.intersection(parcel_ft).area / parcel_area
        fraction = min(1.0, max(0.0, fraction))
        if fraction < sliver_fraction:
            continue
        out.append((payload, round(fraction, 4)))
    out.sort(key=lambda item: item[1], reverse=True)
    return out


def _first_present(attributes: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in attributes and attributes[name] not in (None, ""):
            return attributes[name]
    return None


def _identifier_text(raw: Any) -> str:
    """Stringify a raw APN/AIN attribute; integral floats (``5503016001.0``) lose the ``.0``."""
    if isinstance(raw, bool):
        return str(raw)
    if isinstance(raw, int | float):
        return str(int(raw)) if float(raw).is_integer() else str(raw)
    return str(raw).strip()


def parcel_identifiers(raw_apn: Any, raw_ain: Any) -> tuple[str, str | None]:
    """Return ``(apn, ain)`` for a parcel feature without ever raising.

    The canonical ``5077-019-003`` APN and 10-digit AIN are produced when the value holds exactly
    ten digits. Anything else (placeholder text such as ``UNKNOWN``, an 11-digit value, a float
    serialisation) degrades to the raw text (or ``"unknown"``) for ``apn`` and ``None`` for
    ``ain``, so one odd County record cannot turn an address lookup into a server error.
    """
    apn = "unknown"
    if raw_apn is not None:
        text = _identifier_text(raw_apn)
        try:
            apn = normalize_apn(text)
        except ValueError:
            apn = text or "unknown"
    ain: str | None = None
    if raw_ain is not None:
        try:
            ain = apn_to_ain(_identifier_text(raw_ain))
        except ValueError:
            ain = None
    return apn, ain


def build_parcel(
    attributes: dict[str, Any],
    geometry: dict[str, Any] | BaseGeometry,
    *,
    dataset: Dataset | None = None,
    source_dataset: str = "parcels",
) -> Parcel:
    """Assemble a :class:`Parcel` from raw layer attributes and a 4326 geometry.

    Field names come from the catalogue entry when given, else the LA County defaults
    (``APN``, ``AIN``, ``SitusFullAddress``, ``UseType``, ``UseDescription``, ``Shape_Area``).
    Lot area uses the assessor area when present and within 25 % of the EPSG:2229 geometry
    area; otherwise the geometry area. Width/depth come from the minimum rotated rectangle.
    """
    fields = dict(dataset.fields) if dataset else {}
    apn_field = fields.get("apn", "APN")
    ain_field = fields.get("ain", "AIN")
    situs_field = fields.get("situs_address", "SitusFullAddress")
    use_type_field = fields.get("use_type", "UseType")
    use_desc_field = fields.get("use_description", "UseDescription")
    area_field = fields.get("lot_area_sqft", "Shape_Area")

    geom = to_shape(geometry)
    geom_area = area_sqft(geom)

    apn, ain = parcel_identifiers(
        _first_present(attributes, apn_field, ain_field),
        _first_present(attributes, ain_field, apn_field),
    )

    lot_area = geom_area
    lot_area_source = "geometry"
    assessor_area = _first_present(attributes, area_field, "Shape__Area", "SHAPE_Area")
    try:
        assessor_area_f = float(assessor_area) if assessor_area is not None else None
    except (TypeError, ValueError):
        assessor_area_f = None
    if assessor_area_f and assessor_area_f > 0 and geom_area > 0:
        if abs(assessor_area_f - geom_area) / geom_area <= ASSESSOR_AREA_TOLERANCE:
            lot_area = assessor_area_f
            lot_area_source = "assessor"

    width, depth = min_rotated_rectangle_dims(geom)
    centroid = geom.centroid
    return Parcel(
        apn=apn,
        ain=ain,
        situs_address=_first_present(attributes, situs_field),
        use_type=_first_present(attributes, use_type_field),
        use_description=_first_present(attributes, use_desc_field),
        lot_area_sqft=round(lot_area, 1),
        lot_area_source=lot_area_source,
        lot_width_ft=width,
        lot_depth_ft=depth,
        dimensions_source="min_rotated_rectangle",
        geometry=mapping(geom),
        centroid=(round(centroid.x, 7), round(centroid.y, 7)),
        source_dataset=source_dataset,
        attributes=dict(attributes),
    )


def build_zoning_hit(attributes: dict[str, Any], fraction: float, dataset: Dataset) -> ZoningHit:
    """Build a :class:`ZoningHit` using the catalogue's field mapping for the zoning layer."""
    f = dataset.fields
    zone_string = str(attributes.get(f.get("zone_string", "ZONE_CMPLT")) or "").strip()
    zone_class = str(attributes.get(f.get("zone_class", "ZONE_CLASS")) or "").strip()
    if not zone_class and zone_string:
        zone_class = zone_string.split("-")[0].lstrip("[(QT])")
    height = attributes.get(f.get("height_district", "HEIGHT_DIST"))
    return ZoningHit(
        zone_string=zone_string,
        zone_class=zone_class,
        height_district=str(height).strip() if height not in (None, "") else None,
        area_fraction=fraction,
        attributes=dict(attributes),
    )


def build_overlay_hit(attributes: dict[str, Any], fraction: float, dataset: Dataset) -> OverlayHit:
    """Build an :class:`OverlayHit`, naming it from the dataset's ``name`` field when present."""
    name = None
    if dataset.name_field:
        value = attributes.get(dataset.name_field)
        name = str(value).strip() if value not in (None, "") else None
    return OverlayHit(
        dataset_key=dataset.key, name=name, attributes=dict(attributes), area_fraction=fraction
    )
