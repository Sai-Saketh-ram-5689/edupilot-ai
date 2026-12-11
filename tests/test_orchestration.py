"""Orchestration tests with a SCRIPTED chat model (test double, not an AI).

The LLM is the only fake part: the LangGraph supervisor, specialist loop, MCP
servers (real stdio subprocesses), context reducer and SQLite are all real. This
lets us test planning -> delegation -> tool execution -> memory deterministically
and for free. Live-model behaviour is measured separately by the eval suite.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.llm import UsageTracker
from backend.agents.specialist import RunRuntime
from backend.agents.supervisor import build_graph
from backend.mcp_client.hub import MCPHub, current_event_sink

pytestmark = pytest.mark.anyio
_ids = itertools.count()


class ScriptedChatModel(BaseChatModel):
    """Returns pre-written AIMessages in order and records the prompts it saw."""

    script: list[AIMessage]
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-test-double"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:  # noqa: ARG002
        return self

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kw: Any) -> ChatResult:
        self.seen.append(messages)
        msg = self.script.pop(0)
        return ChatResult(generations=[ChatGeneration(message=msg)])


def tool_call(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{next(_ids)}"}],
                     usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110})


def plan(steps: list[dict[str, str]], intent: str = "workflow", reply: str | None = None) -> AIMessage:
    return tool_call("Plan", {"intent": intent, "steps": steps, "reply": reply})


def answer(text: str) -> AIMessage:
    return AIMessage(content=text, usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70})


async def run_turn(graph, hub, llm, text: str, thread: str) -> tuple[dict, list[dict], RunRuntime]:
    events: list[dict] = []

    async def sink(e: dict) -> None:
        events.append(e)

    token = current_event_sink.set(sink)
    try:
        rt = RunRuntime(hub=hub, llm=llm, usage=UsageTracker(model="scripted"), emit=sink,
                        conversation_id=thread, run_id="test")
        state = await graph.ainvoke({"messages": [HumanMessage(text)]},
                                    {"configurable": {"thread_id": thread}}, context=rt)
    finally:
        current_event_sink.reset(token)
    return state, events, rt


async def test_two_turn_conversation_uses_context():
    llm = ScriptedChatModel(script=[
        # turn 1: plan -> analytics agent calls filter_students -> answers
        plan([{"agent": "analytics", "instruction": "Physics students below 40%"}]),
        tool_call("filter_students", {"subject": "Physics", "below_pct": 40}),
        answer("20 students are below 40%."),
        # turn 2: follow-up narrows the SELECTED group via the @selected reference
        plan([{"agent": "analytics", "instruction": "Only Section B of the selected students"}]),
        tool_call("filter_students", {"exam_id": "EXM-PHY10-MID", "student_ids": ["@selected"], "class_ids": ["B"]}),
        answer("11 of them are in 10-B."),
    ])
    async with MCPHub() as hub:
        graph = build_graph(checkpointer=InMemorySaver())
        s1, ev1, rt1 = await run_turn(graph, hub, llm, "Show Physics students below 40%", "t1")
        first_selection = s1["context"]["selected_student_ids"]
        s2, ev2, _ = await run_turn(graph, hub, llm, "Show only Section B", "t1")

    assert len(first_selection) == 20
    second = s2["context"]["selected_student_ids"]
    assert 0 < len(second) < len(first_selection) and set(second) <= set(first_selection)
    # the host expanded "@selected" into the real ID list before calling MCP
    started = [e for e in ev2 if e["type"] == "tool_started"][0]
    assert "@selected" not in str(started["arguments"]) and started["arguments"]["student_ids"][0].startswith("S")
    # memory: the planner of turn 2 saw turn 1's transcript
    planner_prompt_turn2 = llm.seen[3]
    assert any("below 40%" in str(m.content) for m in planner_prompt_turn2)
    assert s2["messages"][-1].content == "11 of them are in 10-B."
    assert [e["type"] for e in ev1].count("card") == 1
    assert rt1.usage.calls == 3


async def test_clarify_and_unknown_agent_are_handled():
    llm = ScriptedChatModel(script=[
        plan([], intent="clarify", reply="Which subject and exam do you mean?"),
        plan([{"agent": "does_not_exist", "instruction": "x"}]),
    ])
    async with MCPHub() as hub:
        graph = build_graph(checkpointer=InMemorySaver())
        s1, _, _ = await run_turn(graph, hub, llm, "Analyse the results", "t2")
        s2, _, _ = await run_turn(graph, hub, llm, "Do something odd", "t2")
    assert s1["messages"][-1].content == "Which subject and exam do you mean?"
    assert "What would you like to do" in s2["messages"][-1].content  # unknown agent dropped -> safe fallback


async def test_tool_errors_are_fed_back_to_the_model():
    llm = ScriptedChatModel(script=[
        plan([{"agent": "analytics", "instruction": "stats for exam X"}]),
        tool_call("calculate_class_statistics", {"exam_id": "EXM-DOES-NOT-EXIST"}),
        tool_call("calculate_class_statistics", {"subject": "Physics"}),  # model self-corrects
        answer("Average is reported above."),
    ])
    async with MCPHub() as hub:
        graph = build_graph(checkpointer=InMemorySaver())
        _, events, _ = await run_turn(graph, hub, llm, "stats", "t3")
    statuses = [e["status"] for e in events if e["type"] == "tool_finished"]
    assert statuses == ["error", "ok"]
    retry_prompt = llm.seen[2]
    assert "Unknown exam_id" in str(retry_prompt[-1].content)


async def test_long_literal_id_lists_are_blocked_until_model_uses_selected():
    many = [f"S{i:04d}" for i in range(1, 21)]
    llm = ScriptedChatModel(script=[
        plan([{"agent": "analytics", "instruction": "below 40%"}]),
        tool_call("filter_students", {"subject": "Physics", "below_pct": 40}),
        answer("ok"),
        plan([{"agent": "analytics", "instruction": "narrow to 10-B"}]),
        tool_call("filter_students", {"exam_id": "EXM-PHY10-MID", "student_ids": many, "class_ids": ["10-B"]}),
        tool_call("filter_students", {"exam_id": "EXM-PHY10-MID", "student_ids": ["@selected"], "class_ids": ["10-B"]}),
        answer("narrowed"),
    ])
    async with MCPHub() as hub:
        graph = build_graph(checkpointer=InMemorySaver())
        await run_turn(graph, hub, llm, "below 40", "t4")
        _, events, _ = await run_turn(graph, hub, llm, "only B", "t4")
    assert [e["type"] for e in events].count("guard_blocked") == 1
    assert "@selected" in str(llm.seen[5][-1].content)  # the guard's message was shown to the model
    assert [e["status"] for e in events if e["type"] == "tool_finished"] == ["ok"]
