"""LocalStorage (atomic writes) and S3Storage (botocore Stubber)."""

from __future__ import annotations

import io
import threading
from pathlib import Path

import boto3
import pytest
from botocore.stub import ANY, Stubber
from lapc_api_testhelpers import make_settings

from lapc_api.storage import (
    LocalStorage,
    S3Storage,
    StorageBackend,
    StorageKeyError,
    get_storage,
    report_json_key,
    report_pdf_key,
    sheet_key,
    source_key,
    validate_key,
)


def test_key_helpers() -> None:
    assert source_key("j", "pdf") == "jobs/j/source.pdf"
    assert sheet_key("j", 3) == "jobs/j/sheets/3.png"
    assert sheet_key("j", 3, 240) == "jobs/j/sheets/3.w240.png"
    assert report_json_key("j") == "jobs/j/report.json"
    assert report_pdf_key("j") == "jobs/j/report.pdf"
    for bad in ("", "/abs", "a/../b", "a\\b"):
        with pytest.raises(ValueError):
            validate_key(bad)


def test_local_put_get_exists_delete(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "root")
    assert isinstance(storage, StorageBackend) and storage.name == "local"
    assert not storage.exists("jobs/a/source.pdf")
    with pytest.raises(StorageKeyError):
        storage.get_bytes("jobs/a/source.pdf")
    storage.put_bytes("jobs/a/source.pdf", b"%PDF-1.4 x", "application/pdf")
    assert storage.exists("jobs/a/source.pdf")
    assert storage.get_bytes("jobs/a/source.pdf") == b"%PDF-1.4 x"
    assert (
        storage.local_path("jobs/a/source.pdf") == (tmp_path / "root/jobs/a/source.pdf").resolve()
    )
    storage.put_bytes("jobs/a/sheets/0.png", b"png", "image/png")
    storage.put_bytes("jobs/b/source.pdf", b"other", "application/pdf")
    assert storage.delete_prefix("jobs/a/") == 2
    assert not storage.exists("jobs/a/source.pdf") and storage.exists("jobs/b/source.pdf")
    assert storage.delete_prefix("jobs/nothing/") == 0


