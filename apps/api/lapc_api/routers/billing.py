"""``POST /billing/checkout`` and ``POST /billing/webhook`` (section 6.7)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from ..auth import CurrentUser, get_current_user
from ..billing import BillingError, InvalidSignature, construct_event, create_checkout, handle_event
from ..db import AccountsRepo
from ..schemas import CheckoutResponse, PlanCheckErrorResponse, WebhookResponse
from .feasibility import Context

router = APIRouter(prefix="/billing", tags=["billing"])

User = Annotated[CurrentUser, Depends(get_current_user)]

_ERRORS = {
    400: {"model": PlanCheckErrorResponse, "description": "Invalid signature"},
    404: {"model": PlanCheckErrorResponse, "description": "Billing disabled"},
}


@router.post("/checkout", response_model=CheckoutResponse, responses=_ERRORS)
def checkout(ctx: Context, user: User) -> CheckoutResponse:
    """Create a Stripe Checkout Session for one credit pack."""
    settings = ctx.settings
    if not settings.billing_enabled:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "billing_disabled",
                "message": "billing is off (LAPC_BILLING_MODE=off)",
            },
        )
    try:
        return create_checkout(settings, user)
    except BillingError as exc:
        raise HTTPException(
            status_code=503, detail={"code": "billing_misconfigured", "message": str(exc)}
        ) from exc


@router.post("/webhook", response_model=WebhookResponse, responses=_ERRORS)
async def webhook(
    request: Request,
    ctx: Context,
    stripe_signature: Annotated[str | None, Header(alias="Stripe-Signature")] = None,
) -> WebhookResponse:
    """Verify ``Stripe-Signature`` and grant credits for ``checkout.session.completed`` (once)."""
    settings = ctx.settings
    if not settings.billing_enabled:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "billing_disabled",
                "message": "billing is off (LAPC_BILLING_MODE=off)",
            },
        )
    payload = await request.body()
    try:
        event = construct_event(payload, stripe_signature, settings)
    except InvalidSignature as exc:
        raise HTTPException(
            status_code=400, detail={"code": "invalid_signature", "message": str(exc)}
        ) from exc
    except BillingError as exc:
        raise HTTPException(
            status_code=503, detail={"code": "billing_misconfigured", "message": str(exc)}
        ) from exc
    return handle_event(event, settings, AccountsRepo(ctx.require_db()))
