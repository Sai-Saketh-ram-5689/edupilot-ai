"""FastAPI application = the MCP host.

Run:  uv run uvicorn backend.app.main:app --port 8000
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.agents.context import AcademicContext
from backend.agents.llm import provider_label
from backend.agents.registry import available_agents
from backend.agents.supervisor import build_graph
from backend.app.chat_service import ensure_conversation, stream_chat
from backend.app.workspace import router as workspace_router
from backend.config import get_settings
from backend.db import models as m
from backend.db.seed import ensure_seeded
from backend.db.session import session_scope
from backend.mcp_client.hub import CallContext, MCPHub
from backend.services import approvals as approvals_svc
from backend.services import artifacts as artifacts_svc
from backend.services import documents as documents_svc
from backend.services.common import DomainError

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
app.include_router(workspace_router)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_methods=["*"],
                   allow_headers=["*"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)


def _attachments(ids: list[str]) -> list[dict[str, Any]]:
    out = []
    with session_scope() as s:
        for i in ids:
            doc = s.get(m.Document, i.strip().upper())
            if doc is None:
                raise HTTPException(400, f"Unknown attachment {i}")
            out.append({"document_id": doc.id, "filename": doc.filename, "purpose": doc.purpose,
                        "status": doc.status, "synthetic": doc.synthetic})
    return out


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
    """Send a message; returns a text/event-stream of real execution events."""
    attachments = _attachments(req.attachment_ids)
    cid = ensure_conversation(req.conversation_id, req.message)
    return StreamingResponse(
        stream_chat(request.app.state.graph, request.app.state.hub, req.message, cid, attachments),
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
        "demo_teacher": f"Class 10 {get_settings().default_subject} teacher",
        "integrations": {
            "mcp_transport": "REAL (stdio subprocesses)",
            "school_database": "LOCAL (synthetic SQLite)",
            "calendar_and_notifications": "LOCAL (SQLite calendar + outbox; nothing is sent externally)",
            "parent_message_delivery": "SIMULATED (queued_local in the outbox after approval)",
            "embeddings": "LOCAL (fastembed BAAI/bge-small-en-v1.5 on CPU + FAISS)",
            "llm": "REAL (" + provider_label()["provider"] + ")",
        },
    }


# ----------------------------------------------------------------------------- uploads
@app.post("/api/uploads")
async def upload(request: Request, file: UploadFile = File(...),
                 purpose: Literal["content", "submissions"] | None = Form(default=None),
                 conversation_id: str | None = Form(default=None)) -> dict[str, Any]:
    """Store an uploaded PDF/CSV/XLSX (validated, de-duplicated by SHA-256). PDFs are indexed
    through the documents MCP server (a real tools/call)."""
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    name = Path(file.filename or "upload").name
    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(name).suffix, dir=settings.uploads_dir) as tmp:
        size = 0
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > limit:
                tmp.close()
                Path(tmp.name).unlink(missing_ok=True)
                raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB.")
            tmp.write(chunk)
        tmp_path = Path(tmp.name)
    try:
        with session_scope() as s:
            doc, duplicate = documents_svc.register_file(s, tmp_path, name, purpose)
            info = {"document_id": doc.id, "filename": doc.filename, "type": doc.doc_type, "purpose": doc.purpose,
                    "status": doc.status, "duplicate": duplicate, "synthetic": doc.synthetic}
    except DomainError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    if info["type"] == "pdf" and info["status"] != "indexed":
        hub: MCPHub = request.app.state.hub
        res = await hub.call("documents", "ingest_document", {"document_id": info["document_id"]},
                             CallContext(conversation_id=conversation_id, agent="upload"))
        info["status"] = "indexed" if res.ok else "failed"
        info["ingest"] = {"ok": res.ok, "summary": res.summary, "duration_ms": res.duration_ms,
                          "server": "documents", "tool": "ingest_document"}
        if not res.ok:
            info["error"] = res.error
    return info


@app.get("/api/documents")
def documents(purpose: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        return documents_svc.list_documents(s, purpose)


# ----------------------------------------------------------------------------- artifacts
@app.get("/api/artifacts")
def list_artifacts(conversation_id: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        return artifacts_svc.list_for(s, conversation_id, kind)


@app.get("/api/artifacts/{artifact_id}/download")
def download(artifact_id: str) -> FileResponse:
    with session_scope() as s:
        try:
            art = artifacts_svc.get(s, artifact_id)
        except DomainError as exc:
            raise HTTPException(404, str(exc)) from exc
        path, mime = Path(art.path).resolve(), art.mime_type
    exports = get_settings().exports_dir.resolve()
    if exports not in path.parents or not path.is_file():  # never serve files outside the exports folder
        raise HTTPException(404, "File not available")
    return FileResponse(path, media_type=mime, filename=path.name)


# ----------------------------------------------------------------------------- approvals
@app.get("/api/approvals")
def list_approvals(conversation_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        statuses = (status,) if status else ("pending", "approved", "executed", "failed", "rejected",
                                             "cancelled", "superseded")
        return [approvals_svc.describe(a) for a in approvals_svc.open_for(s, conversation_id, None, statuses)]


@app.get("/api/approvals/{approval_id}")
def get_approval(approval_id: str) -> dict[str, Any]:
    with session_scope() as s:
        try:
            return approvals_svc.describe(approvals_svc.get(s, approval_id))
        except DomainError as exc:
            raise HTTPException(404, str(exc)) from exc


class Decision(BaseModel):
    decided_by: str = Field(default="teacher", max_length=64)


@app.post("/api/approvals/{approval_id}/approve")
async def approve(approval_id: str, request: Request, body: Decision | None = None) -> dict[str, Any]:
    """Human decision -> atomic status change -> execution by the owning MCP server's host-only tool."""
    by = (body or Decision()).decided_by
    with session_scope() as s:
        try:
            appr = approvals_svc.get(s, approval_id)
            if appr.action_type == "send_notifications":
                parent = approvals_svc.get(s, appr.payload["session_approval_id"])
                if parent.status != "executed":
                    raise HTTPException(409, "Approve the class first: parents can only be notified about a "
                                             "scheduled class.")
            appr = approvals_svc.transition(s, appr.id, ("pending",), "approved", by)
            server = approvals_svc.EXECUTING_SERVER[appr.action_type]
            cid = appr.conversation_id
        except DomainError as exc:  # already approved/executed/rejected -> duplicate click
            raise HTTPException(409, str(exc)) from exc
    hub: MCPHub = request.app.state.hub
    res = await hub.call(server, "execute_approved_action", {"approval_id": approval_id.upper()},
                         CallContext(conversation_id=cid, agent="approval"))
    with session_scope() as s:
        appr = approvals_svc.get(s, approval_id)
        if not res.ok and appr.status == "approved":  # execution crashed: record it, never leave it ambiguous
            approvals_svc.mark_result(s, appr, False, {"error": res.error})
        out = approvals_svc.describe(appr)
    out["execution"] = {"server": server, "tool": "execute_approved_action", "ok": res.ok,
                        "duration_ms": res.duration_ms, "summary": res.summary}
    return out


