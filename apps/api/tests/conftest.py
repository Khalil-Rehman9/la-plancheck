"""Shared fixtures for the ``lapc_api`` tests: offline (fixtures store, fixture geocoder, no key)."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# Pin the offline configuration before anything imports ``lapc_api.main`` (whose module-level
# ``app`` reads the environment).
os.environ["LAPC_DATA_MODE"] = "fixtures"
os.environ["LAPC_GEOCODER"] = "fixture"
os.environ.pop("ANTHROPIC_API_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from lapc_api_testhelpers import (  # noqa: E402
    ENNIS_HOUSE,
    FIXTURES_DIR,
    GETTY_HOUSE,
    VENICE_OFW,
    make_settings,
)

from lapc_api.main import create_app  # noqa: E402
from lapc_api.schemas import FeasibilityReport, FeasibilityRequest  # noqa: E402
from lapc_api.services.feasibility import ReportContext, assemble_report  # noqa: E402
from lapc_api.settings import Settings  # noqa: E402


@pytest.fixture(scope="session")
def settings() -> Settings:
    return make_settings()


@pytest.fixture(scope="session")
def ctx(settings: Settings) -> ReportContext:
    return ReportContext.from_settings(settings)


@pytest.fixture(scope="session")
def sites() -> list[dict[str, Any]]:
    return json.loads((FIXTURES_DIR / "sites.json").read_text())["sites"]


@pytest.fixture(scope="session")
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def getty_report(ctx: ReportContext) -> FeasibilityReport:
    """Deterministic report (no summary) for the Getty House fixture."""
    return assemble_report(FeasibilityRequest(address=GETTY_HOUSE), ctx)


@pytest.fixture(scope="session")
def ennis_report(ctx: ReportContext) -> FeasibilityReport:
    """Deterministic report (no summary) for the Ennis House fixture (hillside, VHFHSZ, HCM)."""
    return assemble_report(FeasibilityRequest(address=ENNIS_HOUSE), ctx)


@pytest.fixture(scope="session")
def venice_report(ctx: ReportContext) -> FeasibilityReport:
    """Deterministic report (no summary) for the Venice fixture (coastal, specific plan)."""
    return assemble_report(FeasibilityRequest(address=VENICE_OFW), ctx)


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR
