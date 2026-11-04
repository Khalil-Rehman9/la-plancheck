"""Sentry / Langfuse hooks are no-ops without configuration and never reach the network."""

from __future__ import annotations

from typing import Any

import pytest
import sentry_sdk
from lapc_api_testhelpers import make_settings

from lapc_api.observability import (
    SENTRY_TRACES_SAMPLE_RATE,
    NullSpan,
    NullTracer,
    get_langfuse,
    init_observability,
    langfuse_configured,
)


def test_no_sentry_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: calls.append(kw))
    assert init_observability(make_settings(sentry_dsn=None)) is False
    assert init_observability(make_settings(sentry_dsn="  ")) is False
    assert calls == []


def test_sentry_init_called_with_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: calls.append(kw))
    assert init_observability(make_settings(sentry_dsn="https://k@o0.ingest.sentry.io/1")) is True
    assert len(calls) == 1
    assert calls[0]["dsn"] == "https://k@o0.ingest.sentry.io/1"
    assert calls[0]["traces_sample_rate"] == SENTRY_TRACES_SAMPLE_RATE == 0.1
    assert calls[0]["send_default_pii"] is False


def test_langfuse_null_tracer_without_keys() -> None:
    settings = make_settings(langfuse_public_key="pk", langfuse_secret_key=None, langfuse_host=None)
    assert langfuse_configured(settings) is False
    tracer = get_langfuse(settings)
    assert isinstance(tracer, NullTracer)
    assert isinstance(get_langfuse(None), NullTracer)
    with tracer.trace("job", job_id="j") as trace:
        span = trace.span("extract")
        span.update(facts=3)
        span.end()
    assert isinstance(trace, NullSpan) and trace.attributes["job_id"] == "j"
    tracer.flush()
    tracer.end()


def test_langfuse_keys_without_package_is_null_tracer(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    settings = make_settings(
        langfuse_public_key="pk", langfuse_secret_key="sk", langfuse_host="https://langfuse.test"
    )
    assert langfuse_configured(settings) is True
    real_import = importlib.import_module

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "langfuse":
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert isinstance(get_langfuse(settings), NullTracer)


def test_langfuse_client_constructed_when_importable(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import types

    created: list[dict[str, Any]] = []
    fake = types.SimpleNamespace(Langfuse=lambda **kw: created.append(kw) or "client")
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name, *a, **k: fake if name == "langfuse" else real_import(name, *a, **k),
    )
    settings = make_settings(
        langfuse_public_key="pk", langfuse_secret_key="sk", langfuse_host="https://langfuse.test"
    )
    assert get_langfuse(settings) == "client"
    assert created == [{"public_key": "pk", "secret_key": "sk", "host": "https://langfuse.test"}]
