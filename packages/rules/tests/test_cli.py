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
