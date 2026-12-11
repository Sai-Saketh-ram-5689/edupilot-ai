"""Per-request runtime objects shared by the supervisor, specialists and skills."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.agents.llm import UsageTracker
from backend.mcp_client.hub import EventSink, MCPHub


@dataclass
class RunRuntime:
    """Per-request dependencies (passed as LangGraph context; never checkpointed)."""

    hub: MCPHub
    llm: Any  # ResilientChatModel (or any chat model exposing bind_tools/with_structured_output/ainvoke)
    usage: UsageTracker
    emit: EventSink
    conversation_id: str
    run_id: str
    cards: list[dict[str, Any]] = field(default_factory=list)
