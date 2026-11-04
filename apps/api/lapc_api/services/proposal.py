"""Turn extracted facts into the ``lapc_rules.Proposal`` the checks read.

``lapc_api`` never relies on class identity between ``lapc_extract.ExtractedFact`` and
``lapc_rules.ProposalFact``: every fact is rebuilt with ``ProposalFact.model_validate(dump)``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from lapc_rules import FACT_SPECS, ProjectType, Proposal, ProposalFact


def rebuild_fact(fact: Any) -> ProposalFact:
    """A ``lapc_rules.ProposalFact`` from any pydantic model (or dict) with the same fields."""
    if isinstance(fact, ProposalFact):
        return fact
    payload = fact if isinstance(fact, dict) else fact.model_dump()
    return ProposalFact.model_validate(payload)


def proposal_from_extraction(
    facts: Iterable[Any], *, project_type: ProjectType | None = None
) -> Proposal:
    """``Proposal(source="extraction")`` keyed by fact key (later duplicates win)."""
    rebuilt = {fact.key: fact for fact in (rebuild_fact(f) for f in facts)}
    return Proposal(project_type=project_type, source="extraction", facts=rebuilt)


def ok_value(proposal: Proposal | None, key: str) -> Any:
    """The value of an ``ok`` fact (``None`` when missing or ``needs_info``)."""
    if proposal is None:
        return None
    fact = proposal.facts.get(key)
    if fact is None or fact.status != "ok":
        return None
    return fact.value


def fact_label(key: str) -> str:
    """The shared label for ``key`` (the key itself for unknown keys)."""
    spec = FACT_SPECS.get(key)
    return spec.label if spec else key
