"""Selecting the corrections "commonly cited for projects like this".

:func:`commonly_cited` is deterministic and reads only the curated table. :func:`model_predictions`
adds rows from a saved training model (``LAPC_CORRECTIONS_MODEL``) and :func:`merge` combines the
two. None of these produce findings: a correction is shown as context, never as a pass/fail.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .models import FREQUENCY_RANK, Correction, CorrectionTable, TriggerFlags
from .table import default_table


def eligible(flags: TriggerFlags, table: CorrectionTable | None = None) -> list[Correction]:
    """Return every row eligible for ``flags`` in table order (no ordering, no limit).

    A row is dropped when its ``project_types`` exclude the project type. An ``always`` row (or a
    row with an empty ``triggered_by``) is otherwise always eligible; a row with other triggers is
    eligible when any of its trigger flags is on (:meth:`TriggerFlags.active_triggers`).
    """
    table = table if table is not None else default_table()
    active = flags.active_triggers()
    return [
        row
        for row in table.corrections
        if row.applies_to(flags.project_type) and row.is_triggered(active)
    ]


def sort_key(flags: TriggerFlags) -> Callable[[Correction], tuple[int, int, str]]:
    """Return the deterministic ordering key of contract section 5 for ``flags``.

    Frequency rank (``very_common`` first), then rows whose topic matches a failed / needs_info
    finding category before the others, then ``correction_id``.
    """
    topics = flags.topics_at_issue()

    def key(row: Correction) -> tuple[int, int, str]:
        return (
            FREQUENCY_RANK[row.frequency],
            0 if row.topic in topics else 1,
            row.correction_id,
        )

    return key


def commonly_cited(
    flags: TriggerFlags, table: CorrectionTable | None = None, *, limit: int = 12
) -> list[Correction]:
    """Return at most ``limit`` curated corrections commonly cited for projects like ``flags``.

    Deterministic: the same flags and table always give the same list, in the order of
    :func:`sort_key`.
    """
    if limit < 0:
        raise ValueError("limit must be >= 0")
    rows = sorted(eligible(flags, table), key=sort_key(flags))
    return rows[:limit]


def model_predictions(
    flags: TriggerFlags,
    model_path: str | Path,
    table: CorrectionTable | None = None,
    *,
    limit: int = 12,
    min_probability: float = 0.0,
) -> list[Correction]:
    """Return corrections predicted by the saved model at ``model_path`` with ``source="model"``.

    The model only ranks ``correction_id``s; the text and citation always come from the curated
    table, so a prediction for an id missing from the table is dropped (the model never invents a
    correction). Rows keep the project-type filter of the table. The probability is recorded in
    ``notes`` as ``"model probability 0.42"``. Rows are ordered by probability (descending), then
    id; at most ``limit`` are returned.
    """
    from .training.fit import load_model  # local import: training is optional at runtime

    table = table if table is not None else default_table()
    model = load_model(model_path)
    scored: list[tuple[float, Correction]] = []
    for correction_id, probability in model.predict(flags):
        if probability < min_probability:
            continue
        row = table.get(correction_id)
        if row is None or not row.applies_to(flags.project_type):
            continue
        scored.append(
            (
                probability,
                row.model_copy(
                    update={"source": "model", "notes": f"model probability {probability:.2f}"}
                ),
            )
        )
    scored.sort(key=lambda item: (-item[0], item[1].correction_id))
    return [row for _, row in scored[:limit]]


def merge(curated: list[Correction], model: list[Correction], limit: int = 12) -> list[Correction]:
    """Combine curated and model rows, de-duplicated by ``correction_id``, curated first.

    A curated row wins over a model row with the same id (the model only confirms what the table
    already says). At most ``limit`` rows are returned.
    """
    seen: set[str] = set()
    merged: list[Correction] = []
    for row in (*curated, *model):
        if row.correction_id in seen:
            continue
        seen.add(row.correction_id)
        merged.append(row)
    return merged[:limit]
