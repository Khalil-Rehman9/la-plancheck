"""Records and JSONL helpers shared by the training stages.

Stages hand each other JSONL files under a ``--work`` directory (default
``packages/corrections/lapc_corrections/data/work/``, gitignored). Each stage has a pure function
that takes and returns records so tests can drive the pipeline without the CLI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

#: Default work directory (package ``.gitignore`` excludes it).
DEFAULT_WORK_DIR = Path(__file__).resolve().parents[1] / "data" / "work"

RAW_FILE = "raw.jsonl"
ITEMS_FILE = "items.jsonl"
LABELLED_FILE = "labelled.jsonl"
MODEL_FILE = "model.json"

LabelMethod = Literal["section", "keyword", "none"]


class RawLetter(BaseModel):
    """One ingested correction letter (text only; the source file stays outside git)."""

    letter_id: str
    source_file: str
    kind: Literal["txt", "pdf"]
    n_pages: int = 1
    text: str


class CitedSection(BaseModel):
    """A code section cited inside a correction item."""

    code: Literal["LAMC", "Gov. Code"]
    section: str


class Item(BaseModel):
    """One numbered correction item after normalisation (anonymised, with its cited sections)."""

    letter_id: str
    item_no: int
    text: str
    sections: list[CitedSection] = Field(default_factory=list)
    project_type: str | None = None


class LabelledItem(Item):
    """An item with its topic and the curated ``correction_id``s it maps to."""

    topic: str
    correction_ids: list[str] = Field(default_factory=list)
    needs_review: bool = False
    label_method: LabelMethod = "none"


def write_jsonl(path: str | Path, records: list[BaseModel]) -> Path:
    """Write ``records`` as one JSON object per line (creates parent directories)."""
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return file


def read_jsonl(path: str | Path, model: type[BaseModel]) -> list[Any]:
    """Read a JSONL file into ``model`` instances (blank lines ignored)."""
    file = Path(path)
    records: list[Any] = []
    with file.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                records.append(model.model_validate_json(line))
    return records
