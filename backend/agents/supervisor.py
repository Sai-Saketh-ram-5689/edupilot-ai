r"""LangGraph supervisor: plan -> execute steps (one specialist each) -> respond.

    START -> plan --(workflow)--> execute --(more steps)--> execute ... --> respond -> END
                 \--(clarify / direct / out_of_scope)-------------------> respond

State (checkpointed per conversation thread): the transcript (user + assistant
text), the structured AcademicContext, and the current plan. Runtime objects
(MCP hub, LLM, event sink) are passed as LangGraph *context*, never persisted.
"""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime
from pydantic import BaseModel, Field

from backend.agents.context import AcademicContext
from backend.agents.llm import responding_model
from backend.agents.prompts import PLANNER_PROMPT, SUMMARY_PROMPT
from backend.agents.registry import PLANNED_CAPABILITIES, available_agents
from backend.agents.specialist import (
    RunRuntime,
    StepResult,
    message_text,
    run_specialist,
)
from backend.config import get_settings
from backend.db.session import session_scope
from backend.services import approvals as approvals_svc

HISTORY_TURNS = 10


# --------------------------------------------------------------------------- plan schema
class PlanStep(BaseModel):
    agent: str = Field(description="Name of the specialist agent that performs this step.")
    instruction: str = Field(description="Self-contained instruction for that agent.")


class Plan(BaseModel):
    intent: Literal["workflow", "clarify", "direct", "unavailable", "out_of_scope"]
    reply: str | None = Field(default=None, description="Message to the teacher for clarify/direct/out_of_scope.")
    steps: list[PlanStep] = Field(default_factory=list, description="Ordered steps for intent='workflow'.")


class SupervisorState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    context: dict[str, Any]
    plan: dict[str, Any] | None
    step_index: int
    step_results: list[dict[str, Any]]
    attachments: list[dict[str, Any]]  # files uploaded with this message (set by the API layer)


def refresh_from_db(ctx: AcademicContext, conversation_id: str, attachments: list[dict[str, Any]] | None) -> None:
    """Host-owned context: approvals can be decided in the UI between turns, so the source of
    truth is the database, not what a tool said earlier."""
    try:
        with session_scope() as s:
            pending = approvals_svc.open_for(s, conversation_id, None, ("pending",))
            ctx.pending_approvals = [{"approval_id": a.id, "action_type": a.action_type, "title": a.title}
                                     for a in pending]
            ctx.pending_approval_ids = [a.id for a in pending]
            decided = approvals_svc.open_for(s, conversation_id, None,
                                             ("executed", "rejected", "cancelled", "failed"))[:5]
            ctx.recent_decisions = [{"approval_id": a.id, "action_type": a.action_type, "status": a.status}
                                    for a in decided]
    except Exception:  # never block planning on this
        pass
    for f in attachments or []:
        if f.get("document_id") and f["document_id"] not in ctx.document_ids:
            ctx.document_ids.append(f["document_id"])
        if f not in ctx.uploaded_files:
            ctx.uploaded_files = [*ctx.uploaded_files[-4:], f]


# --------------------------------------------------------------------------- nodes
def merge_consecutive_steps(steps: list[PlanStep]) -> list[PlanStep]:
    """One step per agent turn: 'generate sheets' + 'evaluate them' must not run a pipeline twice.

    The planner prompt asks for this, but it is enforced here because a split plan repeats
    real work (and, for evaluation, produced two competing batches in browser testing)."""
    merged: list[PlanStep] = []
    for step in steps:
        if merged and merged[-1].agent == step.agent:
            merged[-1] = PlanStep(agent=step.agent, instruction=f"{merged[-1].instruction} Then: {step.instruction}")
        else:
            merged.append(step)
    return merged


