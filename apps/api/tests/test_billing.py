"""Stripe billing: checkout (monkeypatched), locally signed webhook, credits around jobs."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import stripe
from fastapi.testclient import TestClient
from lapc_api_testhelpers import GETTY_HOUSE, isolated_settings

from lapc_api.billing import BillingError, create_checkout, require_stripe
from lapc_api.main import create_app

SECRET = "whsec_test_secret"


def _sign(payload: bytes, secret: str = SECRET, t: int | None = None) -> str:
    t = t or int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.{payload.decode()}".encode(), hashlib.sha256).hexdigest()
    return f"t={t},v1={sig}"


def _event(
    event_id: str, user_id: str = "anonymous", kind: str = "checkout.session.completed"
) -> bytes:
    event: dict[str, Any] = {
        "id": event_id,
        "object": "event",
        "api_version": "2024-06-20",
        "created": int(time.time()),
        "type": kind,
        "data": {
            "object": {
                "id": "cs_test_1",
                "object": "checkout.session",
                "client_reference_id": user_id,
                "metadata": {"user_id": user_id},
                "payment_status": "paid",
            }
        },
    }
    return json.dumps(event).encode()


@pytest.fixture
def stripe_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = isolated_settings(
        tmp_path,
        billing_mode="stripe",
        stripe_secret_key="sk_test_x",
        stripe_webhook_secret=SECRET,
        stripe_price_id="price_123",
        billing_success_url="http://localhost:3000/plancheck?paid=1",
        billing_cancel_url="http://localhost:3000/plancheck",
        credits_per_checkout=1,
    )
    with TestClient(create_app(settings)) as client:
        yield client


def _wait(client: TestClient, job_id: str, timeout: float = 90.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/plancheck/jobs/{job_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish")


def test_checkout_disabled_in_off_mode(client: TestClient) -> None:
    response = client.post("/billing/checkout")
    assert response.status_code == 404 and response.json()["detail"]["code"] == "billing_disabled"
    assert client.post("/billing/webhook", content=b"{}").status_code == 404


def test_checkout_creates_session(
    monkeypatch: pytest.MonkeyPatch, stripe_client: TestClient
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_create(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"id": "cs_test_abc", "url": "https://checkout.stripe.com/c/pay/cs_test_abc"}

    monkeypatch.setattr(stripe.checkout.Session, "create", fake_create)
    response = stripe_client.post("/billing/checkout")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "checkout_url": "https://checkout.stripe.com/c/pay/cs_test_abc",
        "session_id": "cs_test_abc",
    }
    call = calls[0]
    assert call["mode"] == "payment" and call["api_key"] == "sk_test_x"
    assert call["line_items"] == [{"price": "price_123", "quantity": 1}]
    assert call["client_reference_id"] == "anonymous" and call["metadata"]["user_id"] == "anonymous"
    assert call["success_url"].endswith("paid=1") and call["cancel_url"]


def test_checkout_misconfigured(tmp_path: Path) -> None:
    settings = isolated_settings(tmp_path, billing_mode="stripe", stripe_secret_key="sk")
    with pytest.raises(BillingError, match="STRIPE_PRICE_ID"):
        require_stripe(settings)
    with pytest.raises(BillingError):
        create_checkout(isolated_settings(tmp_path), user=None)  # type: ignore[arg-type]
    with TestClient(create_app(settings)) as client:
        assert client.post("/billing/checkout").status_code == 503


def test_webhook_grants_credits_once(stripe_client: TestClient) -> None:
    assert stripe_client.get("/me").json()["credits"] == 0
    payload = _event("evt_001")
    first = stripe_client.post(
        "/billing/webhook", content=payload, headers={"Stripe-Signature": _sign(payload)}
    )
    assert first.status_code == 200, first.text
    assert first.json() == {"received": True, "duplicate": False, "credits_granted": 1}
    assert stripe_client.get("/me").json()["credits"] == 1
    again = stripe_client.post(
        "/billing/webhook", content=payload, headers={"Stripe-Signature": _sign(payload)}
    )
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert stripe_client.get("/me").json()["credits"] == 1
    other = _event("evt_002", kind="payment_intent.succeeded")
    acked = stripe_client.post(
        "/billing/webhook", content=other, headers={"Stripe-Signature": _sign(other)}
    )
    assert acked.json() == {"received": True, "duplicate": False, "credits_granted": 0}


def test_webhook_bad_signature(stripe_client: TestClient) -> None:
    payload = _event("evt_bad")
    wrong = stripe_client.post(
        "/billing/webhook",
        content=payload,
        headers={"Stripe-Signature": _sign(payload, secret="other")},
    )
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "invalid_signature"
    missing = stripe_client.post("/billing/webhook", content=payload)
    assert missing.status_code == 400
    stale = stripe_client.post(
        "/billing/webhook",
        content=payload,
        headers={"Stripe-Signature": _sign(payload, t=int(time.time()) - 3600)},
    )
    assert stale.status_code == 400  # outside Stripe's default tolerance
    assert stripe_client.get("/me").json()["credits"] == 0


def test_job_needs_credit_consumes_and_refunds(stripe_client: TestClient, synth_dir: Path) -> None:
    pdf = (synth_dir / "single_family_01.pdf").read_bytes()
    denied = stripe_client.post(
        "/plancheck/jobs",
        files={"file": ("single_family_01.pdf", pdf, "application/pdf")},
        data={"address": GETTY_HOUSE, "include_summary": "false"},
    )
    assert denied.status_code == 402 and denied.json()["detail"]["code"] == "payment_required"
    assert stripe_client.get("/plancheck/jobs").json() == {"jobs": []}

    for event_id in ("evt_a", "evt_b"):
        payload = _event(event_id)
        stripe_client.post(
            "/billing/webhook", content=payload, headers={"Stripe-Signature": _sign(payload)}
        )
    assert stripe_client.get("/me").json()["credits"] == 2

    ok = stripe_client.post(
        "/plancheck/jobs",
        files={"file": ("single_family_01.pdf", pdf, "application/pdf")},
        data={"address": GETTY_HOUSE, "include_summary": "false"},
    )
    assert ok.status_code == 202, ok.text
    assert stripe_client.get("/me").json()["credits"] == 1
    assert _wait(stripe_client, ok.json()["job_id"])["status"] == "done"
    assert stripe_client.get("/me").json()["credits"] == 1  # success keeps the credit consumed

    failing = stripe_client.post(
        "/plancheck/jobs",
        files={"file": ("single_family_01.pdf", pdf, "application/pdf")},
        data={"address": "1 Nowhere St, Los Angeles, CA 90000", "include_summary": "false"},
    )
    assert failing.status_code == 202
    assert stripe_client.get("/me").json()["credits"] == 0
    failed = _wait(stripe_client, failing.json()["job_id"])
    assert failed["status"] == "failed" and failed["error"]["code"] == "geocode_failed"
    assert stripe_client.get("/me").json()["credits"] == 1  # refunded on failure
    assert stripe_client.get("/health").json()["billing_mode"] == "stripe"
