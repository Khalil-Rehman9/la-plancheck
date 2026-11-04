"""``python -m lapc_api.plancheck``: inline pipeline without HTTP."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from lapc_api_testhelpers import GETTY_HOUSE, REPO_ROOT

from lapc_api.plancheck import main, run


def _env(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "LAPC_DATA_MODE": "fixtures",
            "LAPC_GEOCODER": "fixture",
            "LAPC_APP_DB": "sqlite",
            "LAPC_APP_SQLITE_PATH": str(tmp_path / "app.sqlite3"),
            "LAPC_STORAGE_DIR": str(tmp_path / "uploads"),
            "LAPC_JOBS_MODE": "celery",  # the CLI always runs inline, whatever the API mode
            "LAPC_VISION_BACKEND": "deterministic",
        }
    )
    return env


def test_cli_subprocess_writes_report(tmp_path: Path, synth_dir: Path) -> None:
    out = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "lapc_api.plancheck",
            str(synth_dir / "single_family_01.pdf"),
            "--address",
            GETTY_HOUSE,
            "--project-type",
            "single_family",
            "--no-summary",
            "--out",
            str(out),
            "--compact",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=_env(tmp_path),
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    status = json.loads(proc.stdout)
    assert status["status"] == "done" and status["progress"]["pct"] == 100
    assert status["report"]["summary"] is None
    report = json.loads(out.read_text())
    assert report["job_id"] == status["job_id"] and len(report["findings"]) >= 5
    assert (tmp_path / "uploads" / "jobs" / status["job_id"] / "report.pdf").is_file()


def test_cli_in_process_failure_and_bad_file(
    tmp_path: Path,
    synth_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for key, value in _env(tmp_path).items():
        monkeypatch.setenv(key, value)
    code, status = run(
        [str(synth_dir / "duplex_01.pdf"), "--address", "1 Nowhere St, Los Angeles, CA"]
    )
    assert code == 2 and status is not None and status.status == "failed"
    assert status.error is not None and status.error.code == "geocode_failed"
    assert "geocode_failed" in capsys.readouterr().err

    assert main([str(tmp_path / "missing.pdf"), "--apn", "5503016001"]) == 2
    bad = tmp_path / "notes.txt"
    bad.write_text("hello")
    assert main([str(bad), "--apn", "5503016001"]) == 2
    assert "unsupported_file_type" in capsys.readouterr().err


def test_cli_apn_and_dxf(
    tmp_path: Path,
    synth_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for key, value in _env(tmp_path).items():
        monkeypatch.setenv(key, value)
    code, status = run(
        [
            str(synth_dir / "single_family_01.dxf"),
            "--apn",
            "5503-016-001",
            "--no-summary",
            "--compact",
        ]
    )
    assert code == 0 and status is not None and status.status == "done"
    assert status.report is not None and status.report.source.format == "dxf"
    assert (
        status.report.input.apn == "5503-016-001"
        and status.report.feasibility.parcel.apn == "5503-016-001"
    )
    assert json.loads(capsys.readouterr().out)["status"] == "done"