@app.post("/api/approvals/{approval_id}/reject")
def reject(approval_id: str, body: Decision | None = None) -> dict[str, Any]:
    by = (body or Decision()).decided_by
    with session_scope() as s:
        try:
            appr = approvals_svc.transition(s, approval_id.upper(), ("pending",), "rejected", by)
        except DomainError as exc:
            raise HTTPException(409, str(exc)) from exc
        cascaded = []
        if appr.action_type == "schedule_session":  # no class -> its parent messages make no sense
            for n in approvals_svc.open_for(s, appr.conversation_id, ("send_notifications",)):
                if n.payload.get("session_approval_id") == appr.id:
                    approvals_svc.transition(s, n.id, ("pending",), "cancelled", by)
                    cascaded.append(n.id)
        out = approvals_svc.describe(appr)
        out["cascaded_cancellations"] = cascaded
        return out


@app.get("/api/usage")
def usage() -> dict[str, Any]:
    """Measured LLM usage across all chat runs (tokens reported by the provider)."""
    from sqlalchemy import func

    with session_scope() as s:
        row = s.execute(select(func.count(m.RunUsage.id), func.sum(m.RunUsage.llm_calls),
                               func.sum(m.RunUsage.input_tokens), func.sum(m.RunUsage.output_tokens),
                               func.sum(m.RunUsage.estimated_cost_usd))).one()
    return {"runs": row[0] or 0, "llm_calls": row[1] or 0, "input_tokens": row[2] or 0, "output_tokens": row[3] or 0,
            "estimated_cost_usd_if_paid": round(row[4] or 0.0, 5),
            "note": "Free-tier calls cost nothing; the estimate shows what the same tokens would cost on paid pricing."}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