def test_local_put_file_and_overwrite(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    src = tmp_path / "in.dxf"
    src.write_bytes(b"  0\nSECTION")
    storage.put_file("jobs/a/source.dxf", src, "image/vnd.dxf")
    assert storage.get_bytes("jobs/a/source.dxf") == b"  0\nSECTION"
    storage.put_bytes("jobs/a/source.dxf", b"new", "image/vnd.dxf")
    assert storage.get_bytes("jobs/a/source.dxf") == b"new"
    assert not [p for p in (tmp_path / "jobs/a").iterdir() if p.name.startswith(".tmp-")]


def test_local_writes_are_atomic_under_concurrency(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    payloads = [bytes([i]) * 20000 for i in range(8)]

    def writer(data: bytes) -> None:
        for _ in range(5):
            storage.put_bytes("jobs/x/report.json", data, "application/json")

    threads = [threading.Thread(target=writer, args=(p,)) for p in payloads]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = storage.get_bytes("jobs/x/report.json")
    assert final in payloads  # never a torn mix of two writers


def test_local_rejects_escaping_keys(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    with pytest.raises(ValueError):
        storage.put_bytes("../evil", b"x", "text/plain")


def _stubbed() -> tuple[S3Storage, Stubber]:
    client = boto3.client("s3", region_name="us-west-2")
    stubber = Stubber(client)
    storage = S3Storage("bucket", prefix="plancheck/", client=client)
    return storage, stubber


def test_s3_put_get_exists_delete() -> None:
    storage, stubber = _stubbed()
    assert (
        storage.name == "s3"
        and storage.object_key("jobs/j/source.pdf") == "plancheck/jobs/j/source.pdf"
    )
    stubber.add_response(
        "put_object",
        {},
        {
            "Bucket": "bucket",
            "Key": "plancheck/jobs/j/source.pdf",
            "Body": b"%PDF-",
            "ContentType": "application/pdf",
        },
    )
    stubber.add_response(
        "get_object",
        {"Body": io.BytesIO(b"%PDF-")},
        {"Bucket": "bucket", "Key": "plancheck/jobs/j/source.pdf"},
    )
    stubber.add_response(
        "head_object", {}, {"Bucket": "bucket", "Key": "plancheck/jobs/j/source.pdf"}
    )
    stubber.add_client_error(
        "head_object",
        "404",
        "Not Found",
        404,
        expected_params={"Bucket": "bucket", "Key": "plancheck/jobs/j/missing"},
    )
    stubber.add_client_error(
        "get_object",
        "NoSuchKey",
        "gone",
        404,
        expected_params={"Bucket": "bucket", "Key": "plancheck/jobs/j/missing"},
    )
    stubber.add_response(
        "list_objects_v2",
        {
            "Contents": [
                {"Key": "plancheck/jobs/j/source.pdf"},
                {"Key": "plancheck/jobs/j/report.json"},
            ],
            "IsTruncated": False,
        },
        {"Bucket": "bucket", "Prefix": "plancheck/jobs/j/"},
    )
    stubber.add_response(
        "delete_objects",
        {},
        {
            "Bucket": "bucket",
            "Delete": {
                "Objects": [
                    {"Key": "plancheck/jobs/j/source.pdf"},
                    {"Key": "plancheck/jobs/j/report.json"},
                ]
            },
        },
    )
    with stubber:
        storage.put_bytes("jobs/j/source.pdf", b"%PDF-", "application/pdf")
        assert storage.get_bytes("jobs/j/source.pdf") == b"%PDF-"
        assert storage.exists("jobs/j/source.pdf") is True
        assert storage.exists("jobs/j/missing") is False
        with pytest.raises(StorageKeyError):
            storage.get_bytes("jobs/j/missing")
        assert storage.delete_prefix("jobs/j/") == 2
    stubber.assert_no_pending_responses()


def test_s3_put_file_and_local_path_cache(tmp_path: Path) -> None:
    client = boto3.client("s3", region_name="us-west-2")
    stubber = Stubber(client)
    storage = S3Storage("bucket", prefix="p", client=client, cache_dir=tmp_path / "cache")
    src = tmp_path / "set.pdf"
    src.write_bytes(b"%PDF-file")
    stubber.add_response(
        "put_object",
        {},
        {
            "Bucket": "bucket",
            "Key": "p/jobs/j/source.pdf",
            "Body": b"%PDF-file",
            "ContentType": ANY,
        },
    )
    stubber.add_response(
        "get_object",
        {"Body": io.BytesIO(b"%PDF-file")},
        {"Bucket": "bucket", "Key": "p/jobs/j/source.pdf"},
    )
    with stubber:
        storage.put_file("jobs/j/source.pdf", src, "application/pdf")
        first = storage.local_path("jobs/j/source.pdf")
        second = storage.local_path(
            "jobs/j/source.pdf"
        )  # served from the cache: no second GetObject
    assert first == second and first.read_bytes() == b"%PDF-file" and first.suffix == ".pdf"
    stubber.assert_no_pending_responses()


def test_s3_requires_bucket_and_get_storage_selects(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        S3Storage("")
    local = get_storage(make_settings(storage="local", storage_dir=tmp_path / "s"))
    assert isinstance(local, LocalStorage) and local.root == (tmp_path / "s").resolve()
    with pytest.raises(ValueError):
        get_storage(make_settings(storage="s3", s3_bucket=None))
    s3 = get_storage(
        make_settings(
            storage="s3", s3_bucket="b", s3_prefix="x", s3_endpoint_url="http://localhost:9"
        )
    )
    assert isinstance(s3, S3Storage) and s3.prefix == "x/"
