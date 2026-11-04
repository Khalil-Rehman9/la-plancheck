"""Training scaffold for the commonly-cited corrections model.

Pipeline (``python -m lapc_corrections.training <stage>``): ``ingest`` letters (``.txt`` /
``.pdf``) -> ``normalise`` into anonymised numbered items -> ``label`` each item with a topic and
the curated ``correction_id`` -> ``fit`` a :class:`FrequencyModel` (or :class:`SklearnModel` when
scikit-learn is importable) -> ``evaluate`` precision@k on a held-out split.

The repo ships only three clearly synthetic letters; real letters live in the gitignored
``data/work/`` directory and are sourced by the developer (see ``data/README.md``).
"""

from __future__ import annotations

from .common import (
    DEFAULT_WORK_DIR,
    CitedSection,
    Item,
    LabelledItem,
    RawLetter,
    read_jsonl,
    write_jsonl,
)
from .evaluate import evaluate_model, evaluate_split, precision_at_k, recall_at_k
from .fit import (
    FrequencyModel,
    SklearnModel,
    SklearnUnavailable,
    examples_from_items,
    features_for_flags,
    features_for_letter,
    fit_model,
    load_model,
    new_model,
    sklearn_available,
    split_letters,
)
from .ingest import ingest_dir, ingest_file
from .label import label_item, label_items, match_corrections, topic_from_keywords
from .normalise import (
    anonymise,
    extract_sections,
    guess_project_type,
    normalise_letter,
    normalise_letters,
    split_items,
)

__all__ = [
    "DEFAULT_WORK_DIR",
    "CitedSection",
    "FrequencyModel",
    "Item",
    "LabelledItem",
    "RawLetter",
    "SklearnModel",
    "SklearnUnavailable",
    "anonymise",
    "evaluate_model",
    "evaluate_split",
    "examples_from_items",
    "extract_sections",
    "features_for_flags",
    "features_for_letter",
    "fit_model",
    "guess_project_type",
    "ingest_dir",
    "ingest_file",
    "label_item",
    "label_items",
    "load_model",
    "match_corrections",
    "new_model",
    "normalise_letter",
    "normalise_letters",
    "precision_at_k",
    "read_jsonl",
    "recall_at_k",
    "sklearn_available",
    "split_items",
    "split_letters",
    "topic_from_keywords",
    "write_jsonl",
]
