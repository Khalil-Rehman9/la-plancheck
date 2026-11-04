"""Shared fixtures for the ``lapc_api`` tests: offline and hermetic (contract section 1).

Before anything imports ``lapc_api.main`` (whose module-level ``app`` reads the environment) the
isolation environment is pinned: fixtures data store and geocoder, SQLite application database
and local storage in a session temp dir, inline jobs, no auth, no billing, deterministic vision,
every secret unset. Tests that need another mode build their own ``Settings(...)`` / ``create_app``.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

SESSION_TMP = Path(tempfile.mkdtemp(prefix="lapc-api-tests-"))
atexit.register(shutil.rmtree, SESSION_TMP, True)

os.environ["LAPC_DATA_MODE"] = "fixtures"
os.environ["LAPC_GEOCODER"] = "fixture"
os.environ["LAPC_APP_DB"] = "sqlite"
os.environ["LAPC_APP_SQLITE_PATH"] = str(SESSION_TMP / "app.sqlite3")
os.environ["LAPC_STORAGE"] = "local"
os.environ["LAPC_STORAGE_DIR"] = str(SESSION_TMP / "uploads")
os.environ["LAPC_JOBS_MODE"] = "inline"
os.environ["LAPC_AUTH_MODE"] = "none"
os.environ["LAPC_BILLING_MODE"] = "off"
os.environ["LAPC_VISION_BACKEND"] = "deterministic"
for _var in list(os.environ):
    if _var.startswith(("LANGFUSE_", "STRIPE_", "CLERK_")):
        os.environ.pop(_var, None)
for _var in ("ANTHROPIC_API_KEY", "SENTRY_DSN", "LAPC_PUBLIC_API_URL", "LAPC_CORRECTIONS_MODEL"):
    os.environ.pop(_var, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from lapc_api_testhelpers import (  # noqa: E402
    ENNIS_HOUSE,
    FIXTURES_DIR,
    GETTY_HOUSE,
    SAMPLE_REPORT_PATH,
    VENICE_OFW,
    make_settings,
)

from lapc_api.main import create_app  # noqa: E402
from lapc_api.schemas import FeasibilityReport, FeasibilityRequest  # noqa: E402
from lapc_api.services.feasibility import ReportContext, assemble_report  # noqa: E402
from lapc_api.settings import Settings  # noqa: E402


@pytest.fixture(scope="session")
def session_tmp() -> Path:
    return SESSION_TMP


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
def sample_report() -> dict[str, Any]:
    """The canonical ``plancheck_report.sample.json``."""
    return json.loads(SAMPLE_REPORT_PATH.read_text())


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


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two synthetic sets per project type (``_01`` unperturbed, ``_02`` perturbed; PDF + DXF twins)."""
    from lapc_extract.synth import generate

    out = tmp_path_factory.mktemp("synth")
    generate(out, seed=7, count_per_type=2, dxf=True)
    return out
