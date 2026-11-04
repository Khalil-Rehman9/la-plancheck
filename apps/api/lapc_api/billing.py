"""Billing (section 6.7): Stripe Checkout for credits and the signed webhook that grants them.

Mode ``off``: jobs are free, ``POST /billing/checkout`` is ``404 billing_disabled``. Mode
``stripe``: a job needs one available credit (``402 payment_required``), ``POST /billing/checkout``
creates a Checkout Session and ``POST /billing/webhook`` verifies ``Stripe-Signature`` with
``stripe.Webhook.construct_event`` (an offline HMAC check) and grants ``LAPC_CREDITS_PER_CHECKOUT``
credits once per event id.

Stripe is unreachable in the build environment: ``stripe.checkout.Session.create`` is only ever
monkeypatched in tests and the webhook is signed locally. Developer check: ``stripe listen
--forward-to localhost:8000/billing/webhook`` with ``LAPC_BILLING_MODE=stripe STRIPE_*`` set.
"""

from __future__ import annotations

import logging
from typing import Any

import stripe

from .auth import CurrentUser
from .db import AccountsRepo
from .schemas import CheckoutResponse, WebhookResponse
from .settings import Settings

log = logging.getLogger(__name__)

CHECKOUT_COMPLETED = "checkout.session.completed"


class BillingError(Exception):
    """Billing is misconfigured for the requested operation."""


class InvalidSignature(BillingError):
    """The webhook payload does not carry a valid ``Stripe-Signature``."""


def require_stripe(settings: Settings) -> None:
    """Raise :class:`BillingError` unless Stripe mode is fully configured."""
    if not settings.billing_enabled:
        raise BillingError("billing is disabled (LAPC_BILLING_MODE=off)")
    missing = [
        name
        for name, value in (
            ("STRIPE_SECRET_KEY", settings.stripe_secret_key),
            ("STRIPE_PRICE_ID", settings.stripe_price_id),
            ("LAPC_BILLING_SUCCESS_URL", settings.billing_success_url),
            ("LAPC_BILLING_CANCEL_URL", settings.billing_cancel_url),
        )
        if not value
    ]
    if missing:
        raise BillingError("Stripe billing is missing: " + ", ".join(missing))


def create_checkout(settings: Settings, user: CurrentUser) -> CheckoutResponse:
    """Create a Stripe Checkout Session for one credit pack (``mode="payment"``)."""
    require_stripe(settings)
    session: Any = stripe.checkout.Session.create(
        api_key=settings.stripe_secret_key,
        mode="payment",
        line_items=[{"price": settings.stripe_price_id, "quantity": 1}],
        success_url=settings.billing_success_url,
        cancel_url=settings.billing_cancel_url,
        client_reference_id=user.user_id,
        metadata={"user_id": user.user_id, "credits": str(settings.credits_per_checkout)},
    )
    url = session["url"] if isinstance(session, dict) else session.url
    session_id = session["id"] if isinstance(session, dict) else session.id
    return CheckoutResponse(checkout_url=str(url), session_id=str(session_id))


def construct_event(payload: bytes, signature: str | None, settings: Settings) -> Any:
    """Verify the webhook signature and parse the event (raises :class:`InvalidSignature`)."""
    if not settings.stripe_webhook_secret:
        raise BillingError("STRIPE_WEBHOOK_SECRET is not set")
    if not signature:
        raise InvalidSignature("missing Stripe-Signature header")
    try:
        return stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except stripe.SignatureVerificationError as exc:
        raise InvalidSignature(str(exc)) from exc
    except ValueError as exc:
        raise InvalidSignature(f"invalid payload: {exc}") from exc


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def handle_event(event: Any, settings: Settings, accounts: AccountsRepo) -> WebhookResponse:
    """Grant credits for ``checkout.session.completed``; other events are acknowledged."""
    event_type = str(_get(event, "type", ""))
    event_id = str(_get(event, "id", ""))
    if event_type != CHECKOUT_COMPLETED:
        return WebhookResponse(received=True, duplicate=False, credits_granted=0)
    session = _get(_get(event, "data", {}) or {}, "object", {}) or {}
    user_id = _get(session, "client_reference_id") or (_get(session, "metadata") or {}).get(
        "user_id"
    )
    if not user_id:
        log.warning("checkout.session.completed %s without client_reference_id", event_id)
        return WebhookResponse(received=True, duplicate=False, credits_granted=0)
    granted = accounts.add_credits(
        str(user_id),
        settings.credits_per_checkout,
        "checkout",
        stripe_event_id=event_id or None,
    )
    if not granted:
        return WebhookResponse(received=True, duplicate=True, credits_granted=0)
    return WebhookResponse(
        received=True, duplicate=False, credits_granted=settings.credits_per_checkout
    )
