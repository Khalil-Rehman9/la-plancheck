"""Observability hooks (section 6.7): Sentry and Langfuse, both no-ops unless configured.

``init_observability`` calls ``sentry_sdk.init`` only when ``SENTRY_DSN`` is set. ``get_langfuse``
returns a Langfuse client only when all three ``LANGFUSE_*`` variables are set **and** the optional
``langfuse`` package imports (it is not installed here: ``pip install 'lapc-api[observability]'``);
otherwise :class:`NullTracer`, which has the same ``trace`` / ``span`` / ``end`` surface. Neither
service is reachable in the build environment; tests assert that nothing is attempted without the
variables and monkeypatch ``sentry_sdk.init`` to check the DSN is forwarded.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

import sentry_sdk

from .settings import Settings

log = logging.getLogger(__name__)

SENTRY_TRACES_SAMPLE_RATE = 0.1


class NullSpan:
    """A span that records nothing."""

    def __init__(self, name: str, **attributes: Any) -> None:
        self.name = name
        self.attributes = attributes

    def span(self, name: str, **attributes: Any) -> NullSpan:
        """A child span (also a no-op)."""
        return NullSpan(name, **attributes)

    def update(self, **attributes: Any) -> NullSpan:
        """Accept and ignore attribute updates."""
        self.attributes.update(attributes)
        return self

    def end(self, **attributes: Any) -> None:
        """Finish the span (no-op)."""
        self.attributes.update(attributes)

    def __enter__(self) -> NullSpan:
        return self

    def __exit__(self, *exc: object) -> None:
        self.end()


class NullTracer:
    """Stands in for the Langfuse client when tracing is off."""

    name = "null"

    def trace(self, name: str, **attributes: Any) -> NullSpan:
        """Start a (no-op) trace."""
        return NullSpan(name, **attributes)

    def span(self, name: str, **attributes: Any) -> NullSpan:
        """Start a (no-op) span."""
        return NullSpan(name, **attributes)

    def end(self, **attributes: Any) -> None:
        """No-op."""

    def flush(self) -> None:
        """No-op."""


def init_observability(settings: Settings) -> bool:
    """Initialise Sentry when ``SENTRY_DSN`` is set; returns whether it was initialised."""
    if not settings.sentry_dsn:
        log.debug("SENTRY_DSN unset; Sentry disabled")
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        send_default_pii=False,
        environment=settings.data_mode,
    )
    log.info("Sentry initialised")
    return True


def langfuse_configured(settings: Settings) -> bool:
    """Whether all three ``LANGFUSE_*`` variables are set."""
    return bool(
        settings.langfuse_public_key and settings.langfuse_secret_key and settings.langfuse_host
    )


def get_langfuse(settings: Settings | None = None) -> Any:
    """A Langfuse client when configured and importable, else :class:`NullTracer`."""
    if settings is None or not langfuse_configured(settings):
        return NullTracer()
    try:
        module = importlib.import_module("langfuse")
    except ImportError:
        log.warning("LANGFUSE_* set but the 'langfuse' package is not installed; tracing disabled")
        return NullTracer()
    # Unverified here (Langfuse is unreachable and the package is not installed): the client
    # constructor of langfuse>=2 takes public_key / secret_key / host.
    return module.Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        host=settings.langfuse_host,
    )
