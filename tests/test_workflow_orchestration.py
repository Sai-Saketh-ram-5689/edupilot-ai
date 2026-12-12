"""End-to-end workflow orchestration with a scripted LLM (test double).

Real: LangGraph supervisor, specialist loop, host-side skills, all six MCP servers
(stdio subprocesses), SQLite, PDFs. Scripted: only the model's replies.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from backend.agents.supervisor import build_graph
from backend.db import models as m
from backend.db.session import session_scope
from backend.mcp_client.hub import MCPHub
from backend.services import assessment
from tests.test_orchestration import (
    ScriptedChatModel,
    answer,
    plan,
    run_turn,
    tool_call,
)

pytestmark = pytest.mark.anyio


class FailingScriptedModel(ScriptedChatModel):
    """Scripted model whose script may contain exceptions (simulated provider outage)."""

    script: list[Any]

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kw: Any) -> ChatResult:
        nxt = self.script[0]
        if isinstance(nxt, Exception):
            self.script.pop(0)
            raise nxt
        return super()._generate(messages, stop, run_manager, **kw)


@pytest.fixture(scope="module")
async def hub():
    async with MCPHub() as h:
        yield h


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


async def test_internal_tools_are_hidden_from_agents(hub):
    agent_tools = {t.name for t in hub.tools(["coordination", "evaluation", "learning", "assessment"])}
    all_tools = {t.name for t in hub.tools(["coordination", "evaluation", "learning", "assessment"], for_agents=False)}
    assert "execute_approved_action" not in agent_tools and "execute_approved_action" in all_tools
    assert {"create_worksheets", "save_question_paper", "record_rubric_scores"} <= all_tools - agent_tools
    assert {s["name"] for s in hub.status()["servers"] if s["status"] == "connected"} == {
        "analytics", "documents", "learning", "coordination", "assessment", "evaluation"}


async def test_cross_workflow_analytics_learning_coordination(hub):
    # Start from a calendar without remedial classes booked by earlier tests: an existing booking for these
    # students correctly makes propose_remedial_session warn instead of proposing (tested in test_audit_fixes).
    with session_scope() as s:
        for e in s.scalars(select(m.CalendarEvent).where(m.CalendarEvent.event_type == "remedial")).all():
            e.status = "cancelled"
    llm = ScriptedChatModel(script=[
        plan([{"agent": "analytics", "instruction": "Select Physics students below 40% in the latest exam."},
              {"agent": "learning", "instruction": "Generate worksheets for the selected students."},
              {"agent": "coordinator", "instruction": "Propose a remedial class next week for the selected students."}]),
        tool_call("filter_students", {"subject": "Physics", "below_pct": 40, "class_ids": ["10-B"]}),
        answer("11 students selected."),
        tool_call("generate_worksheets", {"student_ids": ["@selected"]}),
        tool_call("_Notes", {"notes": [{"student_id": "S0056", "note": "Focus on your weakest topic first today."}]}),
        answer("Worksheets created."),
        tool_call("propose_remedial_session", {"student_ids": ["@selected"], "subject": "Physics"}),
        answer("Class proposed, awaiting approval."),
        answer("Summary: selected, worksheets, proposal pending."),
    ], seen=[])
    graph = build_graph(checkpointer=InMemorySaver())
    state, events, rt = await run_turn(graph, hub, llm, "Analyse..., worksheets, schedule next week", "t-xw")
    ctx = state["context"]
    assert len(ctx["selected_student_ids"]) == 11 and ctx["worksheet_batch_id"]
    skill_done = [e for e in events if e["type"] == "skill_finished"]
    assert skill_done and skill_done[0]["status"] == "ok"
    tools = [(e["server"], e["tool"], e["status"]) for e in events if e["type"] == "tool_finished"]
    assert ("learning", "create_worksheets", "ok") in tools
    assert ("documents", "retrieve_academic_content", "ok") in tools
    assert ("coordination", "propose_remedial_session", "ok") in tools
    assert any(e["type"] == "llm_call" and e["purpose"].startswith("LLM step") for e in events)
    with session_scope() as s:
        pending = s.scalars(select(m.Approval).where(m.Approval.conversation_id == "t-xw",
                                                     m.Approval.status == "pending")).all()
        assert {a.action_type for a in pending} == {"schedule_session", "send_notifications"}
        ws = s.scalars(select(m.Worksheet).where(m.Worksheet.batch_id == ctx["worksheet_batch_id"])).all()
        assert len(ws) == 11
        note_sources = {w.content["note_source"] for w in ws}
        assert note_sources == {"ai", "template"}  # one accepted AI note, the rest fall back honestly
    assert {c["display"] for c in rt.cards} >= {"student_table", "worksheets", "approvals"}


async def test_boundary_students_reach_the_reply_guard(hub):
    """The filter tool's 'exactly 40%' students flow through the specialist to finalise_reply, which rewrites
    the wording a real model used ("keeping 2 at the 40% threshold")."""
    llm = ScriptedChatModel(script=[
        plan([{"agent": "analytics", "instruction": "Select students below 40% in EXM-PHY10-MID."}]),
        tool_call("filter_students", {"exam_id": "EXM-PHY10-MID", "below_pct": 40}),
        answer("20 students scored below 40%, excluding 3 absent students and keeping 2 at the 40% threshold."),
    ], seen=[])
    graph = build_graph(checkpointer=InMemorySaver())
    state, _, _ = await run_turn(graph, hub, llm, "Students below 40% in the mid-term", "t-boundary")
    reply = str(state["messages"][-1].content)
    assert "keeping" not in reply
    assert "leaving out 2 who scored exactly 40%" in reply


async def test_provider_outage_preserves_completed_steps(hub):
    llm = FailingScriptedModel(script=[
        plan([{"agent": "analytics", "instruction": "Select Physics students below 35%."},
              {"agent": "learning", "instruction": "Generate worksheets for them."},
              {"agent": "coordinator", "instruction": "Propose a class."}]),
        tool_call("filter_students", {"subject": "Physics", "below_pct": 35}),
        answer("Selected."),
        RuntimeError("503 UNAVAILABLE: model overloaded"),  # learning agent's first LLM call fails
        RuntimeError("503 UNAVAILABLE: model overloaded"),  # the summary call fails too
    ], seen=[])
    graph = build_graph(checkpointer=InMemorySaver())
    state, events, _ = await run_turn(graph, hub, llm, "below 35%, worksheets, class", "t-outage")
    assert state["context"]["selected_student_ids"], "completed analytics work is kept"
    assert any(e["type"] == "step_skipped" and e["agent"] == "coordinator" for e in events)
    final = state["messages"][-1].content
    assert "not completed" in final and "skipped" in final.lower()
    with session_scope() as s:
        assert not s.scalars(select(m.Approval).where(m.Approval.conversation_id == "t-outage")).first()


def _questions_for(slots: list[dict[str, Any]], broken_rubric: int | None = None) -> list[dict[str, Any]]:
    out = []
    for s in slots:
        i = s["number"]
        q: dict[str, Any] = {"number": i, "text": f"Explain kappa{i} lambda{i} sigma{i} theta{i} in an electric circuit.",
                             "source_chunk_ids": [1]}
        if s["qtype"] == "mcq":
            q |= {"options": [f"opt{i}a", f"opt{i}b", f"opt{i}c", f"opt{i}d"], "correct_option": "C"}
        else:
            marks = s["marks"] if i != broken_rubric else s["marks"] + 2
            q |= {"answer_key": f"Model answer for kappa{i} with enough detail to grade.",
                  "rubric": [{"criterion": "idea", "marks": marks - 1}, {"criterion": "units", "marks": 1}]}
        out.append(q)
    return out


async def test_question_paper_skill_validates_and_repairs(hub):
    bp = assessment.build_blueprint("Physics", ["Electricity"], 20, "balanced")  # same deterministic blueprint
    by_type = {t: [s for s in bp["slots"] if s["qtype"] == t] for t in ("mcq", "short", "long")}
    bad_number = by_type["short"][0]["number"]
    llm = ScriptedChatModel(script=[
        plan([{"agent": "assessment", "instruction": "Create a 20-mark Electricity paper."}]),
        tool_call("generate_question_paper", {"total_marks": 20, "chapters": ["Electricity"]}),
        tool_call("QBatch", {"questions": _questions_for(by_type["mcq"])}),
        tool_call("QBatch", {"questions": _questions_for(by_type["short"], broken_rubric=bad_number)}),
        tool_call("QBatch", {"questions": _questions_for(by_type["long"])}),
        tool_call("QBatch", {"questions": _questions_for([s for s in by_type["short"] if s["number"] == bad_number])}),
        answer("Paper ready."),
    ], seen=[])
    graph = build_graph(checkpointer=InMemorySaver())
    state, events, _ = await run_turn(graph, hub, llm, "Create a 20-mark Electricity paper", "t-paper")
    finished = next(e for e in events if e["type"] == "skill_finished")
    assert finished["status"] == "ok" and "after 1 repair round" in finished["summary"]
    exam_id = state["context"]["current_paper_id"]
    with session_scope() as s:
        exam = s.get(m.Examination, exam_id)
        assert exam.status == "ready" and sum(q.marks for q in exam.questions) == 20
        assert all(q.source_refs for q in exam.questions)  # chunk 1 resolved to a page citation
        arts = assessment.paper_artifacts(s, exam_id)
        assert {a["kind"] for a in arts} == {"question_paper", "answer_key"}
        assert all(Path(s.get(m.Artifact, a["artifact_id"]).path).stat().st_size > 1000 for a in arts)


def test_consecutive_steps_for_one_agent_are_merged():
    """Browser testing found 'generate sheets' + 'evaluate them' planned as two evaluation steps,
    which ran the grading pipeline twice. The host merges them into one step."""
    from backend.agents.supervisor import PlanStep, merge_consecutive_steps

    steps = [PlanStep(agent="evaluation", instruction="Generate synthetic sheets."),
             PlanStep(agent="evaluation", instruction="Evaluate them."),
             PlanStep(agent="analytics", instruction="Show statistics."),
             PlanStep(agent="evaluation", instruction="Summarise feedback.")]
    merged = merge_consecutive_steps(steps)
    assert [s.agent for s in merged] == ["evaluation", "analytics", "evaluation"]
    assert merged[0].instruction == "Generate synthetic sheets. Then: Evaluate them."
