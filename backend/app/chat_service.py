"""Runs one chat turn through the supervisor graph and streams real events.

Each request gets an asyncio.Queue. The event sink (used by the MCP hub and the
agents) pushes events into it; the HTTP response drains it as Server-Sent Events.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages import HumanMessage

from backend.agents.context import AcademicContext
from backend.agents.llm import (
    LLMConfigurationError,
    UsageTracker,
    get_chat_model,
    model_name,
)
from backend.agents.specialist import RunRuntime
from backend.db import models as m
from backend.db.session import session_scope
from backend.mcp_client.hub import MCPHub, current_event_sink

log = logging.getLogger("edupilot.chat")
_conversation_locks: dict[str, asyncio.Lock] = {}


def ensure_conversation(conversation_id: str | None, first_message: str) -> str:
    with session_scope() as s:
        if conversation_id and s.get(m.Conversation, conversation_id):
            return conversation_id
        cid = conversation_id or f"conv-{uuid.uuid4().hex[:12]}"
        title = first_message.strip().replace("\n", " ")
        s.add(m.Conversation(id=cid, title=title[:80] + ("..." if len(title) > 80 else "")))
        return cid


def _save_message(conversation_id: str, role: str, content: str, run_id: str | None = None,
                  attachments: list[dict[str, Any]] | None = None) -> None:
    with session_scope() as s:
        s.add(m.ChatMessage(conversation_id=conversation_id, role=role, content=content, run_id=run_id,
                            attachments=attachments))
        conv = s.get(m.Conversation, conversation_id)
        if conv:
            conv.title = conv.title  # touch -> updated_at


def friendly_error(exc: Exception) -> str:
    text = str(exc)
    if isinstance(exc, LLMConfigurationError):
        return text
    if "429" in text or "RESOURCE_EXHAUSTED" in text or "rate" in text.lower():
        return "The AI provider's rate limit was reached. Please wait a minute and try again."
    if any(k in text for k in ("503", "504", "UNAVAILABLE", "DEADLINE", "high demand")):
        return ("The AI provider is temporarily overloaded (the configured models returned 503/504 errors). "
                "Please try again in a minute.")
    if "timed out" in text.lower() or isinstance(exc, TimeoutError):
        return "The AI provider took too long to respond. Please try again."
    return f"Something went wrong while processing the request ({type(exc).__name__})."


def _save_usage(run_id: str, conversation_id: str, totals: dict[str, Any], duration_ms: int, status: str) -> None:
    try:
        with session_scope() as s:
            s.add(m.RunUsage(run_id=run_id, conversation_id=conversation_id, models=totals.get("models_used"),
                             llm_calls=totals.get("llm_calls", 0), input_tokens=totals.get("input_tokens", 0),
                             output_tokens=totals.get("output_tokens", 0),
                             estimated_cost_usd=totals.get("estimated_cost_usd_if_paid", 0.0),
                             duration_ms=duration_ms, status=status))
    except Exception:  # accounting must never break a chat run
        log.warning("could not persist run usage", exc_info=True)


def _with_attachments(message: str, attachments: list[dict[str, Any]]) -> str:
    if not attachments:
        return message
    files = "; ".join(f"{a['document_id']} '{a['filename']}' ({a['purpose']}, {a['status']}"
                      + (", SYNTHETIC" if a.get("synthetic") else "") + ")" for a in attachments)
    return f"{message}\n\n[Attached files: {files}]"


async def stream_chat(graph: Any, hub: MCPHub, message: str, conversation_id: str,
                      attachments: list[dict[str, Any]] | None = None) -> AsyncIterator[str]:
    run_id = f"run-{uuid.uuid4().hex[:10]}"
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    seq = 0
    started = time.perf_counter()

    async def sink(event: dict[str, Any]) -> None:
        nonlocal seq
        seq += 1
        await queue.put({**event, "seq": seq, "run_id": run_id,
                         "t_ms": int((time.perf_counter() - started) * 1000)})

    async def worker() -> None:
        current_event_sink.set(sink)  # inside the task: contextvars are per-task
        lock = _conversation_locks.setdefault(conversation_id, asyncio.Lock())
        async with lock:
            _save_message(conversation_id, "user", message, run_id,
                          [{"type": "attachment", **a} for a in attachments] if attachments else None)
            await sink({"type": "run_started", "conversation_id": conversation_id, "message": message,
                        "attachments": attachments or []})
            rt: RunRuntime | None = None
            try:
                llm = get_chat_model()
                rt = RunRuntime(hub=hub, llm=llm, usage=UsageTracker(model=model_name()), emit=sink,
                                conversation_id=conversation_id, run_id=run_id)
                config = {"configurable": {"thread_id": conversation_id}, "recursion_limit": 60}
                state = await graph.ainvoke(
                    {"messages": [HumanMessage(content=_with_attachments(message, attachments or []))],
                     "attachments": attachments or []}, config, context=rt)
                answer = state["messages"][-1].content
                ctx = AcademicContext(**(state.get("context") or {}))
                await sink({"type": "message", "role": "assistant", "content": answer})
                _save_message(conversation_id, "assistant", answer, run_id, rt.cards)
                _save_usage(run_id, conversation_id, rt.usage.totals(), int((time.perf_counter() - started) * 1000), "ok")
                await sink({"type": "run_finished", "status": "ok", "usage": rt.usage.totals(),
                            "context": {"selected_student_count": len(ctx.selected_student_ids),
                                        "current_exam_id": ctx.current_exam_id,
                                        "selection_description": ctx.selection_description}})
            except Exception as exc:  # report, never crash the stream
                log.exception("chat run failed")
                msg = friendly_error(exc)
                await sink({"type": "error", "message": msg})
                _save_message(conversation_id, "assistant", f"⚠️ {msg}", run_id, rt.cards if rt else None)
                if rt:
                    _save_usage(run_id, conversation_id, rt.usage.totals(),
                                int((time.perf_counter() - started) * 1000), "error")
                await sink({"type": "run_finished", "status": "error", "usage": rt.usage.totals() if rt else None})
            finally:
                await queue.put(None)

    task = asyncio.create_task(worker())
    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event, default=str)}\n\n"
    finally:
        if not task.done():
            task.cancel()
