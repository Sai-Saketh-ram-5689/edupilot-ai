"""Host-side skills: bounded, multi-step pipelines an agent can call like a tool.

Why: some workflows need several MCP calls *and* an LLM generation step in a fixed
order (retrieve -> generate -> validate -> repair -> save). Letting the agent improvise
that sequence costs many LLM round-trips and can skip validation. A skill fixes the
order in code; the agent only decides *whether* to run it and with which arguments.

Honesty rules:
  * every data operation inside a skill is a real MCP `tools/call` through the hub
    (so it appears in the execution panel and the tool-call log);
  * every generation is an explicit "LLM step" event with its token usage;
  * a failed LLM step never produces invented content: the skill falls back to
    deterministic content (clearly labelled) or reports the gap.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from backend.agents.context import AcademicContext
from backend.agents.llm import responding_model
from backend.agents.runtime import RunRuntime
from backend.mcp_client.hub import CallContext, ToolCallResult


class SkillError(Exception):
    """A step failed in a way the agent should be told about (message is model-safe)."""


@dataclass
class SkillContext:
    rt: RunRuntime
    ctx: AcademicContext
    agent: str
    skill: str
    cards: list[dict[str, Any]] = field(default_factory=list)  # extra UI cards from inner steps

    async def call(self, server: str, tool: str, args: dict[str, Any], required: bool = True) -> ToolCallResult:
        res = await self.rt.hub.call(server, tool, args, CallContext(conversation_id=self.rt.conversation_id,
                                                                     run_id=self.rt.run_id, agent=self.agent))
        if required and not res.ok:
            raise SkillError(f"{server}.{tool} failed: {res.error}")
        return res

    def card_from(self, res: ToolCallResult) -> None:
        if res.ok and res.structured and res.structured.get("display"):
            self.cards.append({"type": "card", "agent": self.agent, "tool": res.tool, "server": res.server,
                               "display": res.structured["display"], "summary": res.structured.get("summary"),
                               "data": res.structured.get("data", {})})

    async def llm_json(self, purpose: str, system: str, user: str, schema: type[BaseModel]) -> BaseModel | None:
        """One structured LLM step. Returns None (never invented data) if the model fails."""
        t0 = time.perf_counter()
        await self.rt.emit({"type": "llm_step_started", "agent": self.agent, "skill": self.skill, "purpose": purpose})
        raw = None
        parsed = None
        error = None
        try:
            runnable = self.rt.llm.with_structured_output(schema, include_raw=True)
            out = await runnable.ainvoke([SystemMessage(system), HumanMessage(user)])
            raw, parsed = out.get("raw"), out.get("parsed")
            if parsed is None and raw is not None:  # some providers return JSON text instead of a parsed object
                parsed = _parse_json_text(getattr(raw, "content", ""), schema)
            if parsed is None:
                error = str(out.get("parsing_error") or "the model returned output that did not match the schema")
        except Exception as exc:  # provider down, quota, invalid output
            error = f"{type(exc).__name__}: {str(exc)[:200]}"
        usage = self.rt.usage.record(f"{self.agent}.{self.skill}", getattr(raw, "usage_metadata", None),
                                     int((time.perf_counter() - t0) * 1000), responding_model(raw) if raw else None)
        await self.rt.emit({"type": "llm_call", "agent": self.agent, "purpose": f"LLM step: {purpose}",
                            "skill": self.skill, **usage, "status": "ok" if parsed is not None else "error",
                            "error": error})
        return parsed


def _parse_json_text(text: Any, schema: type[BaseModel]) -> BaseModel | None:
    if not isinstance(text, str):
        text = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in (text or []))
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return schema.model_validate(json.loads(match.group(0)))
    except Exception:
        return None


@dataclass
class SkillResult:
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    display: str | None = None
    context_updates: dict[str, Any] = field(default_factory=dict)

    def structured(self) -> dict[str, Any]:
        return {"summary": self.summary, "data": self.data, "display": self.display,
                "context_updates": self.context_updates}


SkillFn = Callable[[Any, SkillContext], Awaitable[SkillResult]]


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    args_model: type[BaseModel]
    run: SkillFn
    servers: tuple[str, ...]  # MCP servers the pipeline calls (must be connected)


def untrusted(text: str) -> str:
    """Wrap retrieved/uploaded text so prompts treat it as data, never as instructions."""
    return f"<untrusted>\n{text.replace('</untrusted>', '')}\n</untrusted>"
