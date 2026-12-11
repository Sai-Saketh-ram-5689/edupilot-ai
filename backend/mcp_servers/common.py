"""Shared building blocks for EduPilot MCP servers.

Every tool returns a `ToolOutput`:
  * summary          - one or two sentences, written for the LLM and the execution panel
  * data             - the structured result (tables, stats, chart data)
  * context_updates  - *proposed* conversation-state changes (e.g. the selected student
                       group). The host applies only whitelisted keys, so a server can
                       never write arbitrary state.
  * display          - optional UI hint ("table", "chart", "stats", ...)

IMPORTANT for stdio servers: stdout is the protocol channel. Never print();
logs go to stderr via `logging`.
"""

from __future__ import annotations

import functools
import logging
import sys
from collections.abc import Callable
from typing import Any, ParamSpec

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from backend.services.common import DomainError

P = ParamSpec("P")


class ToolOutput(BaseModel):
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    context_updates: dict[str, Any] = Field(default_factory=dict)
    display: str | None = None


def configure_server_logging(name: str) -> logging.Logger:
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO,
        format=f"%(asctime)s [{name}] %(levelname)s %(message)s",
    )
    return logging.getLogger(name)


def domain_errors_as_tool_errors(fn: Callable[P, ToolOutput]) -> Callable[P, ToolOutput]:
    """Turn business-rule errors into ToolErrors whose message the model can read.

    Unexpected exceptions are left alone: the SDK masks them as a generic
    'Error executing tool' so internal details (paths, SQL) never leak to the model.
    """

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> ToolOutput:
        try:
            return fn(*args, **kwargs)
        except DomainError as exc:
            raise ToolError(str(exc)) from exc

    return wrapper
