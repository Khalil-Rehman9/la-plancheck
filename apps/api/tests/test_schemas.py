"""Schemas: request validation, constants and a full report JSON round-trip."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from lapc_api.schemas import (
    DISCLAIMER,
    REPORT_KIND,
    SCHEMA_VERSION,
    FeasibilityReport,
    FeasibilityRequest,
)


def test_disclaimer_constant_matches_contract() -> None:
    assert DISCLAIMER.startswith("Pre-check, not approval.")
    assert "LADBS" in DISCLAIMER and "ZIMAS" in DISCLAIMER
    assert SCHEMA_VERSION == "1.1" and REPORT_KIND == "pre_check"


def test_request_needs_address_or_apn() -> None:
    with pytest.raises(ValidationError):
        FeasibilityRequest()
    with pytest.raises(ValidationError):
        FeasibilityRequest(address="  ", apn="")
    with pytest.raises(ValidationError):
        FeasibilityRequest(address="605 S Irving Blvd", apn="5503-016-001")
    with pytest.raises(ValidationError):
        FeasibilityRequest(address="x", unexpected=1)  # type: ignore[call-arg]


def test_request_strips_and_defaults() -> None:
    req = FeasibilityRequest(address="  605 S Irving Blvd ")
    assert req.address == "605 S Irving Blvd" and req.apn is None
    assert req.include_summary is True and req.proposal is None
    req = FeasibilityRequest(apn=" 5503016001 ", include_summary=False)
    assert req.apn == "5503016001" and req.address is None


def test_report_round_trips_through_json(getty_report: FeasibilityReport) -> None:
    payload = json.loads(getty_report.model_dump_json())
    expected_keys = {
        "report_id",
        "generated_at",
        "schema_version",
        "kind",
        "disclaimer",
        "input",
        "location",
        "parcel",
        "zoning",
        "flags",
        "envelope",
        "sb9",
        "adu",
        "summary",
        "data",
        "warnings",
        "proposal",
        "findings",
    }
    assert set(payload) == expected_keys
    assert payload["kind"] == "pre_check" and payload["schema_version"] == "1.1"
    assert payload["proposal"] is None and payload["findings"] == []
    assert payload["disclaimer"] == DISCLAIMER
    assert payload["summary"] is None  # assemble_report leaves the summary to the writer
    assert set(payload["zoning"]) == {
        "zone_string",
        "zone_class",
        "zone_family",
        "height_district",
        "qualifiers",
        "overlays",
        "split_zoning",
        "zones",
        "zone_description",
        "is_residential",
    }
    assert set(payload["flags"][0]) == {
        "key",
        "label",
        "status",
        "severity",
        "explanation",
        "impact",
        "source_dataset",
        "attributes",
        "citation",
    }
    assert set(payload["envelope"]) == {
        "zone_class",
        "rules_pack",
        "rules_version",
        "effective_date",
        "items",
    }
    assert set(payload["envelope"]["items"][0]) == {
        "key",
        "label",
        "value",
        "unit",
        "value_text",
        "rule_id",
        "citation",
        "conditions",
        "notes",
        "review_status",
    }
    assert set(payload["sb9"]) == {"eligibility", "reasons", "citation", "summary"}
    assert set(payload["adu"]) == {"allowed", "items", "notes", "citation"}
    assert set(payload["data"]) == {"mode", "vintage"}

    restored = FeasibilityReport.model_validate(payload)
    assert restored == getty_report
    assert restored.model_dump_json() == getty_report.model_dump_json()
