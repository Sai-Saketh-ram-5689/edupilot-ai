"""MCP integration tests: real subprocess servers, real stdio JSON-RPC, real SQLite."""

from __future__ import annotations

import pytest

from backend.db import models as m
from backend.db.session import session_scope
from backend.mcp_client.hub import MCPHub, current_event_sink

pytestmark = pytest.mark.anyio


async def test_discovery_and_call_round_trip():
    events: list[dict] = []

    async def sink(evt: dict) -> None:
        events.append(evt)

    async with MCPHub() as hub:
        names = {t.name for t in hub.tools(["analytics"])}
        assert {"filter_students", "calculate_class_statistics", "compare_exams"} <= names
        schema = hub.find_tool("filter_students").input_schema
        assert "below_pct" in schema["properties"]

        token = current_event_sink.set(sink)
        try:
            res = await hub.call("analytics", "filter_students", {"subject": "Physics", "below_pct": 40})
        finally:
            current_event_sink.reset(token)

    assert res.ok, res.error
    data = res.structured["data"]
    assert data["count"] == len(data["students"]) > 0
    assert res.structured["context_updates"]["selected_student_ids"]
    assert [e["type"] for e in events] == ["tool_started", "tool_finished"]
    with session_scope() as s:
        assert s.query(m.ToolCallLog).filter_by(tool="filter_students").count() >= 1


async def test_validation_and_domain_errors_reach_the_client():
    async with MCPHub() as hub:
        bad_range = await hub.call("analytics", "filter_students", {"subject": "Physics", "below_pct": 140})
        unknown_exam = await hub.call("analytics", "filter_students", {"exam_id": "EXM-NOPE", "below_pct": 40})
        missing_tool = await hub.call("analytics", "drop_database", {})
    assert not bad_range.ok and "less than or equal to 100" in bad_range.error
    assert not unknown_exam.ok and "Unknown exam_id" in unknown_exam.error
    assert not missing_tool.ok and "not available" in missing_tool.error
