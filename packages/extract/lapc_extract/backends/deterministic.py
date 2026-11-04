"""The deterministic backend: text-layer heuristics only, no model, no network.

It wraps :func:`lapc_extract.classify.heuristic_classification` and the per-sheet text extractors
in :mod:`lapc_extract.facts`, returning ``[]`` for facts the text cannot answer. It is the default
when ``ANTHROPIC_API_KEY`` is unset and the per-sheet fallback of :class:`ClaudeVisionBackend`.
"""

from __future__ import annotations

from .. import classify as _classify
from .. import facts as _facts
from ..models import Sheet, SheetClassification, VisionFactCandidate


class DeterministicBackend:
    """Text heuristics behind the :class:`SheetUnderstanding` protocol."""

    name = "deterministic"
    model: str | None = None

    def classify(self, sheet: Sheet, png: bytes) -> SheetClassification:
        """Heuristic classification; the PNG is ignored."""
        result, _bbox = _classify.heuristic_classification(sheet)
        return result

    def read_facts(self, sheet: Sheet, png: bytes, wanted: list[str]) -> list[VisionFactCandidate]:
        """Candidates the text heuristics find on ``sheet`` for the ``wanted`` keys."""
        wanted_set = set(wanted)
        out: list[VisionFactCandidate] = []
        for cand in _facts.sheet_candidates(sheet):
            if cand.key not in wanted_set or cand.value is None:
                continue
            source = cand.sources[0] if cand.sources else None
            out.append(
                VisionFactCandidate(
                    key=cand.key,
                    value=cand.value,
                    unit=cand.unit,
                    confidence=cand.confidence,
                    bbox=source.bbox if source else None,
                    raw_text=source.raw_text if source else None,
                )
            )
        return out

    def usage(self) -> dict[str, int | float]:
        """No tokens, no calls, no cost."""
        return {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cost_usd": 0.0}


__all__ = ["DeterministicBackend"]
