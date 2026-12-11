"""FastAPI application = the MCP host.

Run:  uv run uvicorn backend.app.main:app --port 8000
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.agents.context import AcademicContext
from backend.agents.llm import provider_label
from backend.agents.registry import available_agents
from backend.agents.supervisor import build_graph
from backend.app.chat_service import ensure_conversation, stream_chat
from backend.config import get_settings
from backend.db import models as m
from backend.db.seed import ensure_seeded
from backend.db.session import session_scope
from backend.mcp_client.hub import MCPHub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("edupilot.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    ensure_seeded()
    hub = MCPHub()
    await hub.start()  # spawn MCP servers, initialize, discover tools
    async with AsyncSqliteSaver.from_conn_string(str(settings.data_dir / "checkpoints.db")) as saver:
        app.state.hub = hub
        app.state.graph = build_graph(checkpointer=saver)
        log.info("EduPilot ready: %s", provider_label())
        try:
            yield
        finally:
            await hub.close()  # close MCP sessions + terminate server processes


app = FastAPI(title="EduPilot AI", version="0.1.0", lifespan=lifespan,
              description="Agentic academic-operations assistant (LangGraph + MCP).")
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_methods=["*"],
                   allow_headers=["*"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
    """Send a message; returns a text/event-stream of real execution events."""
    cid = ensure_conversation(req.conversation_id, req.message)
    return StreamingResponse(
        stream_chat(request.app.state.graph, request.app.state.hub, req.message, cid),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Conversation-Id": cid},
    )


@app.get("/api/conversations")
def list_conversations() -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(m.Conversation).order_by(m.Conversation.updated_at.desc()).limit(50)).all()
        return [{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in rows]


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request) -> dict[str, Any]:
    with session_scope() as s:
        conv = s.get(m.Conversation, conversation_id)
        if conv is None:
            raise HTTPException(404, "Conversation not found")
        msgs = s.scalars(select(m.ChatMessage).where(m.ChatMessage.conversation_id == conversation_id)
                         .order_by(m.ChatMessage.id)).all()
        messages = [{"role": x.role, "content": x.content, "cards": x.attachments or [], "run_id": x.run_id}
                    for x in msgs]
        title = conv.title
    snapshot = await request.app.state.graph.aget_state({"configurable": {"thread_id": conversation_id}})
    ctx = AcademicContext(**((snapshot.values or {}).get("context") or {}))
    return {"id": conversation_id, "title": title, "messages": messages, "context": ctx.model_dump()}


@app.get("/api/system/status")
def system_status(request: Request) -> dict[str, Any]:
    hub: MCPHub = request.app.state.hub
    status = hub.status()
    connected = {s["name"] for s in status["servers"] if s["status"] == "connected"}
    return {
        "llm": provider_label(),
        "mcp": status,
        "agents": [{"name": a.name, "title": a.title, "servers": list(a.servers)}
                   for a in available_agents(connected).values()],
        "integrations": {
            "mcp_transport": "REAL (stdio subprocesses)",
            "school_database": "LOCAL (synthetic SQLite)",
            "calendar_and_notifications": "LOCAL (SQLite calendar + outbox; nothing is sent externally)",
        },
    }


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
