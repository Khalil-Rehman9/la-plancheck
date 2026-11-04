"""``GET /me``: who is calling, the auth/billing modes and the credit balance."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..auth import CurrentUser, get_current_user
from ..db import AccountsRepo
from ..schemas import MeResponse
from .feasibility import Context

router = APIRouter(tags=["account"])

User = Annotated[CurrentUser, Depends(get_current_user)]


@router.get("/me", response_model=MeResponse)
def me(ctx: Context, user: User) -> MeResponse:
    """The current user (``anonymous`` in auth mode ``none``) and credits (``null`` when billing is off)."""
    settings = ctx.settings
    credits: int | None = None
    if settings.billing_enabled:
        accounts = AccountsRepo(ctx.require_db())
        account = accounts.get_or_create(
            user.user_id, email=user.email, auth_mode=user.auth_mode
        )
        credits = int(account.get("credits", 0))
    return MeResponse(
        user_id=user.user_id,
        email=user.email,
        auth_mode=settings.auth_mode,
        billing_mode=settings.billing_mode,
        credits=credits,
    )