async def plan_node(state: SupervisorState, runtime: Runtime[RunRuntime]) -> dict[str, Any]:
    rt = runtime.context
    settings = get_settings()
    ctx = AcademicContext(**(state.get("context") or {}))
    refresh_from_db(ctx, rt.conversation_id, state.get("attachments"))
    agents = available_agents({s["name"] for s in rt.hub.status()["servers"] if s["status"] == "connected"})
    catalog = "\n".join(f"- {a.name}: {a.description}" for a in agents.values())
    missing = [c for name, c in PLANNED_CAPABILITIES.items() if name not in agents]
    if missing:
        catalog += "\n" + "\n".join(f"- [NOT AVAILABLE] {c}" for c in missing)
    system = PLANNER_PROMPT.format(max_steps=settings.max_plan_steps, agents=catalog,
                                   default_subject=settings.default_subject,
                                   today=f"{date.today().isoformat()} ({date.today():%A})",
                                   context=ctx.for_prompt())
    history = state.get("messages", [])[-HISTORY_TURNS:]

    await rt.emit({"type": "agent_started", "agent": "supervisor", "title": "Supervisor",
                   "instruction": "Understand the request and plan which agents to use."})
    t0 = time.perf_counter()
    planner = rt.llm.with_structured_output(Plan, include_raw=True)
    out = await planner.ainvoke([SystemMessage(system), *history])
    raw = out.get("raw")
    usage = rt.usage.record("supervisor.plan", getattr(raw, "usage_metadata", None),
                            int((time.perf_counter() - t0) * 1000), responding_model(raw))
    await rt.emit({"type": "llm_call", "agent": "supervisor", "purpose": "planning", **usage})

    plan: Plan | None = out.get("parsed")
    if plan is None:
        plan = Plan(intent="clarify", reply="I couldn't work out a plan for that request. Could you rephrase it?")
    # Guard rails: drop unknown agents, cap the number of steps.
    plan.steps = merge_consecutive_steps([s for s in plan.steps if s.agent in agents])[: settings.max_plan_steps]
    if plan.intent == "workflow" and not plan.steps:
        plan = Plan(intent="clarify", reply=plan.reply or
                    "I can help with exam analytics, question papers, evaluation, learning plans and "
                    "scheduling. What would you like to do?")

    await rt.emit({"type": "plan_created", "intent": plan.intent,
                   "steps": [s.model_dump() for s in plan.steps]})
    await rt.emit({"type": "agent_finished", "agent": "supervisor", "ok": True})
    return {"plan": plan.model_dump(), "step_index": 0, "step_results": [], "context": ctx.model_dump(),
            "attachments": []}


async def execute_node(state: SupervisorState, runtime: Runtime[RunRuntime]) -> dict[str, Any]:
    rt = runtime.context
    plan = Plan(**state["plan"])
    idx = state.get("step_index", 0)
    step = plan.steps[idx]
    ctx = AcademicContext(**(state.get("context") or {}))
    ctx.active_workflow = step.agent
    agents = available_agents({s["name"] for s in rt.hub.status()["servers"] if s["status"] == "connected"})
    user_request = message_text(state["messages"][-1]) if state.get("messages") else ""

    await rt.emit({"type": "step_started", "index": idx, "total": len(plan.steps), "agent": step.agent})
    try:
        result = await run_specialist(agents[step.agent], step.instruction, user_request, ctx, rt)
    except Exception as exc:  # e.g. the LLM provider is down: keep earlier steps, report this one honestly
        from backend.app.chat_service import friendly_error

        reason = friendly_error(exc)
        await rt.emit({"type": "error", "agent": step.agent, "message": f"Step {idx + 1} ({step.agent}) failed: {reason}"})
        result = StepResult(agent=step.agent, instruction=step.instruction, ok=False, tool_calls=[],
                            answer=f"This step could not be completed: {reason}")
    # A step whose every tool call failed did not achieve its goal.
    failed = not result.ok or (result.tool_calls and not any(c.get("ok") for c in result.tool_calls))
    results = [*state.get("step_results", []),
               {"agent": result.agent, "instruction": result.instruction, "answer": result.answer,
                "ok": not failed, "notices": result.notices, "boundary": result.boundary}]
    await rt.emit({"type": "step_finished", "index": idx, "agent": step.agent, "ok": not failed})
    next_index = idx + 1
    if failed and next_index < len(plan.steps):
        # Later steps depend on earlier ones: stop here, keep what is done, report the rest as skipped.
        for j in range(next_index, len(plan.steps)):
            skipped = plan.steps[j]
            results.append({"agent": skipped.agent, "instruction": skipped.instruction, "ok": False,
                            "skipped": True, "answer": "Skipped because an earlier step did not complete."})
            await rt.emit({"type": "step_skipped", "index": j, "agent": skipped.agent,
                           "reason": f"step {idx + 1} ({step.agent}) did not complete"})
        next_index = len(plan.steps)
    return {"context": ctx.model_dump(), "step_index": next_index, "step_results": results}


