"""The sheet-understanding backend protocol.

A backend looks at one sheet (its parsed text plus a PNG raster) and proposes a classification
and fact candidates with confidences. It **never** decides pass/fail: candidates flow through the
thresholds in :mod:`lapc_extract.facts` and the deterministic checks in ``lapc_rules`` decide.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import Sheet, SheetClassification, VisionFactCandidate


@runtime_checkable
class SheetUnderstanding(Protocol):
    """Protocol every backend implements (``DeterministicBackend``, ``ClaudeVisionBackend``)."""

    name: str
    model: str | None

    def classify(self, sheet: Sheet, png: bytes) -> SheetClassification:
        """Kind, confidence, title and sheet number for ``sheet``."""
        ...

    def read_facts(self, sheet: Sheet, png: bytes, wanted: list[str]) -> list[VisionFactCandidate]:
        """Fact candidates for the ``wanted`` keys that can be read from ``sheet``."""
        ...

    def usage(self) -> dict[str, int | float]:
        """``input_tokens``, ``output_tokens``, ``calls``, ``cost_usd`` (all 0 when deterministic)."""
        ...


__all__ = ["SheetUnderstanding"]
