"""Loading and validating the curated corrections table (YAML)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError

from .models import TOPICS, Correction, CorrectionTable

#: The curated table shipped with the package.
DEFAULT_TABLE_PATH = Path(__file__).resolve().parent / "data" / "corrections.yaml"

#: Code families a correction may cite. Building codes (CBC/CRC/IBC/IRC/ICC, Title 24) are
#: copyrighted and out of scope; Phase 2 is zoning only.
ALLOWED_CITATION_CODES: frozenset[str] = frozenset({"LAMC", "Gov. Code"})

#: Words that must never appear in a correction text: a pre-check never approves.
FORBIDDEN_TEXT_WORDS: tuple[str, ...] = ("approved", "approval", "compliant", "compliance")

#: Building-code tokens that must never appear anywhere in the table.
BUILDING_CODE_TOKENS: tuple[str, ...] = ("CBC", "CRC", "IRC", "IBC", "ICC", "Title 24")

_FORBIDDEN_WORD_RE = re.compile(r"\b(" + "|".join(FORBIDDEN_TEXT_WORDS) + r")\b", re.IGNORECASE)
_BUILDING_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(t) for t in BUILDING_CODE_TOKENS) + r")(?![A-Za-z])"
)
#: IRC-style section numbers such as ``R302.1`` (never zone names such as ``R3``).
_IRC_SECTION_RE = re.compile(r"\bR\d{3}(?:\.\d+)+")


class CorrectionTableError(ValueError):
    """Raised when the corrections table fails schema or content validation."""


def _row_texts(row: Correction) -> list[str]:
    return [
        row.text,
        row.citation.title,
        row.citation.section,
        row.notes or "",
    ]


def validate_table(table: CorrectionTable) -> None:
    """Content validation beyond the schema (raises :class:`CorrectionTableError`).

    Checks: every row cites LAMC or Gov. Code; no building-code token anywhere; no
    approved/approval/compliant/compliance in any ``text``; curated rows are curated and
    ``needs_verification`` unless ``notes`` records the verification; every topic has a row.
    """
    problems: list[str] = []
    for row in table.corrections:
        rid = row.correction_id
        if row.citation.code not in ALLOWED_CITATION_CODES:
            problems.append(f"{rid}: citation code {row.citation.code!r} is not LAMC / Gov. Code")
        if _FORBIDDEN_WORD_RE.search(row.text):
            problems.append(f"{rid}: text uses a forbidden word ({FORBIDDEN_TEXT_WORDS})")
        joined = " ".join(_row_texts(row))
        if _BUILDING_TOKEN_RE.search(joined) or _IRC_SECTION_RE.search(joined):
            problems.append(f"{rid}: building-code token in text/citation/notes")
        if row.source != "curated":
            problems.append(f"{rid}: table rows must have source 'curated', not {row.source!r}")
        if row.review_status == "verified" and not row.notes:
            problems.append(f"{rid}: a verified row must record the verification in notes")
    missing = sorted(set(TOPICS) - {row.topic for row in table.corrections})
    if missing:
        problems.append(f"topics without a row: {missing}")
    if problems:
        raise CorrectionTableError(
            f"corrections table {table.table_id!r} is invalid:\n- " + "\n- ".join(problems)
        )


def load_table(path: str | Path | None = None) -> CorrectionTable:
    """Load and validate the corrections table at ``path`` (default: the shipped table).

    Raises :class:`CorrectionTableError` when the file is unreadable, malformed, fails the schema
    (unknown field, unknown trigger name, duplicate id) or the content rules of
    :func:`validate_table`.
    """
    file = Path(path) if path is not None else DEFAULT_TABLE_PATH
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CorrectionTableError(f"cannot read corrections table {file}: {exc}") from exc
    if not isinstance(data, dict):
        raise CorrectionTableError(f"corrections table {file} must be a YAML mapping")
    try:
        table = CorrectionTable.model_validate(data)
    except ValidationError as exc:
        raise CorrectionTableError(f"corrections table {file} failed validation:\n{exc}") from exc
    validate_table(table)
    return table


@lru_cache(maxsize=1)
def default_table() -> CorrectionTable:
    """Return the shipped table, loaded once per process."""
    return load_table(DEFAULT_TABLE_PATH)


def clear_cache() -> None:
    """Forget the cached default table (tests that rewrite the data file)."""
    default_table.cache_clear()
