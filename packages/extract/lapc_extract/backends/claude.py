"""Claude vision backend (Anthropic Messages API with an image block + structured JSON output).

One request per sheet: a base64 ``image/png`` block, the sheet's text layer and the list of wanted
fact keys, with ``output_config={"format": {"type": "json_schema", "schema": ...}}`` so the reply
is a ``{"sheet": {...}, "facts": [...]}`` object. The prompt asks the model to *read* the sheet;
it never asks whether anything passes, fails or complies (product principle 1 and 2).

Failure policy (contract section 4): any ``anthropic.APIError`` (which covers
``APIConnectionError`` and ``APITimeoutError``), a Python ``TimeoutError``, an unparsable or
schema-invalid reply, or a response with ``stop_reason == "refusal"`` is caught **per sheet**. The
backend then returns the :class:`DeterministicBackend` result for that sheet and appends
``"vision backend unavailable for page N (<ExceptionName>); deterministic heuristics used"`` to
:attr:`ClaudeVisionBackend.warnings`, which :func:`lapc_extract.extract_drawing_set` copies into
``ExtractionResult.warnings``. A job never fails because the vision service is unreachable, and
``usage()`` counts successful calls only.

UNVERIFIED in the build environment: the Anthropic API is unreachable there and
``ANTHROPIC_API_KEY`` is unset, so the live request/response path is exercised only through the
fake client in ``tests/test_backends.py`` and the ``@pytest.mark.live`` test. Run
``LAPC_LIVE=1 ANTHROPIC_API_KEY=sk-... .venv/bin/pytest -q packages/extract -m live`` to verify.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field, ValidationError

from ..models import Sheet, SheetClassification, SheetKind, VisionFactCandidate
from .deterministic import DeterministicBackend

DEFAULT_VISION_MODEL = "claude-sonnet-5-5"
MAX_VISION_CONFIDENCE = 0.9

#: List prices (USD per million tokens) used for ``usage()["cost_usd"]``; a snapshot, not a
#: billing source of truth.
PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
}

SHEET_KINDS: tuple[str, ...] = (
    "site_plan",
    "floor_plan",
    "elevation",
    "section",
    "title",
    "area_table",
    "other",
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sheet": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(SHEET_KINDS)},
                "confidence": {"type": "number"},
                "title": {"type": ["string", "null"]},
                "sheet_number": {"type": ["string", "null"]},
            },
            "required": ["kind", "confidence", "title", "sheet_number"],
            "additionalProperties": False,
        },
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {
                        "anyOf": [
                            {"type": "number"},
                            {"type": "string"},
                            {"type": "boolean"},
                            {"type": "null"},
                            {"type": "object", "additionalProperties": {"type": "number"}},
                        ]
                    },
                    "unit": {"type": ["string", "null"]},
                    "confidence": {"type": "number"},
                    "bbox": {"type": ["array", "null"], "items": {"type": "number"}},
                    "raw_text": {"type": ["string", "null"]},
                },
                "required": ["key", "value", "unit", "confidence", "bbox", "raw_text"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["sheet", "facts"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "You read architectural drawing sheets for a Los Angeles residential zoning pre-check. "
    "Report only what is printed on the sheet: the sheet kind, its number and title, and the "
    "requested facts with the exact text you read them from and a bounding box in image pixels "
    "[x0, y0, x1, y1] (origin top-left). Give each item a confidence between 0 and 1 that reflects "
    "how legible and unambiguous the text is. Do not infer values that are not written on the "
    "sheet; omit a fact instead of estimating it. Never judge whether the design complies with any "
    "regulation - the decision is made elsewhere by deterministic rules."
)


class _SheetOut(BaseModel):
    kind: SheetKind
    confidence: float
    title: str | None = None
    sheet_number: str | None = None


class _FactOut(BaseModel):
    key: str
    value: float | int | str | bool | dict[str, float] | None = None
    unit: str | None = None
    confidence: float
    bbox: list[float] | None = None
    raw_text: str | None = None


class _Response(BaseModel):
    sheet: _SheetOut
    facts: list[_FactOut] = Field(default_factory=list)


class VisionRefusal(RuntimeError):
    """The model declined to answer (``stop_reason == "refusal"``)."""


class VisionResponseError(ValueError):
    """The reply was not the JSON object the schema asked for."""


def _clamp(value: float) -> float:
    return max(0.0, min(float(value), MAX_VISION_CONFIDENCE))


class ClaudeVisionBackend:
    """Sheet understanding with Claude vision, falling back per sheet to text heuristics."""

    name = "claude"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_VISION_MODEL,
        client: anthropic.Anthropic | Any | None = None,
        max_tokens: int = 4096,
    ) -> None:
        self.model: str | None = model
        self.max_tokens = max_tokens
        self._client = client if client is not None else anthropic.Anthropic(api_key=api_key)
        self._fallback = DeterministicBackend()
        self._usage: dict[str, int | float] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "calls": 0,
            "cost_usd": 0.0,
        }
        self._cache: dict[str, _Response] = {}
        #: Per-sheet fallback notices, drained by ``extract_drawing_set``.
        self.warnings: list[str] = []

    # ----------------------------------------------------------------- request / response

    def _prompt(self, sheet: Sheet, wanted: list[str]) -> str:
        text = sheet.text.full_text.strip()
        if len(text) > 6000:
            text = text[:6000] + "\n[... text layer truncated ...]"
        wanted_text = ", ".join(wanted) if wanted else "(none - classify the sheet only)"
        return (
            f"Sheet {sheet.page_index + 1}: {sheet.width:g} x {sheet.height:g} "
            f"{sheet.coord_space.replace('_', ' ')}; the image is rendered at one pixel per unit.\n"
            f"Classify the sheet (kind, sheet number, title) and read these facts if the sheet "
            f"states them: {wanted_text}.\n"
            "Lengths in feet (convert feet-inches), areas in square feet, counts as integers, "
            "height_datum as grade|datum|unknown, adu_type as detached|attached|jadu, "
            "floor_area_by_level and units_by_habitable_rooms as objects.\n"
            f"Text layer of the sheet:\n{text or '(no text layer)'}"
        )

    def _request(self, sheet: Sheet, png: bytes, wanted: list[str]) -> dict[str, Any]:
        image = base64.standard_b64encode(png).decode("ascii")
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/png", "data": image},
                        },
                        {"type": "text", "text": self._prompt(sheet, wanted)},
                    ],
                }
            ],
            "output_config": {"format": {"type": "json_schema", "schema": RESPONSE_SCHEMA}},
        }

    def _parse(self, response: Any) -> _Response:
        if getattr(response, "stop_reason", None) == "refusal":
            raise VisionRefusal("model refused the sheet")
        text_blocks = [
            getattr(block, "text", None)
            for block in getattr(response, "content", []) or []
            if getattr(block, "type", None) == "text"
        ]
        text = "".join(t for t in text_blocks if t)
        if not text:
            raise VisionResponseError("no text block in the response")
        try:
            return _Response.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise VisionResponseError(str(exc)) from exc

    def _record_usage(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        inp = int(getattr(usage, "input_tokens", 0) or 0)
        out = int(getattr(usage, "output_tokens", 0) or 0)
        self._usage["input_tokens"] = int(self._usage["input_tokens"]) + inp
        self._usage["output_tokens"] = int(self._usage["output_tokens"]) + out
        self._usage["calls"] = int(self._usage["calls"]) + 1
        price_in, price_out = PRICE_PER_MTOK.get(self.model or "", (0.0, 0.0))
        self._usage["cost_usd"] = round(
            float(self._usage["cost_usd"]) + (inp * price_in + out * price_out) / 1_000_000, 6
        )

    def _call(self, sheet: Sheet, png: bytes, wanted: list[str]) -> _Response:
        """One Messages API call per (sheet, wanted) pair; raises on any failure."""
        digest = hashlib.sha1(png).hexdigest()
        cache_key = f"{sheet.page_index}:{digest}:{','.join(sorted(wanted))}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        response = self._client.messages.create(**self._request(sheet, png, wanted))
        parsed = self._parse(response)
        self._record_usage(response)
        self._cache[cache_key] = parsed
        return parsed

    def _fall_back(self, sheet: Sheet, exc: BaseException) -> None:
        self.warnings.append(
            f"vision backend unavailable for page {sheet.page_index + 1} "
            f"({type(exc).__name__}); deterministic heuristics used"
        )

    # ----------------------------------------------------------------- protocol

    def classify(self, sheet: Sheet, png: bytes) -> SheetClassification:
        """Vision classification, or the heuristic result when the call fails."""
        try:
            parsed = self._call(sheet, png, [])
        except (
            anthropic.APIError,
            TimeoutError,
            VisionRefusal,
            VisionResponseError,
            AttributeError,
            TypeError,
        ) as exc:
            self._fall_back(sheet, exc)
            return self._fallback.classify(sheet, png)
        out = parsed.sheet
        return SheetClassification(
            kind=out.kind,
            confidence=_clamp(out.confidence),
            title=out.title,
            sheet_number=out.sheet_number,
        )

    def read_facts(self, sheet: Sheet, png: bytes, wanted: list[str]) -> list[VisionFactCandidate]:
        """Vision fact candidates (confidence <= 0.9), or the heuristic ones when the call fails."""
        if not wanted:
            return []
        try:
            parsed = self._call(sheet, png, list(wanted))
        except (
            anthropic.APIError,
            TimeoutError,
            VisionRefusal,
            VisionResponseError,
            AttributeError,
            TypeError,
        ) as exc:
            self._fall_back(sheet, exc)
            return self._fallback.read_facts(sheet, png, wanted)
        wanted_set = set(wanted)
        out: list[VisionFactCandidate] = []
        for fact in parsed.facts:
            if fact.key not in wanted_set or fact.value is None:
                continue
            bbox = fact.bbox if fact.bbox and len(fact.bbox) == 4 else None
            out.append(
                VisionFactCandidate(
                    key=fact.key,
                    value=fact.value,
                    unit=fact.unit,
                    confidence=_clamp(fact.confidence),
                    bbox=bbox,
                    raw_text=fact.raw_text,
                )
            )
        return out

    def usage(self) -> dict[str, int | float]:
        """Accumulated usage of successful calls only."""
        return dict(self._usage)


def get_backend(
    mode: Literal["auto", "deterministic", "claude"],
    *,
    api_key: str | None,
    model: str = DEFAULT_VISION_MODEL,
) -> DeterministicBackend | ClaudeVisionBackend:
    """Resolve the backend for ``mode``: ``auto`` is ``claude`` when ``api_key`` is set."""
    mode = (mode or "auto").lower()  # type: ignore[assignment]
    if mode not in {"auto", "deterministic", "claude"}:
        raise ValueError(f"unknown vision backend mode {mode!r}")
    key = (api_key or "").strip()
    if mode == "deterministic" or (mode == "auto" and not key):
        return DeterministicBackend()
    if not key:
        raise ValueError("vision backend 'claude' requires an Anthropic API key")
    return ClaudeVisionBackend(api_key=key, model=model or DEFAULT_VISION_MODEL)


__all__ = [
    "DEFAULT_VISION_MODEL",
    "MAX_VISION_CONFIDENCE",
    "RESPONSE_SCHEMA",
    "SYSTEM_PROMPT",
    "ClaudeVisionBackend",
    "VisionRefusal",
    "VisionResponseError",
    "get_backend",
]
