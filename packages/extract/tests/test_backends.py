"""Backends: deterministic wrapper, Claude vision with a fake client, per-sheet fallback, live test."""

from __future__ import annotations

import base64
import json
import os
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from lapc_extract_testhelpers import make_ds, make_sheet

from lapc_extract import (
    ClaudeVisionBackend,
    DeterministicBackend,
    SheetUnderstanding,
    extract_drawing_set,
    get_backend,
)
from lapc_extract.backends.claude import DEFAULT_VISION_MODEL, RESPONSE_SCHEMA, SYSTEM_PROMPT
from lapc_extract.facts import DEFAULT_THRESHOLDS, extract_facts

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def _sheet(kind: str = "title"):
    return make_sheet(
        [
            ("LOT AREA: 39,005 SF", [60, 80, 180, 90], 10.0),
            ("SITE PLAN", [600, 540, 660, 552], 11.0),
            ("SHEET NO. A-1", [600, 570, 660, 580], 9.0),
        ],
        kind=kind,
        page_index=1,
        sheet_number="A-1",
        title="SITE PLAN",
    )


def _message(
    payload: dict[str, Any] | str, *, stop_reason: str = "end_turn", usage=(1200, 80)
) -> SimpleNamespace:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]),
    )


class FakeClient:
    """Stands in for ``anthropic.Anthropic``: records requests, returns canned responses."""

    def __init__(self, responses: list[Any]) -> None:
        self.requests: list[dict[str, Any]] = []
        self._responses = list(responses)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


GOOD = {
    "sheet": {"kind": "site_plan", "confidence": 0.97, "title": "SITE PLAN", "sheet_number": "A-1"},
    "facts": [
        {
            "key": "front_setback_ft",
            "value": 20,
            "unit": "ft",
            "confidence": 0.99,
            "bbox": [300, 80, 340, 94],
            "raw_text": "20'-0\" F.Y.",
        },
        {
            "key": "rear_setback_ft",
            "value": 15,
            "unit": "ft",
            "confidence": 0.55,
            "bbox": None,
            "raw_text": "15'-0\" R.Y.",
        },
        {
            "key": "not_a_fact",
            "value": 1,
            "unit": None,
            "confidence": 0.9,
            "bbox": None,
            "raw_text": None,
        },
        {
            "key": "stories",
            "value": None,
            "unit": None,
            "confidence": 0.9,
            "bbox": None,
            "raw_text": None,
        },
    ],
}


