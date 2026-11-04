"""Stage 1: read correction letters (``.txt`` / ``.pdf``) into ``raw.jsonl``.

PDF text is extracted with ``pypdf``. Scanned letters without a text layer yield an empty text and
are reported; OCR is deliberately out of scope here (run it before ingest).
"""

from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

from .common import RawLetter

SUPPORTED_SUFFIXES: tuple[str, ...] = (".txt", ".pdf")

_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")


def letter_id_for(path: Path) -> str:
    """Derive a stable ``letter_id`` from the file stem (``SYNTHETIC-001.txt`` -> ``SYNTHETIC-001``)."""
    return _ID_RE.sub("-", path.stem).strip("-") or "letter"


def read_pdf_text(path: Path) -> tuple[str, int]:
    """Return ``(text, page_count)`` for a PDF using pypdf (pages joined by form feeds)."""
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\f".join(pages), len(pages)


def ingest_file(path: str | Path) -> RawLetter:
    """Ingest one ``.txt`` or ``.pdf`` letter; raises ``ValueError`` for other suffixes."""
    file = Path(path)
    suffix = file.suffix.lower()
    if suffix == ".txt":
        return RawLetter(
            letter_id=letter_id_for(file),
            source_file=file.name,
            kind="txt",
            n_pages=1,
            text=file.read_text(encoding="utf-8"),
        )
    if suffix == ".pdf":
        text, n_pages = read_pdf_text(file)
        return RawLetter(
            letter_id=letter_id_for(file),
            source_file=file.name,
            kind="pdf",
            n_pages=n_pages,
            text=text,
        )
    raise ValueError(f"unsupported letter file {file.name}; expected one of {SUPPORTED_SUFFIXES}")


def ingest_dir(directory: str | Path) -> list[RawLetter]:
    """Ingest every supported letter in ``directory`` (sorted by name; other files ignored).

    Raises ``FileNotFoundError`` when the directory does not exist and ``ValueError`` when it
    holds no supported letters.
    """
    base = Path(directory)
    if not base.is_dir():
        raise FileNotFoundError(f"letters directory {base} does not exist")
    files = sorted(p for p in base.iterdir() if p.suffix.lower() in SUPPORTED_SUFFIXES)
    if not files:
        raise ValueError(f"no .txt / .pdf letters found in {base}")
    letters = [ingest_file(file) for file in files]
    seen: set[str] = set()
    for letter in letters:
        if letter.letter_id in seen:
            raise ValueError(f"duplicate letter_id {letter.letter_id!r} (same stem, two suffixes?)")
        seen.add(letter.letter_id)
    return letters
