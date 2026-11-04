"""Tests for the curated corrections table, its models and the loader."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from lapc_corrections import (
    PROJECT_TYPES,
    TOPICS,
    TRIGGER_NAMES,
    Correction,
    CorrectionTable,
    CorrectionTableError,
    default_table,
    load_table,
)
from lapc_corrections.table import DEFAULT_TABLE_PATH

BUILDING_CODE_RE = re.compile(r"(?<![A-Za-z])(CBC|CRC|IRC|IBC|ICC|Title 24)(?![A-Za-z])")
IRC_SECTION_RE = re.compile(r"\bR\d{3}(?:\.\d+)+")
FORBIDDEN_RE = re.compile(r"\b(approved|approval|compliant|compliance)\b", re.IGNORECASE)

CONTRACT_TRIGGERS = {
    "height",
    "setbacks",
    "rfa",
    "lot_coverage",
    "parking",
    "open_space",
    "density",
    "hillside",
    "hcr",
    "hpoz",
    "historic_resource",
    "coastal",
    "specific_plan",
    "vhfhsz",
    "transit",
    "adu",
    "multi_family",
    "always",
}


def _row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "correction_id": "zon.test.row",
        "topic": "height",
        "text": "Show the height datum on all elevations.",
        "citation": {
            "code": "LAMC",
            "section": "12.03",
            "title": "Definitions",
            "url": "https://codelibrary.amlegal.com/codes/los_angeles/latest/lamc/0-0-0-129640",
        },
        "project_types": ["single_family"],
        "triggered_by": ["height"],
        "frequency": "common",
        "source": "curated",
        "review_status": "needs_verification",
    }
    base.update(overrides)
    return base


def _table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "table_id": "test",
        "version": "0",
        "effective_date": "2025-01-01",
        "source_notes": "test",
        "corrections": rows,
    }


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    file = tmp_path / "corrections.yaml"
    file.write_text(yaml.safe_dump(data), encoding="utf-8")
    return file


def _full_topic_rows() -> list[dict[str, Any]]:
    return [_row(correction_id=f"zon.{t}.x", topic=t) for t in TOPICS]


# --------------------------------------------------------------------------- shipped table


def test_default_table_loads_with_at_least_40_rows(table: CorrectionTable) -> None:
    assert table.table_id == "la_city_residential_zoning_corrections"
    assert table.version
    assert len(table.corrections) >= 40


def test_default_table_is_cached() -> None:
    assert default_table() is default_table()
    assert load_table() is not default_table()
    assert load_table().ids() == default_table().ids()


def test_every_row_cites_lamc_or_gov_code(table: CorrectionTable) -> None:
    for row in table.corrections:
        assert row.citation.code in {"LAMC", "Gov. Code"}, row.correction_id
        assert row.citation.section.strip(), row.correction_id
        assert row.citation.title.strip(), row.correction_id
        assert row.citation.url.startswith("https://"), row.correction_id


def test_no_building_code_tokens_anywhere(table: CorrectionTable) -> None:
    texts = [table.source_notes]
    for row in table.corrections:
        texts += [row.text, row.citation.title, row.citation.section, row.notes or ""]
    for text in texts:
        assert not BUILDING_CODE_RE.search(text), text
        assert not IRC_SECTION_RE.search(text), text


def test_no_approval_language_in_any_text(table: CorrectionTable) -> None:
    for row in table.corrections:
        assert not FORBIDDEN_RE.search(row.text), row.correction_id


def test_every_topic_has_a_row(table: CorrectionTable) -> None:
    grouped = table.by_topic()
    assert set(grouped) == set(TOPICS)
    assert list(grouped) == list(TOPICS)
    assert sum(len(rows) for rows in grouped.values()) == len(table.corrections)


def test_all_rows_are_curated_and_need_verification(table: CorrectionTable) -> None:
    for row in table.corrections:
        assert row.source == "curated", row.correction_id
        assert row.review_status == "needs_verification", row.correction_id


def test_rows_use_known_triggers_and_project_types(table: CorrectionTable) -> None:
    for row in table.corrections:
        assert set(row.triggered_by) <= set(TRIGGER_NAMES), row.correction_id
        assert row.project_types, row.correction_id
        assert set(row.project_types) <= set(PROJECT_TYPES), row.correction_id
        assert row.frequency in {"very_common", "common", "occasional"}


def test_trigger_names_match_contract() -> None:
    assert set(TRIGGER_NAMES) == CONTRACT_TRIGGERS


def test_height_datum_row_exists_and_matches_sample_fixture(
    table: CorrectionTable, sample_report: dict[str, Any]
) -> None:
    row = table.get("zon.height.datum")
    assert row is not None
    assert row.topic == "height"
    assert row.notes is None
    sample = sample_report["commonly_cited"][0]
    assert sample["correction_id"] == "zon.height.datum"
    assert row.model_dump(mode="json") == sample


def test_every_sample_fixture_row_is_in_the_table(
    table: CorrectionTable, sample_report: dict[str, Any]
) -> None:
    for sample in sample_report["commonly_cited"]:
        row = table.get(sample["correction_id"])
        assert row is not None, sample["correction_id"]
        assert row.model_dump(mode="json") == sample


def test_get_returns_none_for_unknown_id(table: CorrectionTable) -> None:
    assert table.get("zon.does.not.exist") is None


def test_named_rows_from_the_assignment_exist(table: CorrectionTable) -> None:
    expected = {
        "zon.height.datum": "height",
        "zon.rfa.table": "floor_area",
        "zon.hillside.slope_analysis": "hillside",
        "zon.hpoz.coa": "hpoz",
        "zon.coastal.cdp": "coastal",
        "zon.adu.setbacks": "adu",
        "zon.adu.by_right_800": "adu",
        "zon.sb9.ministerial_docs": "sb9",
        "zon.parking.stall_dimensions": "parking",
        "zon.open_space.calc": "open_space",
    }
    for correction_id, topic in expected.items():
        row = table.get(correction_id)
        assert row is not None, correction_id
        assert row.topic == topic
    assert table.get("zon.parking.stall_dimensions").citation.section == "12.21 A.5"
    assert table.get("zon.open_space.calc").citation.section.startswith("12.21 G")


def test_shipped_yaml_has_no_unknown_top_level_keys() -> None:
    data = yaml.safe_load(DEFAULT_TABLE_PATH.read_text(encoding="utf-8"))
    assert set(data) <= set(CorrectionTable.model_fields)


# --------------------------------------------------------------------------- model validation


def test_unknown_trigger_name_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown trigger name"):
        Correction.model_validate(_row(triggered_by=["height", "bogus"]))


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        Correction.model_validate(_row(severity="blocker"))


def test_unknown_topic_and_project_type_rejected() -> None:
    with pytest.raises(ValidationError):
        Correction.model_validate(_row(topic="structural"))
    with pytest.raises(ValidationError):
        Correction.model_validate(_row(project_types=["hotel"]))


def test_duplicate_correction_id_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate correction_id"):
        CorrectionTable.model_validate(_table([_row(), _row()]))


def test_always_and_trigger_helpers() -> None:
    row = Correction.model_validate(_row(triggered_by=[]))
    assert row.always
    assert row.is_triggered(set())
    row = Correction.model_validate(_row(triggered_by=["always", "height"]))
    assert row.always
    row = Correction.model_validate(_row(triggered_by=["height", "hpoz"]))
    assert not row.always
    assert row.is_triggered({"hpoz"})
    assert not row.is_triggered({"parking"})
    assert row.applies_to(None)
    assert row.applies_to("single_family")
    assert not row.applies_to("adu")


# --------------------------------------------------------------------------- loader


def test_load_table_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(CorrectionTableError, match="cannot read"):
        load_table(tmp_path / "nope.yaml")


def test_load_table_non_mapping_raises(tmp_path: Path) -> None:
    file = tmp_path / "list.yaml"
    file.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(CorrectionTableError, match="YAML mapping"):
        load_table(file)


def test_load_table_schema_error_wrapped(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[0]["triggered_by"] = ["bogus"]
    with pytest.raises(CorrectionTableError, match="failed validation"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_rejects_building_code_citation(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[0]["citation"] = {"code": "CBC", "section": "1.1", "title": "x", "url": "https://x"}
    with pytest.raises(CorrectionTableError, match="not LAMC / Gov. Code"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_rejects_building_code_token_in_text(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[1]["text"] = "Show stair width per IRC R311.7 on the plans."
    with pytest.raises(CorrectionTableError, match="building-code token"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_rejects_approval_language(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[2]["text"] = "The project is approved once the setbacks are shown."
    with pytest.raises(CorrectionTableError, match="forbidden word"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_rejects_missing_topic(tmp_path: Path) -> None:
    rows = _full_topic_rows()[:-1]
    with pytest.raises(CorrectionTableError, match="topics without a row"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_rejects_verified_without_notes_and_model_source(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[0]["review_status"] = "verified"
    with pytest.raises(CorrectionTableError, match="verified row must record"):
        load_table(_write(tmp_path, _table(rows)))
    rows = _full_topic_rows()
    rows[0]["source"] = "model"
    with pytest.raises(CorrectionTableError, match="source 'curated'"):
        load_table(_write(tmp_path, _table(rows)))


def test_load_table_accepts_valid_custom_table(tmp_path: Path) -> None:
    rows = _full_topic_rows()
    rows[0]["review_status"] = "verified"
    rows[0]["notes"] = "verified against LAMC 12.03 (Ord. 000,000) on 2025-01-01"
    loaded = load_table(_write(tmp_path, _table(rows)))
    assert len(loaded.corrections) == len(TOPICS)
    assert loaded.get("zon.setbacks.x").review_status == "verified"