_APPROVAL_WORD = re.compile(r"(?i)\bapprov(e|al|als|ing)\b|\bAPR-[0-9A-F]{6}\b")
_DECIDED_WORD = re.compile(r"(?i)\b(approved|executed|rejected|cancelled)\b")
_APPROVAL_ID = re.compile(r"\bAPR-[0-9A-F]{6}\b")
# words that identify what each kind of approval is about
_ACTION_WORDS = {"finalise_marks": ("mark", "grade", "finalis", "finaliz"),
                 "schedule_session": ("class", "session", "book", "schedul"),
                 "send_notifications": ("notification", "message", "parent")}


def pending_approvals(conversation_id: str) -> list[dict[str, str]]:
    """The approvals that really wait for the teacher (the database is the truth, not the model)."""
    try:
        with session_scope() as s:
            return [{"approval_id": a.id, "action_type": a.action_type, "title": a.title}
                    for a in approvals_svc.open_for(s, conversation_id, None, ("pending",))]
    except Exception:  # noqa: BLE001 - with no database answer, show no approval requests rather than fail the reply
        return []


_KEEP_WORDS = r"keeping|kept|keep|including|included|include|retaining|retained|plus|along with|together with"
_IS_KEPT = r"are|were|is|was|have been|has been"


def _boundary_sentence(threshold: float, count: int) -> str:
    many = count != 1
    return (f"{count} student{'s' if many else ''} scored exactly {threshold:g}% and {'are' if many else 'is'} not "
            f"included, because \"below {threshold:g}%\" means strictly less than {threshold:g}%.")


def fix_boundary_wording(text: str, threshold: float, count: int) -> str:
    """Students at exactly the threshold are never in a "below X%" group (the SQL/Pandas filter is strict).
    Rewrite the phrasings where the model said they were kept, and make sure the fact is stated."""
    pct = rf"{re.escape(f'{threshold:g}')}(?:\.0+)?\s*%(?:\s+(?:threshold|mark|cut-?off|boundary|line))?"
    at = r"(?:at|on|scoring|who\s+scored|scored|with)\s+(?:exactly\s+)?(?:the\s+)?"
    many = count != 1
    # "... and keeping 2 at the 40% threshold" -> "... and leaving out 2 who scored exactly 40%"
    text = re.sub(rf"(?i)\b(?:{_KEEP_WORDS})\s+(?:the\s+)?(?:\w+\s+){{0,3}}?{at}{pct}",
                  f"leaving out {count} who scored exactly {threshold:g}%", text)
    # "2 students at exactly 40% were also included" -> "2 students who scored exactly 40% are not included"
    text = re.sub(rf"(?i)\b\w+\s+(?:students?\s+)?{at}{pct}\s+(?:{_IS_KEPT})\s+(?:also\s+)?"
                  r"(?:included|kept|retained|counted|selected|added)",
                  f"{count} student{'s' if many else ''} who scored exactly {threshold:g}% "
                  f"{'are' if many else 'is'} not included", text)
    if f"exactly {threshold:g}%" in text.lower():
        return text
    lines = text.split("\n")
    for i, line in enumerate(lines):  # say it next to the "below X%" result, else at the end
        if f"below {threshold:g}%" in line.lower():
            lines[i] = f"{line.rstrip()} {_boundary_sentence(threshold, count)}"
            return "\n".join(lines)
    return f"{text.rstrip()}\n\n{_boundary_sentence(threshold, count)}".strip()


