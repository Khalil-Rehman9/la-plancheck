"""``POST /feasibility``, ``GET /health``, ``GET /rules/{zone_string}``, ``GET /datasets``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from lapc_geo import GeocodeFailed, OutsideCityOfLA, ParcelNotFound
from lapc_rules import SiteFacts

from ..schemas import (
    DatasetsResponse,
    ErrorResponse,
    FeasibilityReport,
    FeasibilityRequest,
    HealthResponse,
    RulesResponse,
)
from ..services.feasibility import ReportContext, build_report, rules_for_zone

router = APIRouter()


def get_context(request: Request) -> ReportContext:
    """The :class:`ReportContext` the app created at startup."""
    ctx = getattr(request.app.state, "ctx", None)
    if ctx is None:
        raise HTTPException(status_code=503, detail="API is still starting up")
    return ctx


Context = Annotated[ReportContext, Depends(get_context)]

_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Site could not be resolved"}}


def _not_found(code: str, exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})


@router.get("/health", response_model=HealthResponse, tags=["meta"])
async def health(ctx: Context) -> HealthResponse:
    """Liveness plus which data store, rule pack version and summary backend are active."""
    return HealthResponse(
        status="ok",
        data_mode=ctx.store.mode,  # type: ignore[arg-type]
        rules_version=ctx.pack.version,
        summary_backend=ctx.settings.summary_backend,
    )


@router.post(
    "/feasibility",
    response_model=FeasibilityReport,
    responses=_NOT_FOUND,
    tags=["feasibility"],
)
async def feasibility(body: FeasibilityRequest, ctx: Context) -> FeasibilityReport:
    """Run the site feasibility pre-check for an address or an APN."""
    try:
        return await build_report(body, ctx)
    except ParcelNotFound as exc:
        raise _not_found("parcel_not_found", exc) from exc
    except GeocodeFailed as exc:
        raise _not_found("geocode_failed", exc) from exc
    except OutsideCityOfLA as exc:
        raise _not_found("outside_city_of_la", exc) from exc


@router.get("/rules/{zone_string:path}", response_model=RulesResponse, tags=["rules"])
async def rules(
    zone_string: str,
    ctx: Context,
    hillside: Annotated[bool, Query(description="Inside the LAMC 12.03 Hillside Area")] = False,
    hcr: Annotated[bool, Query(description="Hillside Construction Regulation district")] = False,
    lot_area_sqft: Annotated[float | None, Query(gt=0, lt=1e9, allow_inf_nan=False)] = None,
    lot_width_ft: Annotated[float | None, Query(gt=0, lt=1e6, allow_inf_nan=False)] = None,
    lot_depth_ft: Annotated[float | None, Query(gt=0, lt=1e6, allow_inf_nan=False)] = None,
    average_slope_pct: Annotated[float | None, Query(ge=0, lt=1e4, allow_inf_nan=False)] = None,
    near_major_transit: Annotated[bool | None, Query()] = None,
    vhfhsz: bool = False,
    alquist_priolo: bool = False,
    liquefaction: bool = False,
    flood_zone: bool = False,
    hpoz: bool = False,
    historic_resource: bool = False,
    coastal_zone: bool = False,
) -> RulesResponse:
    """Development envelope, SB 9 and ADU rows for an arbitrary zone string such as ``R1-1-HCR``."""
    facts = SiteFacts(
        lot_area_sqft=lot_area_sqft,
        lot_width_ft=lot_width_ft,
        lot_depth_ft=lot_depth_ft,
        hillside_area=hillside,
        hcr=hcr,
        vhfhsz=vhfhsz,
        alquist_priolo=alquist_priolo,
        liquefaction=liquefaction,
        flood_zone=flood_zone,
        hpoz=hpoz,
        historic_resource=historic_resource,
        coastal_zone=coastal_zone,
        near_major_transit=near_major_transit,
        average_slope_pct=average_slope_pct,
    )
    return rules_for_zone(zone_string, facts, ctx)


@router.get("/datasets", response_model=DatasetsResponse, tags=["meta"])
def datasets(ctx: Context) -> DatasetsResponse:
    """The ``lapc_geo`` dataset catalogue (for the data-sources page).

    A plain ``def`` so FastAPI runs it in the threadpool: ``loaded_datasets()`` queries PostGIS
    in postgis mode.
    """
    return DatasetsResponse(
        count=len(ctx.catalog),
        data_mode=ctx.store.mode,  # type: ignore[arg-type]
        loaded=sorted(ctx.store.loaded_datasets()),
        datasets=ctx.catalog.to_records(),
    )
