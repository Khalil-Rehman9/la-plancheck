"""Shared fixtures for the ``lapc_corrections`` tests (offline, hermetic)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lapc_corrections import CorrectionTable, default_table

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGE_DIR = REPO_ROOT / "packages" / "corrections" / "lapc_corrections"
SAMPLE_LETTERS_DIR = PACKAGE_DIR / "data" / "sample_letters"
SAMPLE_REPORT = REPO_ROOT / "docs" / "dev" / "fixtures" / "plancheck_report.sample.json"


@pytest.fixture(scope="session")
def table() -> CorrectionTable:
    """The shipped curated table, loaded once per session."""
    return default_table()


@pytest.fixture(scope="session")
def letters_dir() -> Path:
    """Directory of the three synthetic sample letters."""
    return SAMPLE_LETTERS_DIR


@pytest.fixture(scope="session")
def sample_report() -> dict[str, Any]:
    """The architect-owned sample ``PlanCheckReport`` fixture."""
    return json.loads(SAMPLE_REPORT.read_text(encoding="utf-8"))
