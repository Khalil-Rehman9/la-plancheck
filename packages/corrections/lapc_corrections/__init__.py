"""lapc_corrections: corrections commonly cited by LADBS / City Planning for LA residential zoning.

A curated, cited table (``data/corrections.yaml``), the deterministic :func:`commonly_cited`
selector the API shows as "Commonly cited for projects like this", optional
:func:`model_predictions` from a saved training model, and the training scaffold
(:mod:`lapc_corrections.training`).

Nothing here is a finding: a correction is context, never a pass/fail, and the API never maps one
to a ``Finding``. Every curated row cites the LAMC or the Government Code and is
``review_status: needs_verification`` until a developer checks it against the published text.
Reports built on it are a pre-check, not an approval.
"""

from __future__ import annotations

from .models import (
    CATEGORY_TO_TOPIC,
    CATEGORY_TO_TRIGGER,
    FREQUENCY_RANK,
    PROJECT_TYPES,
    TOPICS,
    TRIGGER_NAMES,
    Correction,
    CorrectionTable,
    Frequency,
    Source,
    Topic,
    TriggerFlags,
)
from .predict import commonly_cited, eligible, merge, model_predictions
from .table import (
    DEFAULT_TABLE_PATH,
    CorrectionTableError,
    clear_cache,
    default_table,
    load_table,
    validate_table,
)

__version__ = "0.1.0"

__all__ = [
    "CATEGORY_TO_TOPIC",
    "CATEGORY_TO_TRIGGER",
    "DEFAULT_TABLE_PATH",
    "FREQUENCY_RANK",
    "PROJECT_TYPES",
    "TOPICS",
    "TRIGGER_NAMES",
    "Correction",
    "CorrectionTable",
    "CorrectionTableError",
    "Frequency",
    "Source",
    "Topic",
    "TriggerFlags",
    "__version__",
    "clear_cache",
    "commonly_cited",
    "default_table",
    "eligible",
    "load_table",
    "merge",
    "model_predictions",
    "validate_table",
]
