"""The ``python -m lapc_rules`` command line."""

from __future__ import annotations

import json
import subprocess
import sys

from lapc_rules.__main__ import main


def test_envelope_table(capsys):
    assert main(["envelope", "R1-1", "--lot-area", "6000"]) == 0
    out = capsys.readouterr().out
    assert "max_height_ft" in out
    assert "33 ft (28 ft where roof slope < 25%)" in out
    assert "LAMC 12.08 C.4" in out
    assert "SB 9: likely" in out
    assert "Pre-check, not approval" in out


def test_envelope_hillside_flag(capsys):
    assert main(["envelope", "R1-1", "--lot-area", "6000", "--hillside", "--slope", "20"]) == 0
    out = capsys.readouterr().out
    assert "12.21 C.10(b)" in out
    assert "0.45 x 6,000 sq ft = 2,700 sq ft" in out


def test_envelope_json(capsys):
    assert main(["envelope", "[Q]R3-1-CDO", "--lot-area", "6000", "--json", "--transit"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["zone"]["qualifiers"] == ["Q"]
    assert payload["sb9"]["eligibility"] == "not_applicable"
    keys = {i["key"] for i in payload["envelope"]["items"]}
    assert "open_space_sqft" in keys
    assert len(payload["adu"]) == 4
    assert payload["disclaimer"].startswith("Pre-check, not approval")


def test_zone_subcommand(capsys):
    assert main(["zone", "(T)(Q)R4-2"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["qualifiers"] == ["Q", "T"]
    assert payload["is_residential"] is False


def test_validate_default_dir(capsys):
    assert main(["validate"]) == 0
    assert "OK la_city_residential_zoning v2025.1" in capsys.readouterr().out


def test_validate_bad_file(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("pack_id: x\n", encoding="utf-8")
    assert main(["validate", str(bad)]) == 1
    assert "schema validation" in capsys.readouterr().err


def test_module_entry_point():
    proc = subprocess.run(
        [sys.executable, "-m", "lapc_rules", "envelope", "RD1.5-1", "--lot-area", "7500"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "max_density_units" in proc.stdout
    assert "5 unit(s)" in proc.stdout


# ----------------------------------------------------------------------------- check
CHECK_FACTS = {
    "proposed_height_ft": 34.5,
    "stories": 2,
    "front_setback_ft": 20,
    "side_setback_ft": 4.5,
    "proposed_rfa_sqft": 6850,
    "parking_spaces": 2,
    "proposed_units": 1,
}


def _run_check(capsys, *extra: str) -> list[dict]:
    argv = [
        "check",
        "R1-1",
        "--lot-area",
        "39005",
        "--lot-width",
        "150",
        "--lot-depth",
        "260",
        *extra,
    ]
    assert main(argv) == 0
    return json.loads(capsys.readouterr().out)


def test_check_prints_findings_json(capsys):
    findings = _run_check(capsys, "--facts", json.dumps(CHECK_FACTS))
    assert [(f["rule_id"], f["status"]) for f in findings] == [
        ("r1.lot_area", "pass"),
        ("r1.density", "pass"),
        ("r1.front_yard", "pass"),
        ("r1.side_yard", "fail"),
        ("r1.rear_yard", "needs_info"),
        ("bmo.rfa.r1", "pass"),
        ("bmo.height.single_family", "fail"),
        ("parking.single_family", "pass"),
        ("adu.state_standards", "not_applicable"),
    ]
    side = findings[3]
    assert (side["measured"], side["limit"], side["unit"]) == (4.5, 5.0, "ft")
    height = findings[6]
    assert (height["measured"], height["limit"]) == (34.5, 33.0)
    assert findings[0]["finding_id"] == "f-001"
    assert findings[8]["finding_id"] == "f-009"
    for finding in findings:
        assert {"rule_id", "citation", "sheet_refs", "fact_keys", "severity"} <= set(finding)
        assert finding["sheet_refs"] == []  # manual facts carry no sheet references


def test_check_project_type_and_dict_fact_values(capsys):
    facts = {"side_setback_ft": {"value": 6, "confidence": 0.7}, "stories": 2}
    findings = _run_check(capsys, "--project-type", "single_family", "--facts", json.dumps(facts))
    side = next(f for f in findings if f["rule_id"] == "r1.side_yard")
    assert side["status"] == "pass"
    assert side["measured"] == 6


def test_check_without_facts_guesses_nothing(capsys):
    findings = _run_check(capsys)
    statuses = {f["rule_id"]: f["status"] for f in findings}
    assert statuses["r1.lot_area"] == "pass"
    assert statuses["adu.state_standards"] == "not_applicable"
    others = {k: v for k, v in statuses.items() if k not in ("r1.lot_area", "adu.state_standards")}
    assert set(others.values()) == {"needs_info"}


def test_check_informational_flag(capsys):
    default = _run_check(capsys, "--hcr")
    with_info = _run_check(capsys, "--hcr", "--informational")
    assert len(with_info) == len(default) + 1
    assert any(f["category"] == "informational" for f in with_info)
    assert not any(f["category"] == "informational" for f in default)


def test_check_hillside_site_options(capsys):
    facts = {"proposed_rfa_sqft": 18000}  # 0.45 x 39,005 = 17,552.2 at 20% slope
    findings = _run_check(capsys, "--hillside", "--slope", "20", "--facts", json.dumps(facts))
    rfa = next(f for f in findings if f["check"] == "max_rfa_hillside_slope_band")
    assert rfa["rule_id"] == "bho.rfa.r1"
    assert rfa["status"] == "fail"
    assert rfa["limit"] == 17552.2


def test_check_bad_json_exits_2(capsys):
    assert main(["check", "R1-1", "--lot-area", "6000", "--facts", "{not json"]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_check_non_object_json_exits_2(capsys):
    assert main(["check", "R1-1", "--lot-area", "6000", "--facts", "[1, 2]"]) == 2
    assert "JSON object" in capsys.readouterr().err


def test_check_module_entry_point():
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "lapc_rules",
            "check",
            "R1-1",
            "--lot-area",
            "39005",
            "--facts",
            json.dumps(CHECK_FACTS),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    findings = json.loads(proc.stdout)
    assert len(findings) == 9
    assert findings[6]["status"] == "fail"
