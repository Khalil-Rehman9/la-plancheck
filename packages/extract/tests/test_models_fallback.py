"""The temporary fallback copies in ``models.py`` must match ``lapc_rules.findings`` exactly."""

from __future__ import annotations

import builtins
import importlib.util
import sys
from pathlib import Path

import pytest

import lapc_extract.models as models

MODELS_PATH = Path(models.__file__)


def _load_models_without_findings(monkeypatch: pytest.MonkeyPatch):
    """Import a fresh copy of models.py with ``lapc_rules.findings`` unavailable."""
    real_import = builtins.__import__

    def blocked(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "lapc_rules.findings":
            raise ImportError("blocked for the fallback test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked)
    spec = importlib.util.spec_from_file_location("_lapc_extract_models_fallback", MODELS_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # pydantic resolves the Literal aliases through sys.modules, as it does for a normal import
    sys.modules["_lapc_extract_models_fallback"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        monkeypatch.undo()
        sys.modules.pop("_lapc_extract_models_fallback", None)
    return module


def test_fallback_is_marked_temporary() -> None:
    source = MODELS_PATH.read_text()
    assert (
        "# TEMPORARY fallback until lapc_rules.findings lands; the integrator deletes this branch"
        in source
    )


def test_fallback_definitions_match_lapc_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    rules = pytest.importorskip("lapc_rules.findings")
    fallback = _load_models_without_findings(monkeypatch)
    assert fallback.FACT_KEYS == rules.FACT_KEYS
    assert {k: v.model_dump() for k, v in fallback.FACT_SPECS.items()} == {
        k: v.model_dump() for k, v in rules.FACT_SPECS.items()
    }
    for name in ("SheetRef", "ProposalFact", "FactSpec"):
        ours = getattr(fallback, name).model_fields
        theirs = getattr(rules, name).model_fields
        assert set(ours) == set(theirs), name
        for field, info in ours.items():
            assert info.default == theirs[field].default or (
                info.is_required() and theirs[field].is_required()
            ), (name, field)
    ref = fallback.SheetRef(page_index=1, bbox=[0, 0, 1, 1], raw_text="x")
    rules.SheetRef.model_validate(ref.model_dump())
    fact = fallback.ProposalFact(
        key="stories",
        label="Stories",
        value=2,
        unit="stories",
        confidence=0.9,
        method="text_table",
        sources=[ref],
    )
    assert rules.ProposalFact.model_validate(fact.model_dump()).value == 2


def test_live_import_uses_lapc_rules_types() -> None:
    rules = pytest.importorskip("lapc_rules.findings")
    assert models.ProposalFact is rules.ProposalFact and models.SheetRef is rules.SheetRef
    assert models.ExtractedFact is rules.ProposalFact
    assert models.FACT_SPECS is rules.FACT_SPECS
