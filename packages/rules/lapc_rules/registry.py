"""Registry of deterministic check functions referenced by name from rule packs."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .models import CheckResult

CheckFn = Callable[[dict[str, Any], dict[str, Any]], CheckResult]

_REGISTRY: dict[str, CheckFn] = {}


class UnknownCheckError(KeyError):
    """Raised when a rule names a check function that is not registered."""


def register_check(name: str) -> Callable[[CheckFn], CheckFn]:
    """Register ``fn`` under ``name`` so YAML rules can reference it via ``check: name``."""

    def decorator(fn: CheckFn) -> CheckFn:
        if name in _REGISTRY and _REGISTRY[name] is not fn:
            raise ValueError(f"check {name!r} is already registered")
        _REGISTRY[name] = fn
        return fn

    return decorator


def get_check(name: str) -> CheckFn:
    """Return the check function registered under ``name``."""
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise UnknownCheckError(name) from exc


def known_checks() -> list[str]:
    """Return the sorted names of all registered checks."""
    return sorted(_REGISTRY)
