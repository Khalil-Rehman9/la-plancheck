"""Claude Agent SDK summary writer (contract section 4) and its deterministic fallback."""

from __future__ import annotations

from .prompts import SECTION_HEADINGS, SYSTEM_PROMPT, build_user_prompt
from .summary import (
    ClaudeAgentSummaryWriter,
    SummaryError,
    SummaryWriter,
    TemplateSummaryWriter,
    select_summary_writer,
    write_summary,
)
from .tools import (
    ALLOWED_TOOLS,
    TOOL_NAMES,
    ReportToolContext,
    create_report_server,
    create_report_tools,
)

__all__ = [
    "ALLOWED_TOOLS",
    "SECTION_HEADINGS",
    "SYSTEM_PROMPT",
    "TOOL_NAMES",
    "ClaudeAgentSummaryWriter",
    "ReportToolContext",
    "SummaryError",
    "SummaryWriter",
    "TemplateSummaryWriter",
    "build_user_prompt",
    "create_report_server",
    "create_report_tools",
    "select_summary_writer",
    "write_summary",
]
