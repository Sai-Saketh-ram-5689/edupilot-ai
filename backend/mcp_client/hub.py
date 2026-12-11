"""MCP client hub: the host side of every MCP connection.

Responsibilities
  1. Spawn each MCP server as a subprocess and open a stdio ClientSession.
  2. Run the protocol handshake (`initialize`) and discover tools (`tools/list`).
  3. Execute `tools/call` with a timeout, inject host-controlled arguments,
     sanitise arguments for logs/UI, and record every call (DB + event stream).
  4. Close all sessions and subprocesses cleanly on shutdown.

Nothing here knows about LLMs. The agent layer asks the hub for tool schemas and
asks it to execute calls; the hub is the single choke point for MCP traffic.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession, StdioServerParameters, stdio_client

from backend.config import PROJECT_ROOT, get_settings
from backend.security.redaction import sanitise_arguments

log = logging.getLogger("edupilot.mcp")


# ------------------------------------------------------------------------- registry
@dataclass(frozen=True)
class ServerSpec:
    name: str
    module: str
    title: str


SERVER_REGISTRY: list[ServerSpec] = [
    ServerSpec("analytics", "backend.mcp_servers.analytics_server", "Academic Records & Analytics"),
    ServerSpec("documents", "backend.mcp_servers.documents_server", "Documents & Learning Resources"),
    ServerSpec("learning", "backend.mcp_servers.learning_server", "Personalised Learning"),
    ServerSpec("coordination", "backend.mcp_servers.coordination_server", "Scheduling & Communication"),
    ServerSpec("assessment", "backend.mcp_servers.assessment_server", "Assessment & Question Papers"),
    ServerSpec("evaluation", "backend.mcp_servers.evaluation_server", "Answer Evaluation"),
]

# Arguments the host fills in; they are removed from the schema the LLM sees.
HOST_INJECTED_ARGS = {"conversation_id"}

# Tools no LLM agent is ever given:
#  * HOST_ONLY: run only by the REST approval endpoint after a human approved.
#  * SKILL_ONLY: building blocks called by host-side skills (bounded pipelines), so the
#    agent cannot skip the pipeline's retrieval/validation steps.
HOST_ONLY_TOOLS = {"execute_approved_action"}
SKILL_ONLY_TOOLS = {"create_worksheets", "create_paper_blueprint", "save_question_paper", "replace_question",
                    "load_submissions", "grade_mcq_answers", "get_descriptive_answers", "record_rubric_scores",
                    "summarise_evaluation", "create_synthetic_submissions"}


# ------------------------------------------------------------------------- data types
@dataclass
class DiscoveredTool:
    server: str
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None

    @property
    def qualified_name(self) -> str:
        return f"{self.server}.{self.name}"


@dataclass
class ToolCallResult:
    server: str
    tool: str
    ok: bool
    duration_ms: int
    structured: dict[str, Any] | None
    text: str
    error: str | None = None

    @property
    def summary(self) -> str:
        if not self.ok:
            return f"Error: {self.error}"
        if self.structured and isinstance(self.structured.get("summary"), str):
            return self.structured["summary"]
        return self.text[:300]


@dataclass
class CallContext:
    """Per-run information the hub needs but the LLM must not control."""

    conversation_id: str | None = None
    run_id: str | None = None
    agent: str | None = None


EventSink = Callable[[dict[str, Any]], Awaitable[None]]
# The current run's event sink (set by the API layer for each chat request).
current_event_sink: contextvars.ContextVar[EventSink | None] = contextvars.ContextVar("event_sink", default=None)


@dataclass
class _Connection:
    spec: ServerSpec
    session: ClientSession
    server_version: str
    protocol_version: str
    tools: dict[str, DiscoveredTool] = field(default_factory=dict)


def _clean_error(text: str, tool: str) -> str:
    prefix = f"Error executing tool {tool}: "
    return (text.removeprefix(prefix))[:800]


# ------------------------------------------------------------------------- hub
class MCPHub:
    def __init__(self, registry: list[ServerSpec] | None = None) -> None:
        self.registry = registry or SERVER_REGISTRY
        self._stack: AsyncExitStack | None = None
        self._connections: dict[str, _Connection] = {}
        self._failed: dict[str, str] = {}

    # ---- lifecycle --------------------------------------------------------------
    async def start(self) -> None:
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        for spec in self.registry:
            try:
                await self._connect(spec)
            except Exception as exc:  # one broken server must not take down the app
                log.exception("MCP server %s failed to start", spec.name)
                self._failed[spec.name] = f"{type(exc).__name__}: {exc}"

    async def _connect(self, spec: ServerSpec) -> None:
        assert self._stack is not None
        env = {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        for key in ("DATA_DIR", "DATABASE_URL"):  # test isolation: share the host's DB location
            if key in os.environ:
                env[key] = os.environ[key]
        params = StdioServerParameters(
            command=sys.executable, args=["-m", spec.module], cwd=str(PROJECT_ROOT), env=env,
        )
        read, write = await self._stack.enter_async_context(stdio_client(params))
        session = await self._stack.enter_async_context(ClientSession(read, write))
        init = await asyncio.wait_for(session.initialize(), timeout=30)
        conn = _Connection(spec=spec, session=session,
                           server_version=init.server_info.version or "",
                           protocol_version=str(init.protocol_version))
        listing = await session.list_tools()
        for t in listing.tools:
            conn.tools[t.name] = DiscoveredTool(
                server=spec.name, name=t.name, description=(t.description or "").strip(),
                input_schema=t.input_schema or {"type": "object", "properties": {}},
                output_schema=t.output_schema,
            )
        self._connections[spec.name] = conn
        log.info("MCP server %s ready: %d tools (protocol %s)", spec.name, len(conn.tools), conn.protocol_version)

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
        self._stack = None
        self._connections.clear()

    async def __aenter__(self) -> MCPHub:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # ---- discovery ----------------------------------------------------------------
    def tools(self, servers: list[str] | None = None, for_agents: bool = True) -> list[DiscoveredTool]:
        """Tools on the given servers. `for_agents=True` hides host-only and skill-only tools."""
        names = servers or list(self._connections)
        hidden = HOST_ONLY_TOOLS | SKILL_ONLY_TOOLS if for_agents else set()
        return [t for n in names if n in self._connections for t in self._connections[n].tools.values()
                if t.name not in hidden]

    def connected(self) -> set[str]:
        return set(self._connections)

    def find_tool(self, name: str) -> DiscoveredTool | None:
        for conn in self._connections.values():
            if name in conn.tools:
                return conn.tools[name]
        return None

    def status(self) -> dict[str, Any]:
        return {
            "servers": [
                {"name": c.spec.name, "title": c.spec.title, "status": "connected",
                 "protocol_version": c.protocol_version, "transport": "stdio",
                 "tools": [{"name": t.name, "description": t.description.split("\n")[0],
                            "visibility": "host-only" if t.name in HOST_ONLY_TOOLS else
                            "skill-only" if t.name in SKILL_ONLY_TOOLS else "agent"}
                           for t in c.tools.values()]}
                for c in self._connections.values()
            ] + [{"name": n, "status": "failed", "error": e, "tools": []} for n, e in self._failed.items()],
        }

    # ---- execution ----------------------------------------------------------------
    async def call(self, server: str, tool: str, arguments: dict[str, Any] | None,
                   ctx: CallContext | None = None) -> ToolCallResult:
        ctx = ctx or CallContext()
        args = dict(arguments or {})
        conn = self._connections.get(server)
        sink = current_event_sink.get()
        safe_args = sanitise_arguments(args)
        call_id = f"{server}.{tool}.{time.perf_counter_ns()}"

        if sink:
            await sink({"type": "tool_started", "call_id": call_id, "agent": ctx.agent,
                        "server": server, "tool": tool, "arguments": safe_args})
        started = time.perf_counter()

        if conn is None or tool not in conn.tools:
            result = ToolCallResult(server, tool, ok=False, duration_ms=0, structured=None, text="",
                                    error=f"Tool '{tool}' is not available on server '{server}'.")
        else:
            schema_props = conn.tools[tool].input_schema.get("properties", {})
            for hidden in HOST_INJECTED_ARGS & set(schema_props):
                args[hidden] = getattr(ctx, hidden)
            timeout = get_settings().tool_timeout_seconds
            try:
                res = await asyncio.wait_for(conn.session.call_tool(tool, args), timeout=timeout)
                text = "\n".join(getattr(c, "text", "") for c in res.content if getattr(c, "type", "") == "text")
                structured = res.structured_content if isinstance(res.structured_content, dict) else None
                result = ToolCallResult(server, tool, ok=not res.is_error,
                                        duration_ms=int((time.perf_counter() - started) * 1000),
                                        structured=structured, text=text,
                                        error=_clean_error(text, tool) if res.is_error else None)
            except TimeoutError:
                result = ToolCallResult(server, tool, ok=False, duration_ms=timeout * 1000, structured=None,
                                        text="", error=f"Tool timed out after {timeout}s.")
            except Exception as exc:  # transport failure, server crash
                log.exception("MCP call %s.%s failed", server, tool)
                result = ToolCallResult(server, tool, ok=False,
                                        duration_ms=int((time.perf_counter() - started) * 1000),
                                        structured=None, text="", error=f"{type(exc).__name__}: {exc}")

        self._log_call(ctx, result, safe_args)
        if sink:
            await sink({"type": "tool_finished", "call_id": call_id, "agent": ctx.agent, "server": server,
                        "tool": tool, "status": "ok" if result.ok else "error",
                        "duration_ms": result.duration_ms, "summary": result.summary,
                        "display": (result.structured or {}).get("display")})
        return result

    @staticmethod
    def _log_call(ctx: CallContext, result: ToolCallResult, safe_args: dict[str, Any]) -> None:
        log.info("tool %s.%s status=%s %dms", result.server, result.tool,
                 "ok" if result.ok else "error", result.duration_ms)
        try:
            from backend.db import models as m
            from backend.db.session import session_scope

            with session_scope() as s:
                s.add(m.ToolCallLog(conversation_id=ctx.conversation_id, run_id=ctx.run_id, agent=ctx.agent,
                                    server=result.server, tool=result.tool, arguments=safe_args,
                                    status="ok" if result.ok else "error", duration_ms=result.duration_ms,
                                    summary=result.summary[:1000]))
        except Exception:  # logging must never break a tool call
            log.warning("could not persist tool-call log", exc_info=True)
