"""Synthetic corpus generator: all four types, sidecar schema, seed stability, DXF twins."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pymupdf
import pytest

from lapc_extract import ingest
from lapc_extract.models import FACT_KEYS
from lapc_extract.synth import DATUM_NOTE, PERTURBATIONS, PROJECT_TYPES, ft_in, generate, main, mm
from lapc_rules import SiteFacts, parse_zone_string


def test_all_types_generate_with_sidecars(synthetic_corpus: Path) -> None:
    for project_type in PROJECT_TYPES:
        for n in (1, 2):
            name = f"{project_type}_{n:02d}"
            assert (synthetic_corpus / f"{name}.pdf").exists()
            assert (synthetic_corpus / f"{name}.dxf").exists()
            assert (synthetic_corpus / f"{name}.truth.json").exists()


def test_sidecar_schema(synthetic_corpus: Path) -> None:
    for sidecar in sorted(synthetic_corpus.glob("*.truth.json")):
        truth = json.loads(sidecar.read_text())
        assert truth["synthetic"] is True
        assert truth["project_type"] in PROJECT_TYPES
        assert truth["address"] in {
            "605 S Irving Blvd, Los Angeles, CA 90005",
            "2607 Glendower Ave, Los Angeles, CA 90027",
            "2509 Ocean Front Walk, Los Angeles, CA 90291",
        }
        parse_zone_string(truth["zone_string"])
        SiteFacts(**truth["site"])  # every site key is a SiteFacts field
        assert truth["site"]["lot_area_sqft"] > 0
        assert [s["page_index"] for s in truth["sheets"]] == list(range(len(truth["sheets"])))
        assert 4 <= len(truth["sheets"]) <= 6
        assert truth["sheets"][0]["kind"] == "title" and truth["sheets"][1]["kind"] == "site_plan"
        assert set(truth["facts"]) <= set(FACT_KEYS)
        assert "adu_present" in truth["facts"]
        assert truth["facts"]["adu_present"] is (truth["project_type"] == "adu")
        assert truth["facts"]["height_datum"] == "grade"
        for finding in truth["expected_findings"]:
            assert finding["rule_id"] and finding["status"] in {
                "pass",
                "fail",
                "needs_info",
                "not_applicable",
            }
        rule_ids = [f["rule_id"] for f in truth["expected_findings"]]
        assert not any(r.startswith("sb9") for r in rule_ids) and len(rule_ids) >= 8
        assert set(truth["perturbations"]) <= set(PERTURBATIONS)
        assert set(truth["illegible_facts"]) <= set(FACT_KEYS)
        if truth["name"].endswith("_01"):
            assert truth["perturbations"] == [] and truth["illegible_facts"] == []


def test_cover_and_elevation_always_carry_required_lines(synthetic_corpus: Path) -> None:
    for pdf in sorted(synthetic_corpus.glob("*.pdf")):
        truth = json.loads((synthetic_corpus / f"{pdf.stem}.truth.json").read_text())
        doc = pymupdf.open(str(pdf))
        cover = doc[0].get_text("text")
        for label in ("LOT AREA", "STORIES", "UNITS", "PARKING"):
            assert label in cover, (pdf.name, label)
        elevation_index = next(s["page_index"] for s in truth["sheets"] if s["kind"] == "elevation")
        if "no_text_layer" in truth["perturbations"]:
            assert doc[elevation_index].get_text("text").strip() == ""
            assert doc[elevation_index].get_images()
        else:
            assert DATUM_NOTE in doc[elevation_index].get_text("text")
        doc.close()


def test_sidecars_are_seed_stable(tmp_path: Path) -> None:
    a = generate(tmp_path / "a", seed=11, count_per_type=1)
    b = generate(tmp_path / "b", seed=11, count_per_type=1)
    c = generate(tmp_path / "c", seed=12, count_per_type=1)
    digest = lambda paths: [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]  # noqa: E731
    assert digest(a) == digest(b)
    assert digest(a) != digest(c)


def test_generation_is_fast(tmp_path: Path) -> None:
    started = time.perf_counter()
    sidecars = generate(tmp_path, seed=3, count_per_type=1, dxf=True)
    elapsed = time.perf_counter() - started
    assert len(sidecars) == 4 and elapsed / len(sidecars) < 2.0


def test_dxf_twin_matches_sidecar_sheets(synthetic_corpus: Path) -> None:
    truth = json.loads((synthetic_corpus / "single_family_01.truth.json").read_text())
    ds = ingest(synthetic_corpus / "single_family_01.dxf")
    assert ds.format == "dxf" and ds.page_count == len(truth["sheets"])
    texts = " ".join(s.text for s in ds.sheets[0].text.spans)
    assert "LOT AREA" in texts and "SHEET NO. A-0" in texts
    assert ds.sheets[0].coord_space == "raster_px" and ds.sheets[0].width == 1600.0


def test_perturbations_cover_every_kind_over_seeds(tmp_path: Path) -> None:
    seen: set[str] = set()
    for seed in range(1, 4):
        for sidecar in generate(tmp_path / str(seed), seed=seed, count_per_type=3):
            seen |= set(json.loads(sidecar.read_text())["perturbations"])
    assert seen == set(PERTURBATIONS)


def test_formatting_helpers() -> None:
    assert ft_in(34.5) == "34'-6\"" and ft_in(20.0) == "20'-0\"" and ft_in(19.99) == "20'-0\""
    assert mm(34.5) == "10,516 MM"


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--out", str(tmp_path), "--seed", "5", "--count-per-type", "1"]) == 0
    out = capsys.readouterr().out
    assert "wrote 4 sets" in out and "single_family_01" in out
    assert not list(tmp_path.glob("*.dxf"))
