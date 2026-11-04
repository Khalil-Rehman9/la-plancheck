"""S3 storage via boto3 (the client is injectable; tests use ``botocore.stub.Stubber``).

Never exercised against a live bucket in the build environment (no AWS access); the developer
command is ``LAPC_STORAGE=s3 LAPC_S3_BUCKET=... python -m lapc_api.plancheck <set.pdf> --address ...``.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

from .base import StorageKeyError, validate_key


class S3Storage:
    """Objects under ``s3://{bucket}/{prefix}{key}``."""

    name = "s3"

    def __init__(
        self,
        bucket: str,
        prefix: str = "plancheck/",
        region: str = "us-west-2",
        endpoint_url: str | None = None,
        client: Any | None = None,
        cache_dir: str | Path | None = None,
    ) -> None:
        if not bucket:
            raise ValueError("S3Storage needs a bucket name (LAPC_S3_BUCKET)")
        self.bucket = bucket
        self.prefix = prefix.lstrip("/") if prefix else ""
        if self.prefix and not self.prefix.endswith("/"):
            self.prefix += "/"
        self.client = (
            client
            if client is not None
            else boto3.client("s3", region_name=region, endpoint_url=endpoint_url)
        )
        self.cache_dir = (
            Path(cache_dir) if cache_dir else Path(tempfile.gettempdir()) / "lapc-s3-cache"
        )

    def __repr__(self) -> str:
        return f"S3Storage(s3://{self.bucket}/{self.prefix})"

    def object_key(self, key: str) -> str:
        """The full object key for ``key``."""
        return self.prefix + validate_key(key)

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        """``PutObject``."""
        self.client.put_object(
            Bucket=self.bucket, Key=self.object_key(key), Body=data, ContentType=content_type
        )

    def put_file(self, key: str, path: Path, content_type: str) -> None:
        """``PutObject`` with the file's bytes."""
        self.put_bytes(key, Path(path).read_bytes(), content_type)

    def get_bytes(self, key: str) -> bytes:
        """``GetObject``; :class:`StorageKeyError` on ``NoSuchKey``/404."""
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self.object_key(key))
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404", "NotFound"}:
                raise StorageKeyError(key) from exc
            raise
        return response["Body"].read()

    def exists(self, key: str) -> bool:
        """``HeadObject`` success."""
        try:
            self.client.head_object(Bucket=self.bucket, Key=self.object_key(key))
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return True

    def delete_prefix(self, prefix: str) -> int:
        """List and delete every object under ``prefix``; returns the count."""
        full = self.prefix + (validate_key(prefix) if prefix else "")
        removed = 0
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": full}
            if token:
                kwargs["ContinuationToken"] = token
            page = self.client.list_objects_v2(**kwargs)
            objects = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if objects:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects})
                removed += len(objects)
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")
        return removed

    def local_path(self, key: str) -> Path:
        """Download to the cache dir (named by a hash of the key) and return that file."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(key).suffix
        target = self.cache_dir / (hashlib.sha256(key.encode()).hexdigest()[:32] + suffix)
        if not target.is_file():
            data = self.get_bytes(key)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
        return target
