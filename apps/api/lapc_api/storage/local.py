"""Filesystem storage: keys map to ``root / key``; writes are atomic (temp file + ``os.replace``)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .base import StorageKeyError, validate_key


class LocalStorage:
    """Store objects under a root directory (``LAPC_STORAGE_DIR``)."""

    name = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def __repr__(self) -> str:
        return f"LocalStorage({str(self.root)!r})"

    def _path(self, key: str) -> Path:
        return self.root / validate_key(key)

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        """Write ``data`` atomically (``content_type`` is not stored on disk)."""
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def put_file(self, key: str, path: Path, content_type: str) -> None:
        """Copy the file at ``path`` under ``key`` (atomic)."""
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=target.parent)
        os.close(fd)
        try:
            shutil.copyfile(path, tmp_name)
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def get_bytes(self, key: str) -> bytes:
        """Read the object; :class:`StorageKeyError` when missing."""
        target = self._path(key)
        if not target.is_file():
            raise StorageKeyError(key)
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        """Whether the file exists."""
        return self._path(key).is_file()

    def delete_prefix(self, prefix: str) -> int:
        """Remove every file under ``prefix`` (a directory or a filename prefix)."""
        base = self._path(prefix.rstrip("/")) if prefix else self.root
        removed = 0
        if base.is_dir():
            for path in base.rglob("*"):
                if path.is_file():
                    path.unlink()
                    removed += 1
            if base != self.root:
                shutil.rmtree(base, ignore_errors=True)
            return removed
        parent = base.parent
        if parent.is_dir():
            for path in parent.glob(base.name + "*"):
                if path.is_file():
                    path.unlink()
                    removed += 1
        return removed

    def local_path(self, key: str) -> Path:
        """The file itself."""
        target = self._path(key)
        if not target.is_file():
            raise StorageKeyError(key)
        return target
