"""Storage protocol for uploads and job artefacts (``PHASE2_CONTRACTS.md`` section 6.6).

Keys: ``jobs/{job_id}/source.{pdf|dxf}``, ``jobs/{job_id}/sheets/{n}.png``,
``jobs/{job_id}/report.json``, ``jobs/{job_id}/report.pdf``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


class StorageKeyError(KeyError):
    """The key does not exist in the storage backend."""


@runtime_checkable
class StorageBackend(Protocol):
    """Byte storage addressed by ``/``-separated keys."""

    name: str

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        """Store ``data`` under ``key`` (overwriting)."""
        ...

    def put_file(self, key: str, path: Path, content_type: str) -> None:
        """Store the file at ``path`` under ``key``."""
        ...

    def get_bytes(self, key: str) -> bytes:
        """Return the bytes under ``key``; raises :class:`StorageKeyError` when missing."""
        ...

    def exists(self, key: str) -> bool:
        """Whether ``key`` is stored."""
        ...

    def delete_prefix(self, prefix: str) -> int:
        """Delete every key starting with ``prefix``; returns how many were removed."""
        ...

    def local_path(self, key: str) -> Path:
        """A local file holding the object (the file itself, or a downloaded cache copy)."""
        ...


def source_key(job_id: str, fmt: str) -> str:
    """Key of the uploaded drawing set."""
    return f"jobs/{job_id}/source.{fmt}"


def sheet_key(job_id: str, page_index: int, width: int | None = None) -> str:
    """Key of a sheet raster (``width`` selects a resized cache copy)."""
    if width is None:
        return f"jobs/{job_id}/sheets/{page_index}.png"
    return f"jobs/{job_id}/sheets/{page_index}.w{int(width)}.png"


def report_json_key(job_id: str) -> str:
    """Key of the report JSON."""
    return f"jobs/{job_id}/report.json"


def report_pdf_key(job_id: str) -> str:
    """Key of the printable report."""
    return f"jobs/{job_id}/report.pdf"


def validate_key(key: str) -> str:
    """Reject keys that could escape the storage root."""
    if not key or key.startswith("/") or ".." in key.split("/") or "\\" in key:
        raise ValueError(f"invalid storage key {key!r}")
    return key
