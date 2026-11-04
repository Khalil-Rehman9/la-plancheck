"""Clerk JWT verification against a locally generated RSA JWKS, and the ``none`` mode."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from lapc_api_testhelpers import isolated_settings

from lapc_api.auth import ANONYMOUS, AuthError, ClerkVerifier, build_clerk_verifier
from lapc_api.main import create_app

ISSUER = "https://clerk.example.test"
JWKS_URL = "https://clerk.example.test/.well-known/jwks.json"


class Keys:
    """An RSA key pair and the JWKS document that publishes it."""

    def __init__(self, kid: str = "kid-1") -> None:
        self.kid = kid
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_jwk = json.loads(RSAAlgorithm.to_jwk(self.private.public_key()))
        public_jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
        self.jwks = {"keys": [public_jwk]}
        self.requests = 0

    def token(self, **claims: Any) -> str:
        now = int(time.time())
        payload = {"sub": "user_123", "iss": ISSUER, "iat": now, "exp": now + 600, **claims}
        kid = payload.pop("_kid", self.kid)
        return jwt.encode(payload, self.private, algorithm="RS256", headers={"kid": kid})

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests += 1
            assert str(request.url) == JWKS_URL
            return httpx.Response(200, json=self.jwks)

        return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
def verifier(keys: Keys) -> ClerkVerifier:
    return ClerkVerifier(JWKS_URL, ISSUER, http_client=keys.client())


def test_valid_token(keys: Keys, verifier: ClerkVerifier) -> None:
    user = verifier.user_from(keys.token(email="a@b.test"))
    assert user.user_id == "user_123" and user.email == "a@b.test" and user.auth_mode == "clerk"
    verifier.user_from(keys.token())
    assert keys.requests == 1  # JWKS fetched once and cached


def test_expired_token(keys: Keys, verifier: ClerkVerifier) -> None:
    now = int(time.time())
    with pytest.raises(AuthError, match="expired"):
        verifier.verify(keys.token(iat=now - 1200, exp=now - 600))


def test_wrong_issuer(keys: Keys, verifier: ClerkVerifier) -> None:
    with pytest.raises(AuthError, match="issuer"):
        verifier.verify(keys.token(iss="https://evil.example.test"))


def test_unknown_kid_refreshes_once_then_fails(keys: Keys, verifier: ClerkVerifier) -> None:
    verifier.verify(keys.token())
    assert keys.requests == 1
    with pytest.raises(AuthError, match="unknown signing key"):
        verifier.verify(keys.token(_kid="kid-rotated"))
    assert keys.requests == 2  # refreshed on the unknown kid


def test_kid_rotation_is_picked_up(keys: Keys, verifier: ClerkVerifier) -> None:
    verifier.verify(keys.token())
    rotated = Keys("kid-2")
    keys.jwks = rotated.jwks  # the IdP now serves the new key
    assert verifier.user_from(rotated.token()).user_id == "user_123"


def test_missing_kid_header_and_malformed(keys: Keys, verifier: ClerkVerifier) -> None:
    token = jwt.encode(
        {"sub": "u", "iss": ISSUER, "iat": 1, "exp": 2**31}, keys.private, algorithm="RS256"
    )
    with pytest.raises(AuthError, match="no kid"):
        verifier.verify(token)
    with pytest.raises(AuthError, match="malformed"):
        verifier.verify("not.a.jwt")


def test_missing_required_claims_and_wrong_algorithm(keys: Keys, verifier: ClerkVerifier) -> None:
    now = int(time.time())
    no_sub = jwt.encode(
        {"iss": ISSUER, "iat": now, "exp": now + 60},
        keys.private,
        algorithm="RS256",
        headers={"kid": keys.kid},
    )
    with pytest.raises(AuthError):
        verifier.verify(no_sub)
    hs = jwt.encode(
        {"sub": "u", "iss": ISSUER, "iat": now, "exp": now + 60},
        "s" * 32,
        algorithm="HS256",
        headers={"kid": keys.kid},
    )
    with pytest.raises(AuthError):
        verifier.verify(hs)


def test_audience_is_enforced_when_configured(keys: Keys) -> None:
    verifier = ClerkVerifier(JWKS_URL, ISSUER, audience="lapc", http_client=keys.client())
    assert verifier.verify(keys.token(aud="lapc"))["aud"] == "lapc"
    with pytest.raises(AuthError, match="(?i)audience"):
        verifier.verify(keys.token(aud="other"))
    with pytest.raises(AuthError):
        verifier.verify(keys.token())


def test_jwks_fetch_failure_is_auth_error(keys: Keys) -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    verifier = ClerkVerifier(JWKS_URL, ISSUER, http_client=client)
    with pytest.raises(AuthError, match="JWKS"):
        verifier.verify(keys.token())


def test_build_clerk_verifier(tmp_path: Path) -> None:
    assert build_clerk_verifier(isolated_settings(tmp_path)) is None
    assert build_clerk_verifier(isolated_settings(tmp_path, auth_mode="clerk")) is None
    verifier = build_clerk_verifier(
        isolated_settings(tmp_path, auth_mode="clerk", clerk_jwks_url=JWKS_URL, clerk_issuer=ISSUER)
    )
    assert isinstance(verifier, ClerkVerifier) and verifier.issuer == ISSUER
    with pytest.raises(ValueError):
        ClerkVerifier("", ISSUER)


def test_none_mode_is_anonymous(client: TestClient) -> None:
    response = client.get("/me")
    assert response.status_code == 200
    assert response.json() == {
        "user_id": "anonymous",
        "email": None,
        "auth_mode": "none",
        "billing_mode": "off",
        "credits": None,
    }
    assert ANONYMOUS.user_id == "anonymous"
    # a bearer token is ignored in mode none
    assert (
        client.get("/me", headers={"Authorization": "Bearer whatever"}).json()["user_id"]
        == "anonymous"
    )


@pytest.fixture
def clerk_client(tmp_path: Path, keys: Keys) -> Iterator[tuple[TestClient, Keys]]:
    settings = isolated_settings(
        tmp_path, auth_mode="clerk", clerk_jwks_url=JWKS_URL, clerk_issuer=ISSUER
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.ctx.clerk_verifier = ClerkVerifier(JWKS_URL, ISSUER, http_client=keys.client())
        yield client, keys


def test_clerk_mode_routes(clerk_client: tuple[TestClient, Keys]) -> None:
    client, keys = clerk_client
    assert client.get("/me").status_code == 401
    assert client.get("/me").json()["detail"]["code"] == "unauthorized"
    assert client.get("/me", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/plancheck/jobs").status_code == 401
    assert (
        client.post(
            "/plancheck/jobs", files={"file": ("a.pdf", b"%PDF-1.4")}, data={"address": "x"}
        ).status_code
        == 401
    )
    good = {"Authorization": f"Bearer {keys.token(email='me@example.test')}"}
    me = client.get("/me", headers=good)
    assert me.status_code == 200
    assert me.json() == {
        "user_id": "user_123",
        "email": "me@example.test",
        "auth_mode": "clerk",
        "billing_mode": "off",
        "credits": None,
    }
    assert client.get("/plancheck/jobs", headers=good).json() == {"jobs": []}
    assert client.get("/health").status_code == 200  # health stays public
    assert client.get("/health").json()["auth_mode"] == "clerk"


def test_clerk_mode_without_verifier_is_401(tmp_path: Path, keys: Keys) -> None:
    settings = isolated_settings(tmp_path, auth_mode="clerk")  # no JWKS url configured
    with TestClient(create_app(settings)) as client:
        response = client.get("/me", headers={"Authorization": f"Bearer {keys.token()}"})
    assert response.status_code == 401 and "not configured" in response.json()["detail"]["message"]
