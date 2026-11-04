"""Root pytest configuration shared by every package (``testpaths`` spans three of them).

Enforces the ``live`` marker from ``pyproject.toml``: a test marked ``live`` is skipped unless
``LAPC_LIVE=1``, so a newly added live test can never run in CI by accident.
"""

from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``live``-marked tests unless the developer opted in with ``LAPC_LIVE=1``."""
    if os.environ.get("LAPC_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live tests run only with LAPC_LIVE=1")
    for item in items:
        if item.get_closest_marker("live"):
            item.add_marker(skip)
