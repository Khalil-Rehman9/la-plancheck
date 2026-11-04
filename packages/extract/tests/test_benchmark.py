"""Benchmark harness on a freshly generated corpus with the deterministic backend."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from lapc_extract.benchmark import PRF, BenchmarkResult, main, run, values_match, write_report


@pytest.fixture(scope="module")
def result(synthetic_corpus: Path) -> BenchmarkResult:
    return run(synthetic_corpus, "deterministic", command="pytest benchmark")


def test_targets_on_unperturbed_sets(result: BenchmarkResult) -> None:
    u = result.unperturbed
    assert u.sets == 8  # 4 types x (pdf + dxf)
    assert u.overall.recall is not None and u.overall.recall >= 0.9
    assert u.findings_accuracy is not None and u.findings_accuracy >= 0.9
    assert u.sheet_accuracy is not None and u.sheet_accuracy >= 0.9
    assert u.needs_info_rate is not None and u.needs_info_rate <= 0.1


def test_precision_overall_and_illegible_facts_are_needs_info(result: BenchmarkResult) -> None:
    a = result.all
    assert a.sets == 16
    assert a.overall.precision is not None and a.overall.precision >= 0.95
    assert a.illegible_total > 0 and a.illegible_needs_info_rate == 1.0
    perturbed = [s for s in result.sets if s.perturbations]
    assert perturbed
    for s in perturbed:
        wrong = [f for f in s.facts if f.outcome == "fp"]
        assert wrong == [], (s.name, wrong)
        for key in s.illegible_facts:
            fn = next(f for f in s.facts if f.key == key)
            assert fn.outcome == "fn" and fn.status in {None, "needs_info"}


def test_per_fact_tables_and_calibration(result: BenchmarkResult) -> None:
    m = result.all
    assert set(m.per_fact) >= {
        "lot_area_sqft",
        "proposed_height_ft",
        "side_setback_ft",
        "adu_present",
        "proposed_units",
    }
    for prf in m.per_fact.values():
        assert isinstance(prf, PRF) and prf.tp + prf.fp + prf.fn > 0
    assert m.mean_confidence_tp is not None and 0.6 <= m.mean_confidence_tp <= 0.95
    assert m.mean_confidence_fp is None or m.mean_confidence_fp <= m.mean_confidence_tp
    assert set(m.findings_per_status) == {"pass", "fail", "needs_info", "not_applicable"}
    assert m.findings_total > 0 and m.sheets_total > 0


def test_report_files(result: BenchmarkResult, tmp_path: Path) -> None:
    md_path, json_path = write_report(result, tmp_path / "reports" / "r.md")
    text = md_path.read_text()
    for heading in (
        "## Unperturbed synthetic sets",
        "## All synthetic sets",
        "### Per-fact precision / recall / F1",
        "### Finding status precision / recall",
        "### Sheet classification",
        "### Needs-info rate and calibration",
        "## Per-set summary",
    ):
        assert heading in text
    assert (
        "pytest benchmark" in text and "| `lot_area_sqft` |" in text and "| **overall** |" in text
    )
    twin = json.loads(json_path.read_text())
    assert twin["command"] == "pytest benchmark" and twin["all"]["sets"] == 16
    BenchmarkResult.model_validate(twin)


def test_real_sets_directory_layout(synthetic_corpus: Path, tmp_path: Path) -> None:
    real = tmp_path / "real"
    folder = real / "ladbs-0001"
    folder.mkdir(parents=True)
    shutil.copy(synthetic_corpus / "duplex_01.pdf", folder / "set.pdf")
    truth = json.loads((synthetic_corpus / "duplex_01.truth.json").read_text())
    truth.pop("name")
    (folder / "truth.json").write_text(json.dumps(truth))
    (real / "notes.txt").write_text("ignored")
    res = run(synthetic_corpus, "deterministic", real_dir=real)
    assert res.real is not None and res.real.sets == 1
    assert res.sets[-1].name == "ladbs-0001" and res.sets[-1].format == "pdf"
    assert "## Real (anonymised) sets" in __import__(
        "lapc_extract.benchmark", fromlist=["render_markdown"]
    ).render_markdown(res)


def test_cli(synthetic_corpus: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "report.md"
    assert (
        main(["--sets", str(synthetic_corpus), "--backend", "deterministic", "--out", str(out)])
        == 0
    )
    printed = capsys.readouterr().out
    assert (
        "unperturbed fact recall" in printed and out.exists() and out.with_suffix(".json").exists()
    )
    assert f"--sets {synthetic_corpus}" in out.read_text()


@pytest.mark.parametrize(
    ("key", "truth", "extracted", "match"),
    [
        ("front_setback_ft", 20.0, 20.4, True),
        ("front_setback_ft", 20.0, 20.6, False),
        ("lot_area_sqft", 39005.0, 39300.0, True),
        ("lot_area_sqft", 39005.0, 39500.0, False),
        ("lot_coverage_pct", 10.6, 10.56, True),
        ("stories", 2, 2, True),
        ("stories", 2, 3, False),
        ("adu_present", False, False, True),
        ("adu_present", False, 0, False),
        ("height_datum", "grade", "grade", True),
        ("floor_area_by_level", {"1": 3900.0, "2": 2950.0}, {"1": 3900.0, "2": 2960.0}, True),
        ("floor_area_by_level", {"1": 3900.0}, {"1": 3900.0, "2": 2960.0}, False),
    ],
)
def test_values_match_tolerances(key: str, truth, extracted, match: bool) -> None:
    assert values_match(key, truth, extracted) is match