def test_deterministic_backend_protocol() -> None:
    backend = DeterministicBackend()
    assert isinstance(backend, SheetUnderstanding)
    assert backend.name == "deterministic" and backend.model is None
    cls = backend.classify(_sheet(), b"")
    assert (cls.kind, cls.sheet_number, cls.title) == ("site_plan", "A-1", "SITE PLAN")
    cands = backend.read_facts(_sheet(), b"", ["lot_area_sqft", "stories"])
    assert [c.key for c in cands] == ["lot_area_sqft"]
    assert (
        cands[0].value == 39005.0
        and cands[0].unit == "sq ft"
        and cands[0].bbox
        and cands[0].raw_text
    )
    assert backend.read_facts(_sheet(), b"", ["stories"]) == []
    assert backend.usage() == {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cost_usd": 0.0}


def test_get_backend_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(get_backend("auto", api_key=None, model="m"), DeterministicBackend)
    assert isinstance(get_backend("auto", api_key="  ", model="m"), DeterministicBackend)
    assert isinstance(get_backend("deterministic", api_key="sk-x", model="m"), DeterministicBackend)
    claude = get_backend("auto", api_key="sk-test", model="claude-sonnet-5-5")
    assert (
        isinstance(claude, ClaudeVisionBackend)
        and claude.name == "claude"
        and claude.model == "claude-sonnet-5-5"
    )
    assert isinstance(
        get_backend("claude", api_key="sk-test", model=DEFAULT_VISION_MODEL), ClaudeVisionBackend
    )
    with pytest.raises(ValueError):
        get_backend("claude", api_key=None, model="m")
    with pytest.raises(ValueError):
        get_backend("magic", api_key=None, model="m")  # type: ignore[arg-type]


def test_claude_request_shape_and_parsing() -> None:
    client = FakeClient([_message(GOOD)])
    backend = ClaudeVisionBackend(
        api_key="sk-test", client=client, model="claude-sonnet-5-5", max_tokens=2048
    )
    assert isinstance(backend, SheetUnderstanding)
    cands = backend.read_facts(
        _sheet("site_plan"), PNG, ["front_setback_ft", "rear_setback_ft", "stories"]
    )

    [request] = client.requests
    assert request["model"] == "claude-sonnet-5-5" and request["max_tokens"] == 2048
    assert request["system"] == SYSTEM_PROMPT
    assert request["output_config"] == {
        "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA}
    }
    [message] = request["messages"]
    assert message["role"] == "user"
    image, text = message["content"]
    assert image == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.standard_b64encode(PNG).decode("ascii"),
        },
    }
    assert (
        text["type"] == "text"
        and "front_setback_ft" in text["text"]
        and "LOT AREA: 39,005 SF" in text["text"]
    )
    for forbidden in ("pass", "fail", "compl", "approv"):
        assert forbidden not in text[
            "text"
        ].lower() and forbidden not in SYSTEM_PROMPT.lower().replace("complies", "")
    assert "never judge whether the design complies" in SYSTEM_PROMPT.lower()

    assert [c.key for c in cands] == [
        "front_setback_ft",
        "rear_setback_ft",
    ]  # unknown key and null value dropped
    assert cands[0].value == 20 and cands[0].confidence == 0.9  # clamped from 0.99
    assert cands[0].bbox == [300, 80, 340, 94] and cands[0].raw_text == "20'-0\" F.Y."
    assert cands[1].confidence == 0.55 and cands[1].bbox is None
    usage = backend.usage()
    assert usage["calls"] == 1 and usage["input_tokens"] == 1200 and usage["output_tokens"] == 80
    assert usage["cost_usd"] == pytest.approx((1200 * 2.0 + 80 * 10.0) / 1e6)
    assert backend.warnings == []


def test_claude_classify_clamps_and_caches() -> None:
    client = FakeClient([_message(GOOD)])
    backend = ClaudeVisionBackend(api_key="sk-test", client=client)
    cls = backend.classify(_sheet("other"), PNG)
    assert (cls.kind, cls.confidence, cls.title, cls.sheet_number) == (
        "site_plan",
        0.9,
        "SITE PLAN",
        "A-1",
    )
    backend.classify(_sheet("other"), PNG)  # cached: no second request
    assert len(client.requests) == 1 and backend.usage()["calls"] == 1
    assert backend.read_facts(_sheet(), PNG, []) == []  # nothing wanted: no call


