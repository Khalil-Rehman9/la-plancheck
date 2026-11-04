"""Filesystem locations honoured by ``lapc_geo`` (fixtures dir, repo root)."""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
#: ``packages/geo`` – the directory that holds ``fixtures/`` and ``tests/``.
PACKAGE_ROOT = PACKAGE_DIR.parent
DEFAULT_FIXTURES_DIR = PACKAGE_ROOT / "fixtures"


def repo_root() -> Path | None:
    """Walk up from this file until a directory containing ``pyproject.toml`` and ``packages/``."""
    for parent in PACKAGE_DIR.parents:
        if (parent / "pyproject.toml").exists() and (parent / "packages").is_dir():
            return parent
    return None


def default_fixtures_dir() -> Path:
    """Resolve ``LAPC_FIXTURES_DIR`` (relative paths are taken from the repo root), else the
    package's own ``fixtures/`` directory."""
    configured = os.environ.get("LAPC_FIXTURES_DIR")
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            base = repo_root() or Path.cwd()
            path = base / path
        return path
    return DEFAULT_FIXTURES_DIR
