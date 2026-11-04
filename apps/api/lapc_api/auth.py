"""Authentication (``PHASE2_CONTRACTS.md`` section 6.7).

Mode ``none``: every request is the user ``anonymous``. Mode ``clerk``: ``Authorization: Bearer
<Clerk session JWT>`` is verified against the JWKS at ``CLERK_JWKS_URL`` (RS256) with
``CLERK_ISSUER`` as ``iss`` (and ``CLERK_AUDIENCE`` as ``aud`` when set); any failure is
``401 unauthorized``. The JWKS is fetched once and cached; an unknown ``kid`` triggers one refresh.

Clerk itself is unreachable in the build environment: the verifier is exercised only with a
locally generated RSA key served through ``httpx.MockTransport``. Developer check:
``LAPC_AUTH_MODE=clerk CLERK_JWKS_URL=... CLERK_ISSUER=...`` and a real session token against
``GET /me``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import HTTPException, Request

from .settings import Settings

log = logging.getLogger(__name__)

ANONYMOUS_USER_ID = "anonymous"
JWKS_TIMEOUT_S = 5.0
JWKS_CACHE_TTL_S = 3600.0
REQUIRED_CLAIMS = ("exp", "iat", "sub")


@dataclass(frozen=True)
class CurrentUser:
    """Who is calling."""

    user_id: str
    email: str | None
    auth_mode: str


ANONYMOUS = CurrentUser(user_id=ANONYMOUS_USER_ID, email=None, auth_mode="none")


class AuthError(Exception):
    """The bearer token is missing, malformed or does not verify."""


def unauthorized(message: str) -> HTTPException:
    """The ``401 {"detail": {"code": "unauthorized", ...}}`` response."""
    return HTTPException(
        status_code=401,
        detail={"code": "unauthorized", "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


class ClerkVerifier:
    """Verify Clerk session JWTs against a cached JWKS."""

    def __init__(
        self,
        jwks_url: str,
        issuer: str,
        audience: str | None = None,
        http_client: httpx.Client | None = None,
        *,
        cache_ttl_s: float = JWKS_CACHE_TTL_S,
    ) -> None:
        if not jwks_url or not issuer:
            raise ValueError("ClerkVerifier needs jwks_url and issuer")
        self.jwks_url = jwks_url
        self.issuer = issuer
        self.audience = audience
        self.http_client = http_client or httpx.Client(timeout=JWKS_TIMEOUT_S)
        self.cache_ttl_s = cache_ttl_s
        self._keys: dict[str, Any] = {}
        self._fetched_at = 0.0
        self._lock = threading.Lock()
        self.fetch_count = 0

    def _fetch(self) -> None:
        response = self.http_client.get(self.jwks_url)
        response.raise_for_status()
        payload = response.json()
        keys: dict[str, Any] = {}
        for entry in payload.get("keys", []):
            kid = entry.get("kid")
            if not kid:
                continue
            keys[kid] = jwt.PyJWK(entry).key
        self._keys = keys
        self._fetched_at = time.monotonic()
        self.fetch_count += 1

    def key_for(self, kid: str) -> Any:
        """The public key for ``kid`` (refreshing the JWKS when the kid is unknown or stale)."""
        with self._lock:
            stale = time.monotonic() - self._fetched_at > self.cache_ttl_s
            if kid not in self._keys or stale:
                self._fetch()
            key = self._keys.get(kid)
        if key is None:
            raise AuthError(f"unknown signing key {kid!r}")
        return key

    def verify(self, token: str) -> dict[str, Any]:
        """Decode and verify ``token``; returns its claims or raises :class:`AuthError`."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError(f"malformed token: {exc}") from exc
        kid = header.get("kid")
        if not kid:
            raise AuthError("token header has no kid")
        try:
            key = self.key_for(str(kid))
        except httpx.HTTPError as exc:
            raise AuthError(f"JWKS fetch failed: {exc}") from exc
        options: dict[str, Any] = {
            "require": list(REQUIRED_CLAIMS),
            "verify_aud": self.audience is not None,
        }
        try:
            return jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options=options,
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"invalid token: {exc}") from exc

    def user_from(self, token: str) -> CurrentUser:
        """The :class:`CurrentUser` for a verified token."""
        claims = self.verify(token)
        email = claims.get("email")
        return CurrentUser(
            user_id=str(claims["sub"]), email=str(email) if email else None, auth_mode="clerk"
        )


def build_clerk_verifier(settings: Settings) -> ClerkVerifier | None:
    """A verifier in ``clerk`` mode when the JWKS URL and issuer are configured, else ``None``."""
    if settings.auth_mode != "clerk":
        return None
    if not settings.clerk_jwks_url or not settings.clerk_issuer:
        log.warning(
            "LAPC_AUTH_MODE=clerk without CLERK_JWKS_URL / CLERK_ISSUER; every request is 401"
        )
        return None
    return ClerkVerifier(settings.clerk_jwks_url, settings.clerk_issuer, settings.clerk_audience)


def bearer_token(request: Request) -> str | None:
    """The token of an ``Authorization: Bearer ...`` header, or ``None``."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def get_current_user(request: Request) -> CurrentUser:
    """FastAPI dependency: the caller (``anonymous`` in mode ``none``, verified Clerk user else)."""
    ctx = getattr(request.app.state, "ctx", None)
    if ctx is None:
        raise HTTPException(status_code=503, detail="API is still starting up")
    settings: Settings = ctx.settings
    if settings.auth_mode != "clerk":
        return ANONYMOUS
    token = bearer_token(request)
    if token is None:
        raise unauthorized("missing bearer token")
    verifier: ClerkVerifier | None = getattr(ctx, "clerk_verifier", None)
    if verifier is None:
        raise unauthorized("Clerk verification is not configured on the server")
    try:
        return verifier.user_from(token)
    except AuthError as exc:
        raise unauthorized(str(exc)) from exc
