"""Specialist agent loop (ReAct-style tool calling over MCP).

    instruction -> LLM(with only this agent's MCP tools) -> tool_calls?
        yes -> execute each via MCPHub (real tools/call) -> feed results back -> repeat
        no  -> final answer
Bounded by MAX_AGENT_ITERATIONS. Every LLM call and tool call emits a real event.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from pydantic import ValidationError

from backend.agents.context import AcademicContext, apply_updates
from backend.agents.llm import responding_model
from backend.agents.prompts import specialist_system_prompt
from backend.agents.registry import AgentSpec
from backend.agents.runtime import RunRuntime
from backend.agents.skills import SKILLS
from backend.agents.skills.base import SkillContext, SkillError
from backend.agents.tool_adapter import (
    check_id_lists,
    llm_view,
    resolve_context_references,
    skill_to_llm_tool,
    to_llm_tool,
)
from backend.config import get_settings
from backend.mcp_client.hub import CallContext, ToolCallResult
from backend.security.redaction import sanitise_arguments
from backend.services.common import NO_FINAL_MARKS

__all__ = ["RunRuntime", "StepResult", "message_text", "run_specialist"]


@dataclass
class StepResult:
    agent: str
    instruction: str
    answer: str
    tool_calls: list[dict[str, Any]]
    ok: bool
    # fixed facts the host must show verbatim (the model may paraphrase tool errors)
    notices: list[str] = field(default_factory=list)
    # students at exactly a "below X%" threshold, as the tool reported them: [{"threshold": 40.0, "count": 2}]
    boundary: list[dict[str, float | int]] = field(default_factory=list)


def message_text(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, str):
        return content
    parts = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict) and part.get("type") == "text":
            parts.append(part.get("text", ""))
    return "".join(parts)


async def run_specialist(spec: AgentSpec, instruction: str, user_request: str,
                         ctx: AcademicContext, rt: RunRuntime) -> StepResult:
    settings = get_settings()
    tools = rt.hub.tools(list(spec.servers))
    allowed = {t.name: t for t in tools}
    connected = rt.hub.connected()
    skills = {n: SKILLS[n] for n in spec.skills if n in SKILLS and set(SKILLS[n].servers) <= connected}
    model = rt.llm.bind_tools([to_llm_tool(t) for t in tools] + [skill_to_llm_tool(sk) for sk in skills.values()])

    await rt.emit({"type": "agent_started", "agent": spec.name, "title": spec.title,
                   "instruction": instruction, "servers": list(spec.servers),
                   "tools_available": sorted(allowed), "skills_available": sorted(skills)})

    messages: list[BaseMessage] = [
        SystemMessage(specialist_system_prompt(spec.instructions, ctx.for_prompt())),
        HumanMessage(f"Task: {instruction}\n\n(Teacher's original message: {user_request})"),
    ]
    calls: list[dict[str, Any]] = []
    notices: list[str] = []
    boundary: dict[float, int] = {}
    answer = ""
    ok = True

    for iteration in range(1, settings.max_agent_iterations + 1):
        t0 = time.perf_counter()
        ai: AIMessage = await model.ainvoke(messages)
        usage = rt.usage.record(f"{spec.name}#{iteration}", ai.usage_metadata,
                                int((time.perf_counter() - t0) * 1000), responding_model(ai))
        await rt.emit({"type": "llm_call", "agent": spec.name, "purpose": "tool selection" if ai.tool_calls else "answer",
                       **usage, "tool_calls_requested": [tc["name"] for tc in ai.tool_calls],
                       # exactly what the model asked for, before the host resolved references
                       "model_arguments": [sanitise_arguments(tc.get("args") or {}) for tc in ai.tool_calls]})
        messages.append(ai)

        if not ai.tool_calls:
            answer = message_text(ai).strip()
            break

        for tc in ai.tool_calls:
            name, raw_args = tc["name"], dict(tc.get("args") or {})
            tool = allowed.get(name)
            if tool is None and name not in skills:  # model asked for a tool this agent is not allowed to use
                content = (f"TOOL ERROR: '{name}' is not available to the {spec.title}. "
                           f"Use one of: {sorted(allowed) + sorted(skills)}.")
                messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))
                calls.append({"tool": name, "ok": False})
                continue
            guard_error = check_id_lists(raw_args)
            if guard_error:
                messages.append(ToolMessage(content=f"TOOL ERROR: {guard_error}", tool_call_id=tc["id"]))
                calls.append({"tool": name, "ok": False, "guard": "id_list"})
                await rt.emit({"type": "guard_blocked", "agent": spec.name, "tool": name, "reason": guard_error})
                continue
            args, used_selection = resolve_context_references(raw_args, ctx.selected_student_ids)
            if used_selection and not ctx.selected_student_ids:
                content = "TOOL ERROR: '@selected' was used but no student group is selected yet."
                messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))
                continue
            extra_cards: list[dict[str, Any]] = []
            if tool is None:  # a host-side skill (bounded pipeline of MCP calls + LLM steps)
                result, extra_cards = await _run_skill(name, args, spec, ctx, rt, skills)
                server = "skill"
            else:
                result = await rt.hub.call(tool.server, name, args,
                                           CallContext(conversation_id=rt.conversation_id, run_id=rt.run_id,
                                                       agent=spec.name))
                server = tool.server
            for card in extra_cards:
                rt.cards.append(card)
                await rt.emit(card)
            calls.append({"tool": name, "server": server, "ok": result.ok, "duration_ms": result.duration_ms})
            if not result.ok and NO_FINAL_MARKS in (result.error or "") and f"{NO_FINAL_MARKS}." not in notices:
                notices.append(f"{NO_FINAL_MARKS}.")
            if result.ok and result.structured:
                data = result.structured.get("data") or {}
                limit = (data.get("criteria") or {}).get("max_pct_exclusive") if isinstance(data, dict) else None
                if limit is not None and data.get("at_threshold_not_included"):
                    boundary[float(limit)] = len(data["at_threshold_not_included"])
                updates = dict(result.structured.get("context_updates") or {})
                if used_selection and ctx.selection_description and "selection_description" in updates:
                    # narrowing an existing group: keep the lineage so "why this group?" stays explainable
                    updates["selection_description"] = f"{ctx.selection_description} -> narrowed to: {updates['selection_description']}"
                    updates["selection_criteria"] = {"narrowed_from": ctx.selection_criteria,
                                                     "filter": updates.get("selection_criteria")}
                changed = apply_updates(ctx, updates)
                if changed:
                    await rt.emit({"type": "context_updated", "agent": spec.name, "changed": changed,
                                   "context": _context_preview(ctx)})
                if result.structured.get("display"):
                    card = {"type": "card", "agent": spec.name, "tool": name, "server": server,
                            "display": result.structured["display"], "summary": result.structured.get("summary"),
                            "data": result.structured.get("data", {})}
                    rt.cards.append(card)
                    await rt.emit(card)
            messages.append(ToolMessage(content=llm_view(result.structured, result.text, result.ok, result.error),
                                        tool_call_id=tc["id"]))
    else:
        ok = False
        answer = (f"I stopped after {settings.max_agent_iterations} tool steps without a final answer. "
                  "Please rephrase or narrow the request.")

    await rt.emit({"type": "agent_finished", "agent": spec.name, "ok": ok, "tool_calls": len(calls)})
    return StepResult(agent=spec.name, instruction=instruction, answer=answer, tool_calls=calls, ok=ok,
                      notices=notices, boundary=[{"threshold": t, "count": n} for t, n in boundary.items()])


async def _run_skill(name: str, args: dict[str, Any], spec: AgentSpec, ctx: AcademicContext, rt: RunRuntime,
                     skills: dict[str, Any]) -> tuple[ToolCallResult, list[dict[str, Any]]]:
    skill = skills[name]
    started = time.perf_counter()
    await rt.emit({"type": "skill_started", "agent": spec.name, "skill": name, "arguments": sanitise_arguments(args),
                   "servers": list(skill.servers)})
    sc = SkillContext(rt=rt, ctx=ctx, agent=spec.name, skill=name)
    structured, error = None, None
    try:
        parsed = skill.args_model.model_validate(args)
        out = await skill.run(parsed, sc)
        structured = out.structured()
    except ValidationError as exc:
        error = "Invalid arguments: " + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
    except SkillError as exc:
        error = str(exc)
    except Exception as exc:  # unexpected bug: report without internals
        import logging

        logging.getLogger("edupilot.skills").exception("skill %s failed", name)
        error = f"The {name} step failed unexpectedly ({type(exc).__name__})."
    ms = int((time.perf_counter() - started) * 1000)
    result = ToolCallResult("skill", name, ok=error is None, duration_ms=ms, structured=structured,
                            text="", error=error)
    await rt.emit({"type": "skill_finished", "agent": spec.name, "skill": name, "status": "ok" if result.ok else "error",
                   "duration_ms": ms, "summary": result.summary})
    return result, sc.cards


def _context_preview(ctx: AcademicContext) -> dict[str, Any]:
    d = ctx.model_dump(exclude_none=True)
    d["selected_student_count"] = len(ctx.selected_student_ids)
    d["selected_student_ids"] = ctx.selected_student_ids[:8]
    return {k: v for k, v in d.items() if v not in ([], {}, "")}
