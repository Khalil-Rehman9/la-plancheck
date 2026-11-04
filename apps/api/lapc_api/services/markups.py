"""Sheet markups: where on the drawings each finding and fact was read (section 6.2).

Deterministic two-step rule, ids ``m-001...`` in this order:

1. For every finding with ``status != not_applicable``, in finding order: one ``bbox`` markup per
   source **with a bbox** of the finding's **primary fact** (``fact_keys[0]``, the yard-resolved
   first entry of ``CHECK_FACT_KEYS``) that exists in the proposal (``ok`` or ``needs_info``),
   skipping the ``raw_text == "property line"`` source. Coloured by status, labelled
   ``"<fact label> <value or 'not read'> <unit> - <message up to the first '. '> (<citation>)"``
   truncated to 120 characters.
2. Then, for every ``ok`` fact in facts order and each bbox source: the ``"property line"`` source
   becomes one closed ``polyline`` markup; every other source whose ``(page_index, bbox)`` was not
   drawn yet becomes a ``bbox`` *fact* markup labelled ``"<fact label>: <raw_text>"``.

``not_applicable`` findings get no markup; ``needs_info`` facts without a finding get none either.
Coordinates stay in the sheet's coordinate space. The sample fixture's 12 markups are the oracle.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from lapc_rules import Finding, ProposalFact, SheetRef

from ..schemas import Markup, SheetInfo

COLOR_BY_STATUS: dict[str, str] = {
    "fail": "#dc2626",
    "pass": "#16a34a",
    "needs_info": "#d97706",
}
FACT_COLOR = "#2563eb"
PROPERTY_LINE_TEXT = "property line"
PROPERTY_LINE_LABEL = "Property line (site plan)"
MAX_LABEL = 120


def format_value(value: Any) -> str:
    """``39005.0 -> "39,005"``, ``4.5 -> "4.5"``, ``2 -> "2"``, ``None -> "not read"``."""
    if value is None:
        return "not read"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, dict):
        return ", ".join(f"{k} {format_value(v)}" for k, v in value.items())
    return str(value)


def message_head(message: str) -> str:
    """The message up to the first ``". "`` without the trailing period."""
    head = message.split(". ", 1)[0]
    return head.rstrip(".").strip()


def truncate(text: str, limit: int = MAX_LABEL) -> str:
    """Hard-truncate ``text`` to ``limit`` characters."""
    return text if len(text) <= limit else text[:limit]


def finding_label(fact: ProposalFact, finding: Finding) -> str:
    """The finding markup label of step 1."""
    parts = [fact.label, format_value(fact.value)]
    if fact.unit:
        parts.append(fact.unit)
    return truncate(
        f"{' '.join(parts)} - {message_head(finding.message)} ({finding.citation.short()})"
    )


def fact_label(fact: ProposalFact, source: SheetRef) -> str:
    """The fact markup label of step 2."""
    return truncate(f"{fact.label}: {source.raw_text or ''}".rstrip(": ").rstrip())


def _coord_space(source: SheetRef, sheets_by_page: dict[int, SheetInfo]) -> str:
    sheet = sheets_by_page.get(source.page_index)
    return sheet.coord_space if sheet is not None else source.coord_space


def _bbox_key(source: SheetRef) -> tuple[int, tuple[float, ...]]:
    assert source.bbox is not None
    return (source.page_index, tuple(float(v) for v in source.bbox))


def _polyline_coords(bbox: Sequence[float]) -> list[list[float]]:
    x0, y0, x1, y1 = (float(v) for v in bbox)
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def build_markups(
    facts: Iterable[ProposalFact], findings: Iterable[Finding], sheets: Iterable[SheetInfo]
) -> list[Markup]:
    """Markups for ``facts`` and ``findings`` per the two-step rule of the module docstring."""
    fact_list = list(facts)
    facts_by_key = {fact.key: fact for fact in fact_list}
    sheets_by_page = {sheet.page_index: sheet for sheet in sheets}
    drawn: set[tuple[int, tuple[float, ...]]] = set()
    markups: list[Markup] = []

    def next_id() -> str:
        return f"m-{len(markups) + 1:03d}"

    for finding in findings:
        if finding.status == "not_applicable" or not finding.fact_keys:
            continue
        primary = finding.fact_keys[0]
        fact = facts_by_key.get(primary)
        if fact is None:
            continue
        for source in fact.sources:
            if source.bbox is None or source.raw_text == PROPERTY_LINE_TEXT:
                continue
            drawn.add(_bbox_key(source))
            markups.append(
                Markup(
                    id=next_id(),
                    page_index=source.page_index,
                    kind="bbox",
                    coords=[float(v) for v in source.bbox],
                    coord_space=_coord_space(source, sheets_by_page),  # type: ignore[arg-type]
                    color=COLOR_BY_STATUS[finding.status],
                    label=finding_label(fact, finding),
                    finding_id=finding.finding_id,
                    fact_key=primary,
                    status=finding.status,
                )
            )

    for fact in fact_list:
        if fact.status != "ok":
            continue
        for source in fact.sources:
            if source.bbox is None:
                continue
            key = _bbox_key(source)
            if source.raw_text == PROPERTY_LINE_TEXT:
                drawn.add(key)
                markups.append(
                    Markup(
                        id=next_id(),
                        page_index=source.page_index,
                        kind="polyline",
                        coords=_polyline_coords(source.bbox),
                        coord_space=_coord_space(source, sheets_by_page),  # type: ignore[arg-type]
                        color=FACT_COLOR,
                        label=PROPERTY_LINE_LABEL,
                        finding_id=None,
                        fact_key=fact.key,
                        status="fact",
                    )
                )
                continue
            if key in drawn:
                continue
            drawn.add(key)
            markups.append(
                Markup(
                    id=next_id(),
                    page_index=source.page_index,
                    kind="bbox",
                    coords=[float(v) for v in source.bbox],
                    coord_space=_coord_space(source, sheets_by_page),  # type: ignore[arg-type]
                    color=FACT_COLOR,
                    label=fact_label(fact, source),
                    finding_id=None,
                    fact_key=fact.key,
                    status="fact",
                )
            )
    return markups
