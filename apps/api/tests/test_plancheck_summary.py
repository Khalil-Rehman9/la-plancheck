"""Plan-check summary writers: Claude Agent SDK (monkeypatched ``query``) and the template."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import claude_agent_sdk
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock
from lapc_api_testhelpers import make_settings

from lapc_api.agent.plancheck_prompts import (
    PLANCHECK_SECTION_HEADINGS,
    PLANCHECK_SYSTEM_PROMPT,
    build_plancheck_prompt,
    plancheck_facts,
)
from lapc_api.agent.plancheck_summary import (
    ClaudeAgentPlanCheckSummaryWriter,
    TemplatePlanCheckSummaryWriter,
    build_plancheck_options,
    check_plancheck_summary,
    select_plancheck_writer,
    usage_from_result,
)
from lapc_api.agent.plancheck_tools import (
    ALLOWED_TOOLS,
    TOOL_NAMES,
    PlanCheckToolContext,
    create_plancheck_server,
    create_plancheck_tools,
    get_fact_payload,
    get_finding_payload,
    list_findings_payload,
    list_sheets_payload,
)
from lapc_api.agent.prompts import FORBIDDEN_WORDS
from lapc_api.schemas import PLANCHECK_DISCLAIMER, PlanCheckReport
from lapc_api.services.feasibility import ReportContext
from lapc_api.settings import Settings

GOOD = (
    "## What the drawings show\n\nA two-story single-family dwelling of 6,850 sq ft (LAMC 12.08 C.5), see A-0.\n\n"
    "## Findings\n\n- Height 34.5 ft exceeds 33 ft (LAMC 12.21.1 A.1), see A-3.\n\n"
    "## Next steps\n\n1. Dimension the rear yard on A-1.\n\n" + PLANCHECK_DISCLAIMER
)


def _result(
    text: str | None,
    *,
    is_error: bool = False,
    usage: dict[str, Any] | None = None,
    cost: float | None = None,
) -> ResultMessage:
    return ResultMessage(
        subtype="success" if not is_error else "error_during_execution",
        duration_ms=10,
        duration_api_ms=5,
        is_error=is_error,
        num_turns=2,
        session_id="s",
        result=text,
        errors=["boom"] if is_error else None,
        usage=usage,
        total_cost_usd=cost,
    )


class FakeQuery:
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


@pytest.fixture(scope="module")
def report(sample_report: dict[str, Any]) -> PlanCheckReport:
    return PlanCheckReport.model_validate(sample_report)


@pytest.fixture
def key_settings() -> Settings:
    return make_settings(anthropic_api_key="sk-ant-test", summary_model="claude-opus-5-5")


async def test_template_writer_sections_and_disclaimer(report: PlanCheckReport) -> None:
    outcome = await TemplatePlanCheckSummaryWriter().write(report)
    text = outcome.section.text
    for heading in PLANCHECK_SECTION_HEADINGS:
        assert f"## {heading}" in text
    assert text.rstrip().endswith(PLANCHECK_DISCLAIMER)
    assert outcome.section.generated_by == "template" and outcome.section.model is None
    assert outcome.usage.input_tokens == 0 and outcome.usage.cost_usd == 0.0
    assert check_plancheck_summary(text) == []
    assert (
        "LAMC 12.08 C.2" in outcome.section.citations
        and "LAMC 12.21.1 A.1" in outcome.section.citations
    )
    assert "A-1" in text and "A-3" in text and "Not read" in text and "Rear setback" in text
    assert "Totals: 2 fail, 1 needs info, 5 pass, 1 not applicable" in text
    assert "These are not findings" in text
    assert not any(w in text.lower().split() for w in FORBIDDEN_WORDS)


async def test_claude_writer_happy_path_captures_usage(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    report: PlanCheckReport,
) -> None:
    fake = FakeQuery(
        [
            AssistantMessage(
                content=[
                    ToolUseBlock(
                        id="t1", name="mcp__lapc_plancheck__list_findings", input={"status": "fail"}
                    )
                ],
                model="claude-opus-5-5-20260101",
            ),
            AssistantMessage(content=[TextBlock(text=GOOD)], model="claude-opus-5-5-20260101"),
            _result(
                GOOD,
                usage={"input_tokens": 1200, "output_tokens": 310, "cache_read_input_tokens": 50},
                cost=0.0123,
            ),
        ]
    )
    monkeypatch.setattr(claude_agent_sdk, "query", fake)
    writer = ClaudeAgentPlanCheckSummaryWriter(key_settings, ctx.pack)
    copy = report.model_copy(deep=True)
    outcome = await writer.write(copy)
    assert outcome.section.generated_by == "claude_agent_sdk"
    assert outcome.section.model == "claude-opus-5-5-20260101"
    assert outcome.section.text == GOOD and outcome.section.tool_calls == ["list_findings"]
    assert outcome.section.citations == ["LAMC 12.08 C.5", "LAMC 12.21.1 A.1"]
    assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (1200, 310)
    assert outcome.usage.cost_usd == 0.0123 and outcome.usage.model == "claude-opus-5-5-20260101"
    assert copy.warnings == report.warnings
    call = fake.calls[0]
    assert call["prompt"] == build_plancheck_prompt(report)
    options = call["options"]
    assert options.system_prompt == PLANCHECK_SYSTEM_PROMPT and options.max_turns == 8
    assert options.permission_mode == "bypassPermissions" and options.tools == []
    assert (
        options.allowed_tools == ALLOWED_TOOLS == [f"mcp__lapc_plancheck__{n}" for n in TOOL_NAMES]
    )
    assert options.env == {"ANTHROPIC_API_KEY": "sk-ant-test"}
    assert options.mcp_servers["lapc_plancheck"]["type"] == "sdk"


async def test_claude_writer_appends_missing_disclaimer(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    report: PlanCheckReport,
) -> None:
    text = GOOD.replace(PLANCHECK_DISCLAIMER, "").rstrip()
    monkeypatch.setattr(claude_agent_sdk, "query", FakeQuery([_result(text)]))
    outcome = await ClaudeAgentPlanCheckSummaryWriter(key_settings, ctx.pack).write(
        report.model_copy(deep=True)
    )
    assert outcome.section.generated_by == "claude_agent_sdk"
    assert outcome.section.text.endswith(PLANCHECK_DISCLAIMER)
    assert outcome.usage.input_tokens == 0 and outcome.usage.model == "claude-opus-5-5"


@pytest.mark.parametrize(
    ("messages", "fragment"),
    [
        (RuntimeError("CLI not found"), "RuntimeError: CLI not found"),
        ([_result(None, is_error=True)], "boom"),
        ([_result(None)], "no result text"),
        ([_result(GOOD.replace("exceeds 33 ft", "is approved"))], "forbidden wording: approved"),
        ([_result("## Findings\n\nonly one heading")], "missing section(s)"),
    ],
)
async def test_claude_writer_falls_back_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    report: PlanCheckReport,
    messages: Any,
    fragment: str,
) -> None:
    monkeypatch.setattr(claude_agent_sdk, "query", FakeQuery(messages))
    copy = report.model_copy(deep=True)
    outcome = await ClaudeAgentPlanCheckSummaryWriter(key_settings, ctx.pack).write(copy)
    assert outcome.section.generated_by == "template" and outcome.section.model is None
    assert outcome.section.text.endswith(PLANCHECK_DISCLAIMER)
    added = [w for w in copy.warnings if w not in report.warnings]
    assert len(added) == 1 and "Claude summary unavailable" in added[0] and fragment in added[0]


async def test_claude_writer_timeout(
    monkeypatch: pytest.MonkeyPatch,
    key_settings: Settings,
    ctx: ReportContext,
    report: PlanCheckReport,
) -> None:
    import asyncio

    async def slow(*, prompt: str, options: Any = None) -> AsyncIterator[Any]:
        await asyncio.sleep(5)
        yield _result(GOOD)

    monkeypatch.setattr(claude_agent_sdk, "query", slow)
    writer = ClaudeAgentPlanCheckSummaryWriter(key_settings, ctx.pack, timeout_s=0.05)
    copy = report.model_copy(deep=True)
    outcome = await writer.write(copy)
    assert outcome.section.generated_by == "template"
    assert any("TimeoutError" in w for w in copy.warnings)


def test_writer_selection_and_options(
    key_settings: Settings, settings: Settings, ctx: ReportContext, report: PlanCheckReport
) -> None:
    assert select_plancheck_writer(settings, ctx.pack).name == "template"
    assert select_plancheck_writer(key_settings, ctx.pack).name == "claude_agent_sdk"
    with pytest.raises(ValueError):
        ClaudeAgentPlanCheckSummaryWriter(settings, ctx.pack)
    server = create_plancheck_server(PlanCheckToolContext(report=report, pack=ctx.pack))
    options = build_plancheck_options(key_settings, server, "k")
    assert options.mcp_servers["lapc_plancheck"] is server and options.model == "claude-opus-5-5"
    assert usage_from_result(None, "m").model == "m"
    assert (
        usage_from_result(_result("x", usage={"input_tokens": 3}, cost=None), "m").cost_usd == 0.0
    )


def test_prompt_contents(report: PlanCheckReport) -> None:
    facts = plancheck_facts(report)
    assert facts["zone_string"] == "R1-1" and facts["assessor_lot_area_sqft"] == 39005.8
    assert (
        facts["findings"][3]["status"] == "fail"
        and "A-1 (SITE PLAN)" in facts["findings"][3]["sheets"]
    )
    assert facts["facts"][0]["key"] == "lot_area_sqft"
    assert facts["commonly_cited"][0]["citation"].startswith("LAMC")
    prompt = build_plancheck_prompt(report)
    assert "do not re-decide" in prompt and "34.5" in prompt
    assert "never re-decide" in PLANCHECK_SYSTEM_PROMPT.lower()
    assert PLANCHECK_DISCLAIMER in PLANCHECK_SYSTEM_PROMPT


async def test_tools_payloads(ctx: ReportContext, report: PlanCheckReport) -> None:
    tool_ctx = PlanCheckToolContext(report=report, pack=ctx.pack)
    tools = {t.name: t for t in create_plancheck_tools(tool_ctx)}
    assert tuple(tools) == TOOL_NAMES
    assert tools["list_findings"].input_schema == {"status": str}
    assert tools["list_sheets"].input_schema == {}

    fails = json.loads(
        (await tools["list_findings"].handler({"status": "fail"}))["content"][0]["text"]
    )
    assert fails["count"] == 2 and [f["finding_id"] for f in fails["findings"]] == [
        "f-004",
        "f-007",
    ]
    assert list_findings_payload(tool_ctx, None)["count"] == 9
    assert fails["findings"][0]["citation"] == "LAMC 12.08 C.2"
    assert "bbox" not in fails["findings"][0]["sheet_refs"][0]

    one = json.loads(
        (await tools["get_finding"].handler({"finding_id": "f-005"}))["content"][0]["text"]
    )
    assert one["status"] == "needs_info" and one["fact_keys"][0] == "rear_setback_ft"
    assert (await tools["get_finding"].handler({"finding_id": "f-999"})).get("is_error") is True
    assert get_finding_payload(tool_ctx, "f-999") is None

    fact = json.loads(
        (await tools["get_fact"].handler({"key": "rear_setback_ft"}))["content"][0]["text"]
    )
    assert (
        fact["status"] == "needs_info"
        and fact["value"] is None
        and fact["sources"][0]["sheet_number"] == "A-1"
    )
    assert get_fact_payload(tool_ctx, "nope") is None
    assert (await tools["get_fact"].handler({"key": "nope"})).get("is_error") is True

    sheets = json.loads((await tools["list_sheets"].handler({}))["content"][0]["text"])
    assert sheets["page_count"] == 4 and [s["markups"] for s in sheets["sheets"]] == [6, 4, 0, 2]
    assert list_sheets_payload(tool_ctx)["sheets"][1]["kind"] == "site_plan"

    rule = json.loads(
        (await tools["explain_rule"].handler({"rule_id": "r1.side_yard"}))["content"][0]["text"]
    )
    assert rule["rule_id"] == "r1.side_yard" and rule["citation"].startswith("LAMC")
    assert (await tools["explain_rule"].handler({"rule_id": "x"})).get("is_error") is True
