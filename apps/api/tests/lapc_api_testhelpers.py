"""Constants and helpers shared by the ``lapc_api`` tests (importable as ``lapc_api_testhelpers``)."""

from __future__ import annotations

from typing import Any

from lapc_api.settings import Settings, find_repo_root

REPO_ROOT = find_repo_root()
assert REPO_ROOT is not None, "tests must run from the repository checkout"
FIXTURES_DIR = REPO_ROOT / "packages" / "geo" / "fixtures"

GETTY_HOUSE = "605 S Irving Blvd, Los Angeles, CA 90005"
ENNIS_HOUSE = "2607 Glendower Ave, Los Angeles, CA 90027"
VENICE_OFW = "2509 Ocean Front Walk, Los Angeles, CA 90291"


def make_settings(**overrides: Any) -> Settings:
    """Offline settings; ``overrides`` are field names of :class:`Settings`."""
    values: dict[str, Any] = {
        "data_mode": "fixtures",
        "geocoder": "fixture",
        "anthropic_api_key": None,
        "fixtures_dir": FIXTURES_DIR,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)
