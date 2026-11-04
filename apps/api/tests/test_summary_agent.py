"""ClaudeAgentSummaryWriter with ``claude_agent_sdk.query`` monkeypatched, plus the tools."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import claude_agent_sdk
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock
from lapc_api_testhelpers import make_settings

from lapc_api.agent.prompts import SYSTEM_PROMPT, build_user_prompt
from lapc_api.agent.summary import (
    ClaudeAgentSummaryWriter,
    SummaryError,
    build_options,
    select_summary_writer,
    write_summary,
)
from lapc_api.agent.tools import (
    ALLOWED_TOOLS,
    TOOL_NAMES,
    ReportToolContext,
    create_report_server,
    create_report_tools,
    explain_rule_payload,
    lookup_parcel_payload,
    zoning_rules_payload,
)
from lapc_api.schemas import DISCLAIMER, FeasibilityReport
from lapc_api.services.feasibility import ReportContext
from lapc_api.settings import Settings

GOOD_SUMMARY = (
    "## What you can build\n\nOne single-family dwelling (LAMC 12.08 A) up to 33 ft (LAMC 12.21.1 A.1).\n\n"
    "## Constraints and overlays\n\nThe lot is in the Windsor Square HPOZ (LAMC 12.20.3).\n\n"
    "## Next steps\n\nConfirm on ZIMAS.\n\n" + DISCLAIMER
)


def _result(text: str | None, *, is_error: bool = False) -> ResultMessage:
    return ResultMessage(
        subtype="success" if not is_error else "error_during_execution",
        duration_ms=10,
        duration_api_ms=5,
        is_error=is_error,
        num_turns=2,
        session_id="test-session",
        result=text,
        errors=["boom"] if is_error else None,
    )


def _assistant(*blocks: Any, model: str = "claude-opus-5-5-20260101") -> AssistantMessage:
    return AssistantMessage(content=list(blocks), model=model)


class FakeQuery:
    """Stands in for ``claude_agent_sdk.query``; records the call and replays ``messages``."""

    def __init__(self, messages: list[Any] | Exception) -> None:
        self.messages = messages
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *, prompt: str, options: Any = None, **_: Any) -> AsyncIterator[Any]:
        self.calls.append({"prompt": prompt, "options": options})
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        if isinstance(self.messages, Exception):
            raise self.messages
        for message in self.messages:
            yield message


@pytest.fixture
def key_settings() -> Settings:
    return make_settings(anthropic_api_key="sk-ant-test-key", summary_model="claude-opus-5-5")


@pytest.fixture
def writer(key_settings: Settings, ctx: ReportContext) -> ClaudeAgentSummaryWriter:
    return ClaudeAgentSummaryWriter(key_settings, ctx.pack)


async def test_agent_summary_happy_path(
    monkeypatch: pytest.MonkeyPatch,
    writer: ClaudeAgentSummaryWriter,
    getty_report: FeasibilityReport,
) -> None:
    fake = FakeQuery(
        [
            _assistant(
                ToolUseBlock(
                    id="t1", name="mcp__lapc__lookup_parcel", input={"address_or_apn": "x"}
                )
            ),
            _assistant(
                ToolUseBlock(
                    id="t2",
                    name="mcp__lapc__get_zoning_rules",
                    input={"zone_string": "R1-1", "hillside": False},
                ),
                TextBlock(text="thinking aloud"),
            ),
            _assistant(TextBlock(text=GOOD_SUMMARY)),
            _result(GOOD_SUMMARY),
        ]
    )
    monkeypatch.setattr(claude_agent_sdk, "query", fake)
    report = getty_report.model_copy(deep=True)

    section = await writer.write(report)

    assert section.generated_by == "claude_agent_sdk"
    assert section.model == "claude-opus-5-5-20260101"  # the model the SDK reported
    assert section.text == GOOD_SUMMARY
    assert section.tool_calls == ["lookup_parcel", "get_zoning_rules"]
    assert section.citations == ["LAMC 12.08 A", "LAMC 12.21.1 A.1", "LAMC 12.20.3"]
    assert report.warnings == getty_report.warnings  # no fallback warning

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["prompt"] == build_user_prompt(report)
    assert "R1-1" in call["prompt"]
    options = call["options"]
    assert options.model == "claude-opus-5-5"
    assert options.system_prompt == SYSTEM_PROMPT
    assert (
        options.allowed_tools
        == ALLOWED_TOOLS
        == [
            "mcp__lapc__lookup_parcel",
            "mcp__lapc__get_zoning_rules",
            "mcp__lapc__explain_rule",
        ]
    )
    assert options.tools == []
    assert options.permission_mode == "bypassPermissions"
    assert options.max_turns == 8
    assert options.env == {"ANTHROPIC_API_KEY": "sk-ant-test-key"}
    assert set(options.mcp_servers) == {"lapc"}
    assert options.mcp_servers["lapc"]["type"] == "sdk"
    assert options.mcp_servers["lapc"]["name"] == "lapc"


async def test_agent_summary_appends_missing_disclaimer(
    monkeypatch: pytest.MonkeyPatch,
    writer: ClaudeAgentSummaryWriter,
    getty_report: FeasibilityReport,
) -> None:
    text = GOOD_SUMMARY.replace(DISCLAIMER, "").rstrip()
    monkeypatch.setattr(
        claude_agent_sdk, "query", FakeQuery([_assistant(TextBlock(text=text)), _result(text)])
    )
    section = await writer.write(getty_report.model_copy(deep=True))
    assert section.generated_by == "claude_agent_sdk"
    assert section.text.endswith(DISCLAIMER)


@pytest.mark.parametrize(
    ("messages", "fragment"),
    [
        (RuntimeError("CLI not found"), "RuntimeError: CLI not found"),
        ([_result(None, is_error=True)], "boom"),
        ([_result(None)], "no result text"),
        (
            [
                _result(
                    "## What you can build\n\nThe plan is approved.\n\n## Constraints and overlays\n\n-\n\n## Next steps\n\n-"
                )
            ],
            "forbidden wording: approved",
        ),
        ([_result("Just one paragraph with no headings.")], "missing section(s)"),
    ],
)
async def test_agent_summary_falls_back_to_template(
    monkeypatch: pytest.MonkeyPatch,
    writer: ClaudeAgentSummaryWriter,
    getty_report: FeasibilityReport,
    messages: Any,
    fragment: str,
) -> None:
    monkeypatch.setattr(claude_agent_sdk, "query", FakeQuery(messages))
    report = getty_report.model_copy(deep=True)
    section = await writer.write(report)
    assert section.generated_by == "template"
    assert section.model is None
    assert section.tool_calls == []
    assert section.text.endswith(DISCLAIMER)
    added = [w for w in report.warnings if w not in getty_report.warnings]
    assert len(added) == 1 and "Claude summary unavailable" in added[0] and fragment in added[0]


async def test_agent_summary_timeout_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    getty_report: FeasibilityReport,
) -> None:
    import asyncio

    async def slow(*, prompt: str, options: Any = None) -> AsyncIterator[Any]:
        await asyncio.sleep(5)
        yield _result(GOOD_SUMMARY)

    monkeypatch.setattr(claude_agent_sdk, "query", slow)
    writer = ClaudeAgentSummaryWriter(key_settings, ctx.pack, timeout_s=0.05)
    report = getty_report.model_copy(deep=True)
    section = await writer.write(report)
    assert section.generated_by == "template"
    assert any("TimeoutError" in w for w in report.warnings)


def test_backend_selection(key_settings: Settings, settings: Settings, ctx: ReportContext) -> None:
    assert select_summary_writer(settings, ctx.pack).name == "template"
    assert select_summary_writer(key_settings, ctx.pack).name == "claude_agent_sdk"
    with pytest.raises(ValueError):
        ClaudeAgentSummaryWriter(settings, ctx.pack)


async def test_write_summary_uses_claude_writer_with_key(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    getty_report: FeasibilityReport,
) -> None:
    monkeypatch.setattr(claude_agent_sdk, "query", FakeQuery([_result(GOOD_SUMMARY)]))
    section = await write_summary(
        getty_report.model_copy(deep=True), settings=key_settings, pack=ctx.pack
    )
    assert section.generated_by == "claude_agent_sdk"
    assert section.model == "claude-opus-5-5"  # no AssistantMessage seen -> configured model


def test_build_options_shape(
    key_settings: Settings, ctx: ReportContext, getty_report: FeasibilityReport
) -> None:
    server = create_report_server(ReportToolContext(report=getty_report, pack=ctx.pack))
    options = build_options(key_settings, server, "k")
    assert options.mcp_servers["lapc"] is server
    assert options.model == key_settings.summary_model


# --------------------------------------------------------------------------- tools


def test_tools_are_registered_with_contract_names(
    ctx: ReportContext, getty_report: FeasibilityReport
) -> None:
    tools = create_report_tools(ReportToolContext(report=getty_report, pack=ctx.pack))
    assert tuple(t.name for t in tools) == TOOL_NAMES
    assert tools[1].input_schema == {"zone_string": str, "hillside": bool}
    server = create_report_server(ReportToolContext(report=getty_report, pack=ctx.pack))
    assert server["type"] == "sdk" and server["name"] == "lapc"


async def test_tool_handlers_return_text_content(
    ctx: ReportContext, getty_report: FeasibilityReport
) -> None:
    tools = {
        t.name: t
        for t in create_report_tools(ReportToolContext(report=getty_report, pack=ctx.pack))
    }
    parcel = await tools["lookup_parcel"].handler({"address_or_apn": getty_report.parcel.apn})
    payload = json.loads(parcel["content"][0]["text"])
    assert payload["parcel"]["apn"] == getty_report.parcel.apn
    assert "geometry" not in payload["parcel"]
    assert "note" not in payload

    other = await tools["lookup_parcel"].handler({"address_or_apn": "1 Elsewhere St"})
    assert "note" in json.loads(other["content"][0]["text"])

    rules = await tools["get_zoning_rules"].handler({"zone_string": "R1-1", "hillside": False})
    rules_payload = json.loads(rules["content"][0]["text"])
    assert rules_payload["source"] == "report"
    assert any(
        i["key"] == "max_height_ft" and i["citation"].startswith("LAMC")
        for i in rules_payload["items"]
    )

    hillside = await tools["get_zoning_rules"].handler({"zone_string": "R1-1", "hillside": True})
    assert json.loads(hillside["content"][0]["text"])["source"] == "rule_pack"

    rule_id = getty_report.envelope.items[0].rule_id
    explained = await tools["explain_rule"].handler({"rule_id": rule_id})
    explained_payload = json.loads(explained["content"][0]["text"])
    assert explained_payload["rule_id"] == rule_id and explained_payload["citation"].startswith(
        "LAMC"
    )
    assert explained_payload["explanation"]

    unknown = await tools["explain_rule"].handler({"rule_id": "nope"})
    assert unknown.get("is_error") is True


def test_tool_payload_helpers(ctx: ReportContext, ennis_report: FeasibilityReport) -> None:
    tool_ctx = ReportToolContext(report=ennis_report, pack=ctx.pack)
    assert zoning_rules_payload(tool_ctx, "R1-1", True)["source"] == "report"  # Ennis is hillside
    assert zoning_rules_payload(tool_ctx, "RS-1", False)["zone_class"] == "RS"
    assert explain_rule_payload(tool_ctx, "missing.rule") is None
    parcel = lookup_parcel_payload(tool_ctx, ennis_report.input.address or "")
    assert {f["key"] for f in parcel["flags_yes"]} >= {
        "hillside_area",
        "vhfhsz",
        "historic_resource",
    }


def test_summary_error_is_runtime_error() -> None:
    assert issubclass(SummaryError, RuntimeError)