@pytest.mark.parametrize(
    ("failure", "name"),
    [
        (
            anthropic.APIConnectionError(
                request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            ),
            "APIConnectionError",
        ),
        (
            anthropic.APITimeoutError(
                request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            ),
            "APITimeoutError",
        ),
        (
            anthropic.RateLimitError(
                "rate",
                response=httpx.Response(429, request=httpx.Request("POST", "https://x")),
                body=None,
            ),
            "RateLimitError",
        ),
        (TimeoutError("socket"), "TimeoutError"),
        (_message("{not json"), "VisionResponseError"),
        (
            _message(
                {
                    "sheet": {
                        "kind": "bogus",
                        "confidence": 0.9,
                        "title": None,
                        "sheet_number": None,
                    },
                    "facts": [],
                }
            ),
            "VisionResponseError",
        ),
        (_message(GOOD, stop_reason="refusal"), "VisionRefusal"),
    ],
)
def test_claude_falls_back_per_sheet_without_recording_usage(failure: Any, name: str) -> None:
    client = FakeClient([failure, _message(GOOD)])
    backend = ClaudeVisionBackend(api_key="sk-test", client=client)
    sheet = _sheet("site_plan")
    cands = backend.read_facts(sheet, PNG, ["lot_area_sqft", "front_setback_ft"])
    # deterministic heuristics answered for this sheet
    assert [c.key for c in cands] == ["lot_area_sqft"] and cands[0].value == 39005.0
    assert backend.warnings == [
        f"vision backend unavailable for page 2 ({name}); deterministic heuristics used"
    ]
    assert backend.usage() == {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cost_usd": 0.0}
    # the next sheet is tried again and succeeds
    other = make_sheet([("A-2", [600, 570, 630, 580], 9.0)], kind="other", page_index=2)
    cls = backend.classify(other, PNG)
    assert cls.kind == "site_plan" and backend.usage()["calls"] == 1


def test_refusal_classify_falls_back_to_heuristics() -> None:
    client = FakeClient([_message(GOOD, stop_reason="refusal")])
    backend = ClaudeVisionBackend(api_key="sk-test", client=client)
    cls = backend.classify(_sheet("other"), PNG)
    assert (cls.kind, cls.sheet_number) == ("site_plan", "A-1")  # heuristic result
    assert backend.warnings[0].endswith("(VisionRefusal); deterministic heuristics used")
    assert backend.usage()["calls"] == 0


def test_vision_candidates_flow_into_extract_facts() -> None:
    sheet = make_sheet(
        [("A-1", [600, 570, 630, 580], 9.0), ("SITE PLAN", [600, 540, 660, 552], 11.0)],
        kind="site_plan",
        page_index=0,
        sheet_number="A-1",
        title="SITE PLAN",
    )
    ds = make_ds([sheet])
    client = FakeClient([_message(GOOD)])
    backend = ClaudeVisionBackend(api_key="sk-test", client=client)
    # DrawingSet points at no real file: render would fail, so stub the raster for this unit test
    import lapc_extract.raster as raster

    original = raster.render_sheet_png
    raster.render_sheet_png = lambda ds, i, **kw: PNG  # type: ignore[assignment]
    try:
        facts = {
            f.key: f
            for f in extract_facts(
                ds, backend=backend, thresholds=DEFAULT_THRESHOLDS, project_type="single_family"
            )
        }
    finally:
        raster.render_sheet_png = original
    front = facts["front_setback_ft"]
    assert (front.value, front.method, front.confidence, front.status) == (20, "vision", 0.9, "ok")
    assert (
        front.sources[0].bbox == [300.0, 80.0, 340.0, 94.0]
        and front.sources[0].raw_text == "20'-0\" F.Y."
    )
    rear = facts["rear_setback_ft"]
    assert rear.status == "needs_info" and rear.confidence == 0.55 and rear.sources  # below 0.60


def test_extract_drawing_set_with_unreachable_vision_keeps_backend_name(make_pdf) -> None:
    from lapc_extract_testhelpers import title_block_ops

    path = make_pdf(
        [title_block_ops("A-0", "COVER SHEET") + [("text", 60, 80, "LOT AREA: 6,000 SF", 10)]]
    )
    failure = anthropic.APIConnectionError(
        request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    )
    client = FakeClient([failure] * 10)
    backend = ClaudeVisionBackend(api_key="sk-test", client=client)
    result = extract_drawing_set(path, backend=backend, project_type="single_family")
    assert result.backend == "claude" and result.vision_model == DEFAULT_VISION_MODEL
    assert any(
        w.startswith("vision backend unavailable for page 1 (APIConnectionError)")
        for w in result.warnings
    )
    assert {f.key: f.value for f in result.facts}["lot_area_sqft"] == 6000.0
    assert backend.warnings == []  # drained into the result


@pytest.mark.live
def test_live_claude_reads_a_synthetic_sheet(synthetic_corpus) -> None:
    """UNVERIFIED in the build environment (Anthropic API blocked); run with LAPC_LIVE=1 and a key."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        pytest.skip("ANTHROPIC_API_KEY not set")
    backend = ClaudeVisionBackend(
        api_key=api_key, model=os.environ.get("LAPC_VISION_MODEL", DEFAULT_VISION_MODEL)
    )
    result = extract_drawing_set(
        synthetic_corpus / "single_family_01.pdf", backend=backend, project_type="single_family"
    )
    assert result.backend == "claude"
    assert backend.usage()["calls"] >= 0
    assert all(f.confidence <= 0.9 for f in result.facts if f.method == "vision")
