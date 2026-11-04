"""Shared fixtures for the lapc_rules tests."""

from __future__ import annotations

import pytest

from lapc_rules import RulePack, default_pack


@pytest.fixture(scope="session")
def pack() -> RulePack:
    """The default City of LA residential pack, loaded once per session."""
    return default_pack()
