"""Pack loading, schema validation and cross-reference checks."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from lapc_rules import RulePack, RulePackError, default_pack, load_pack, load_packs
from lapc_rules.loader import clear_cache, rules_dir

PACK_PATH = Path(__file__).resolve().parents[1] / "la_city" / "residential_zoning.yaml"


def _write_variant(tmp_path: Path, mutate) -> Path:
    data = yaml.safe_load(PACK_PATH.read_text(encoding="utf-8"))
    mutate(data)
    out = tmp_path / "variant.yaml"
    out.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return out


def test_default_pack_loads(pack: RulePack):
    assert pack.pack_id == "la_city_residential_zoning"
    assert pack.version == "2025.1"
    assert str(pack.effective_date) == "2025-01-01"
    assert pack.code == "LAMC"
    assert "amlegal.com" in pack.source_urls["lamc_chapter_1_article_2"]
    assert len(pack.rules) >= 60
    assert len(pack.zones) == 28


def test_default_pack_is_cached():
    assert default_pack() is default_pack()


def test_load_pack_round_trip_equals_default(pack: RulePack):
    assert load_pack(PACK_PATH).model_dump() == pack.model_dump()


def test_bad_check_name_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["check"] = "no_such_check"

    with pytest.raises(RulePackError, match="unknown check 'no_such_check'"):
        load_pack(_write_variant(tmp_path, mutate))


def test_missing_citation_raises(tmp_path):
    def mutate(data):
        del data["rules"][0]["citation"]

    with pytest.raises(RulePackError, match="citation"):
        load_pack(_write_variant(tmp_path, mutate))


def test_empty_citation_section_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["citation"]["section"] = "  "

    with pytest.raises(RulePackError, match="non-empty"):
        load_pack(_write_variant(tmp_path, mutate))


def test_unknown_zone_reference_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["applies_to"]["zones"] = ["R9"]

    with pytest.raises(RulePackError, match="unknown zones \\['R9'\\]"):
        load_pack(_write_variant(tmp_path, mutate))


def test_unknown_zone_group_member_raises(tmp_path):
    def mutate(data):
        data["zone_groups"]["bogus"] = ["RX"]

    with pytest.raises(RulePackError, match="zone_group 'bogus'"):
        load_pack(_write_variant(tmp_path, mutate))


def test_duplicate_rule_id_raises(tmp_path):
    def mutate(data):
        data["rules"][1]["id"] = data["rules"][0]["id"]

    with pytest.raises(RulePackError, match="duplicate rule id"):
        load_pack(_write_variant(tmp_path, mutate))


def test_unknown_field_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["explanation_typo"] = "x"

    with pytest.raises(RulePackError, match="schema validation"):
        load_pack(_write_variant(tmp_path, mutate))


def test_bad_review_status_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["review_status"] = "probably_fine"

    with pytest.raises(RulePackError):
        load_pack(_write_variant(tmp_path, mutate))


def test_unknown_height_district_condition_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["applies_to"]["height_district"] = ["9Z"]

    with pytest.raises(RulePackError, match="unknown height district"):
        load_pack(_write_variant(tmp_path, mutate))


def test_rule_effective_date_before_pack_raises(tmp_path):
    def mutate(data):
        data["rules"][0]["effective_date"] = "1999-01-01"

    with pytest.raises(RulePackError, match="precedes"):
        load_pack(_write_variant(tmp_path, mutate))


def test_not_a_mapping_raises(tmp_path):
    path = tmp_path / "list.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(RulePackError, match="mapping"):
        load_pack(path)


def test_missing_file_raises(tmp_path):
    with pytest.raises(RulePackError, match="cannot read"):
        load_pack(tmp_path / "nope.yaml")


def test_load_packs_empty_dir_raises(tmp_path):
    with pytest.raises(RulePackError, match="no rule packs"):
        load_packs(tmp_path)


def test_lapc_rules_dir_env_var(tmp_path, monkeypatch):
    def mutate(data):
        data["version"] = "2099.9"

    _write_variant(tmp_path, mutate)
    monkeypatch.setenv("LAPC_RULES_DIR", str(tmp_path))
    clear_cache()
    try:
        assert rules_dir() == tmp_path
        assert default_pack().version == "2099.9"
    finally:
        clear_cache()


def test_relative_lapc_rules_dir_resolves_against_repo_root(monkeypatch):
    monkeypatch.setenv("LAPC_RULES_DIR", "packages/rules/la_city")
    assert rules_dir() == PACK_PATH.parent
