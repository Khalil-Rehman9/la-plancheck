"""``lapc_extract.models`` re-exports the ``lapc_rules.findings`` types without copies."""

from __future__ import annotations

from pathlib import Path

import lapc_rules.findings as rules

import lapc_extract.models as models


def test_live_import_uses_lapc_rules_types() -> None:
    assert models.ProposalFact is rules.ProposalFact and models.SheetRef is rules.SheetRef
    assert models.ExtractedFact is rules.ProposalFact
    assert models.FACT_SPECS is rules.FACT_SPECS
    assert models.FACT_KEYS is rules.FACT_KEYS
    assert models.FactSpec is rules.FactSpec


def test_no_fallback_copy_remains() -> None:
    source = Path(models.__file__).read_text()
    assert "TEMPORARY fallback" not in source
    assert "except ImportError" not in source