def finalise_reply(text: str, notices: list[str], pending: list[dict[str, str]],
                   boundary: list[dict[str, float | int]] | None = None) -> str:
    """Deterministic last pass over the model's reply.

    * Fixed notices (e.g. "This exam has no finalised marks yet.") lead the reply verbatim.
    * Students at exactly a "below X%" threshold are described as not included (the tool's count).
    * Approval requests are shown only when a real pending approval exists: with none pending, lines that ask
      for an approval are dropped; lines naming an approval ID that is not pending are dropped too, unless they
      describe a decision already made (approved / executed / rejected / cancelled)."""
    pending_ids = {a["approval_id"] for a in pending}
    words = [w for a in pending for w in _ACTION_WORDS.get(a["action_type"], ())]
    kept = []
    for line in text.splitlines():
        if _APPROVAL_WORD.search(line) and not _DECIDED_WORD.search(line):
            ids = set(_APPROVAL_ID.findall(line))
            heading = line.strip().endswith(":") and len(line.strip()) <= 40
            names_real_one = (ids and ids <= pending_ids) or (not ids and (heading or any(
                w in line.lower() for w in words)))
            if not pending_ids or not names_real_one:
                continue
        kept.append(line)
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    for fact in boundary or []:
        out = fix_boundary_wording(out, float(fact["threshold"]), int(fact["count"]))
    for notice in reversed(notices):
        first_line = out.split("\n", 1)[0].lower()
        if notice.lower().rstrip(".") not in first_line:
            out = f"{notice}\n\n{out}".strip()
    return out


async def respond_node(state: SupervisorState, runtime: Runtime[RunRuntime]) -> dict[str, Any]:
    rt = runtime.context
    plan = Plan(**state["plan"])
    results = state.get("step_results", [])
    pending = pending_approvals(rt.conversation_id)
    notices = list(dict.fromkeys(n for r in results for n in r.get("notices", [])))
    boundary = list({float(b["threshold"]): b for r in results for b in r.get("boundary", [])}.values())
    if plan.intent != "workflow":
        text = plan.reply or "Could you tell me a bit more about what you need?"
    elif len(results) == 1:
        text = results[0]["answer"]
    else:
        t0 = time.perf_counter()
        body = "\n\n".join(
            f"Step {i + 1} ({r['agent']}, {'SKIPPED' if r.get('skipped') else 'completed' if r['ok'] else 'FAILED'}): "
            f"{r['answer']}" for i, r in enumerate(results))
        body += "\n\n[Host data - do not quote this line] Pending approvals (the ONLY approvals that exist): " + (
            "; ".join(f"{a['approval_id']} ({a['action_type']}): {a['title']}" for a in pending) or "none")
        try:
            ai = await rt.llm.ainvoke([SystemMessage(SUMMARY_PROMPT), HumanMessage(body)])
            usage = rt.usage.record("supervisor.summary", ai.usage_metadata, int((time.perf_counter() - t0) * 1000),
                                    responding_model(ai))
            await rt.emit({"type": "llm_call", "agent": "supervisor", "purpose": "summary", **usage})
            text = message_text(ai).strip()
        except Exception:  # summary is cosmetic: fall back to the agents' own (factual) answers
            text = "\n\n".join(f"**Step {i + 1} - {r['agent']}"
                                f"{' (skipped)' if r.get('skipped') else '' if r['ok'] else ' (not completed)'}:** "
                                f"{r['answer']}" for i, r in enumerate(results))
    text = finalise_reply(text or "", notices, pending, boundary)
    return {"messages": [AIMessage(content=text or "Done.")]}


def _after_plan(state: SupervisorState) -> str:
    plan = state.get("plan") or {}
    return "execute" if plan.get("intent") == "workflow" and plan.get("steps") else "respond"


def _after_execute(state: SupervisorState) -> str:
    return "execute" if state.get("step_index", 0) < len((state.get("plan") or {}).get("steps", [])) else "respond"


def build_graph(checkpointer: Any = None):
    g = StateGraph(SupervisorState, context_schema=RunRuntime)
    g.add_node("plan", plan_node)
    g.add_node("execute", execute_node)
    g.add_node("respond", respond_node)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", _after_plan, {"execute": "execute", "respond": "respond"})
    g.add_conditional_edges("execute", _after_execute, {"execute": "execute", "respond": "respond"})
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer)
