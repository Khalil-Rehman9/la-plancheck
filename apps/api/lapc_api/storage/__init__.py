"""Storage backends for uploads and job artefacts: local filesystem or S3 (section 6.6)."""

from __future__ import annotations

from ..settings import Settings
from .base import (
    StorageBackend,
    StorageKeyError,
    report_json_key,
    report_pdf_key,
    sheet_key,
    source_key,
    validate_key,
)
from .local import LocalStorage
from .s3 import S3Storage


def get_storage(settings: Settings) -> StorageBackend:
    """The backend for ``settings.storage`` (``local`` or ``s3``)."""
    if settings.storage == "s3":
        if not settings.s3_bucket:
            raise ValueError("LAPC_STORAGE=s3 requires LAPC_S3_BUCKET")
        return S3Storage(
            bucket=settings.s3_bucket,
            prefix=settings.s3_prefix,
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
        )
    return LocalStorage(settings.storage_dir)


__all__ = [
    "LocalStorage",
    "S3Storage",
    "StorageBackend",
    "StorageKeyError",
    "get_storage",
    "report_json_key",
    "report_pdf_key",
    "sheet_key",
    "source_key",
    "validate_key",
]
