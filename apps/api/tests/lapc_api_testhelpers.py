"""Constants and helpers shared by the ``lapc_api`` tests (importable as ``lapc_api_testhelpers``)."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

from lapc_api.settings import Settings, find_repo_root

REPO_ROOT = find_repo_root()
assert REPO_ROOT is not None, "tests must run from the repository checkout"
FIXTURES_DIR = REPO_ROOT / "packages" / "geo" / "fixtures"
SAMPLE_REPORT_PATH = REPO_ROOT / "docs" / "dev" / "fixtures" / "plancheck_report.sample.json"

GETTY_HOUSE = "605 S Irving Blvd, Los Angeles, CA 90005"
ENNIS_HOUSE = "2607 Glendower Ave, Los Angeles, CA 90027"
VENICE_OFW = "2509 Ocean Front Walk, Los Angeles, CA 90291"


def make_settings(**overrides: Any) -> Settings:
    """Offline settings; ``overrides`` are field names of :class:`Settings`.

    The app-DB / storage paths come from the environment pinned by ``conftest.py`` (session temp
    dir) unless overridden, so every test stays hermetic.
    """
    values: dict[str, Any] = {
        "data_mode": "fixtures",
        "geocoder": "fixture",
        "anthropic_api_key": None,
        "fixtures_dir": FIXTURES_DIR,
        "jobs_mode": "inline",
        "auth_mode": "none",
        "billing_mode": "off",
        "vision_backend": "deterministic",
        "storage": "local",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def isolated_settings(tmp_path: Path, **overrides: Any) -> Settings:
    """Offline settings with their own SQLite file and storage dir under ``tmp_path``."""
    values: dict[str, Any] = {
        "app_db": "sqlite",
        "app_sqlite_path": tmp_path / "app.sqlite3",
        "storage_dir": tmp_path / "uploads",
    }
    values.update(overrides)
    return make_settings(**values)


def redis_available(url: str, timeout_s: float = 1.0) -> bool:
    """``True`` when ``redis.Redis.from_url(url).ping()`` succeeds within ``timeout_s``."""
    import redis

    try:
        client = redis.Redis.from_url(
            url, socket_connect_timeout=timeout_s, socket_timeout=timeout_s
        )
        return bool(client.ping())
    except Exception:  # noqa: BLE001 - any connection problem means "skip"
        return False


def postgres_available(url: str, timeout_s: int = 2) -> bool:
    """``True`` when a Postgres connection to ``url`` succeeds within ``timeout_s`` seconds."""
    from lapc_api.db import probe_postgres

    return probe_postgres(url, timeout_s)


def free_port() -> int:
    """An unused TCP port on localhost."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
