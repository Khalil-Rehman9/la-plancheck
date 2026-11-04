"""extract_drawing_set on every synthetic set: contract shape of every fact and sheet reference."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lapc_extract import (
    DeterministicBackend,
    ExtractedFact,
    ExtractionResult,
    extract_drawing_set,
)
from lapc_extract.models import FACT_KEYS, FACT_SPECS, ProposalFact


def _sets(corpus: Path) -> list[tuple[Path, dict]]:
    out = []
    for sidecar in sorted(corpus.glob("*.truth.json")):
        truth = json.loads(sidecar.read_text())
        stem = sidecar.name[: -len(".truth.json")]
        out.append((corpus / f"{stem}.pdf", truth))
        out.append((corpus / f"{stem}.dxf", truth))
    return out


def test_every_fact_has_contract_fields(synthetic_corpus: Path) -> None:
    for path, truth in _sets(synthetic_corpus):
        result = extract_drawing_set(
            path, backend=DeterministicBackend(), project_type=truth["project_type"]
        )
        assert isinstance(result, ExtractionResult)
        assert result.pipeline_version == "2.0.0"
        assert result.backend == "deterministic" and result.vision_model is None
        assert result.thresholds["default"] == 0.6 and result.thresholds["lot_area_sqft"] == 0.7
        assert any("deterministic" in w for w in result.warnings)
        keys = [f.key for f in result.facts]
        assert len(keys) == len(set(keys))
        assert set(keys) <= set(FACT_KEYS)
        for fact in result.facts:
            assert isinstance(fact, ExtractedFact) and ExtractedFact is ProposalFact
            assert fact.key and fact.label == FACT_SPECS[fact.key].label
            assert fact.unit == FACT_SPECS[fact.key].unit
            assert 0.0 <= fact.confidence <= 1.0
            assert fact.status in {"ok", "needs_info"}
            assert fact.method in {"text_table", "dimension_string", "vision", "computed", "manual"}
            assert isinstance(fact.sources, list)
            if fact.status == "ok":
                assert fact.value is not None
                assert len(fact.sources) >= 1, fact.key
                for src in fact.sources:
                    assert (
                        isinstance(src.page_index, int)
                        and 0 <= src.page_index < result.drawing_set.page_count
                    )
                    assert src.bbox is not None and len(src.bbox) == 4
                    assert src.coord_space == result.drawing_set.sheets[src.page_index].coord_space
            else:
                assert fact.value is None and fact.note
        adu = next(f for f in result.facts if f.key == "adu_present")
        assert adu.status == "ok" and adu.value is (truth["project_type"] == "adu")


def test_height_datum_emitted_with_height_and_pass_fail_findings_have_sheet_refs(
    synthetic_corpus: Path,
) -> None:
    for path, truth in _sets(synthetic_corpus):
        result = extract_drawing_set(
            path, backend=DeterministicBackend(), project_type=truth["project_type"]
        )
        facts = {f.key: f for f in result.facts}
        if facts["proposed_height_ft"].status == "ok":
            assert facts["height_datum"].value == "grade" and facts["height_datum"].sources
        # the cover sheet always states the project data, so core ok facts cite a sheet
        for key in ("lot_area_sqft", "stories", "proposed_units", "parking_spaces"):
            assert facts[key].status == "ok" and facts[key].sources[0].sheet_number == "A-0"
        lot_sources = facts["lot_area_sqft"].sources
        assert lot_sources[-1].raw_text == "property line" and lot_sources[-1].sheet_number == "A-1"


def test_sheet_classification_matches_truth_on_unperturbed_sets(synthetic_corpus: Path) -> None:
    for path, truth in _sets(synthetic_corpus):
        if truth["perturbations"]:
            continue
        result = extract_drawing_set(path, backend=DeterministicBackend())
        for sheet, expected in zip(result.drawing_set.sheets, truth["sheets"], strict=True):
            assert sheet.kind == expected["kind"], (path.name, sheet.page_index)
            assert sheet.sheet_number == expected["sheet_number"]
            assert (
                sheet.classification_confidence >= 0.95
                and sheet.classification_method == "heuristic"
            )
            assert sheet.title_block_bbox is not None


def test_no_text_layer_set_warns_and_does_not_guess(synthetic_corpus: Path) -> None:
    hits = 0
    for path, truth in _sets(synthetic_corpus):
        if "no_text_layer" not in truth["perturbations"] or path.suffix != ".pdf":
            continue
        hits += 1
        result = extract_drawing_set(
            path, backend=DeterministicBackend(), project_type=truth["project_type"]
        )
        assert any(
            "has no text layer; scanned sets need the vision backend" in w for w in result.warnings
        )
        facts = {f.key: f for f in result.facts}
        for key in truth["illegible_facts"]:
            assert key not in facts or facts[key].status == "needs_info"
    assert hits >= 1


def test_settings_overrides_and_env_select_backend(
    synthetic_corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LAPC_VISION_BACKEND", "auto")
    path = synthetic_corpus / "single_family_01.pdf"
    result = extract_drawing_set(path)
    assert result.backend == "deterministic"
    result = extract_drawing_set(
        path, settings_overrides={"vision_backend": "deterministic", "anthropic_api_key": "sk-x"}
    )
    assert result.backend == "deterministic"
    result = extract_drawing_set(path, thresholds={"lot_area_sqft": 0.95})
    assert result.thresholds["lot_area_sqft"] == 0.95
    lot = next(f for f in result.facts if f.key == "lot_area_sqft")
    assert lot.status == "needs_info" and lot.sources
    assert any("below the 0.95 threshold" in w for w in result.warnings)


def test_unsupported_format_surfaces(tmp_path: Path) -> None:
    from lapc_extract import UnsupportedFormat

    dwg = tmp_path / "x.dwg"
    dwg.write_bytes(b"AC1032")
    with pytest.raises(UnsupportedFormat):
        extract_drawing_set(dwg, backend=DeterministicBackend())
