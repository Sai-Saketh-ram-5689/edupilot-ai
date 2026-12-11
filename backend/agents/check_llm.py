"""Verify the configured LLM provider: model availability + multi-turn tool calling.

Run:  uv run python -m backend.agents.check_llm
Makes 2-3 tiny requests (a few hundred tokens). On the Gemini free tier this costs nothing.
"""

from __future__ import annotations

import asyncio
import time

from langchain_core.messages import HumanMessage, ToolMessage

from backend.agents.llm import get_chat_model, provider_label, responding_model
from backend.config import get_settings

TOOL = {
    "type": "function",
    "function": {
        "name": "filter_students",
        "description": "Find students scoring below a percentage in a subject's latest exam.",
        "parameters": {
            "type": "object",
            "properties": {
                "subject": {"type": "string", "description": "Subject name"},
                "below_pct": {"type": "number", "description": "Strict upper bound percentage"},
            },
            "required": ["subject", "below_pct"],
        },
    },
}


def list_gemini_models() -> None:
    from google import genai

    client = genai.Client(api_key=get_settings().google_api_key.get_secret_value())
    names = [m.name.removeprefix("models/") for m in client.models.list()]
    flash = sorted(n for n in names if "flash" in n)
    print(f"  {len(names)} models visible to this key; Flash family: {', '.join(flash[:12])}")


async def main() -> None:
    label = provider_label()
    print(f"Provider: {label['provider']}  model: {label['model']}  fallbacks: {label['fallbacks']}  mode: {label['mode']}")
    if label["provider"] == "gemini":
        list_gemini_models()

    llm = get_chat_model().bind_tools([TOOL])
    q = HumanMessage("Which Physics students scored below 40%?")
    t0 = time.perf_counter()
    first = await llm.ainvoke([q])
    print(f"  turn 1 ({(time.perf_counter() - t0):.1f}s) by {responding_model(first)}: tool_calls={first.tool_calls} usage={first.usage_metadata}")
    if not first.tool_calls:
        print("  FAIL: model did not call the tool.")
        return
    tc = first.tool_calls[0]
    result = ToolMessage(content='{"count": 2, "students": ["Asha (32%)", "Ravi (28%)"]}', tool_call_id=tc["id"])
    t0 = time.perf_counter()
    second = await llm.ainvoke([q, first, result])
    print(f"  turn 2 ({(time.perf_counter() - t0):.1f}s): {str(second.content)[:200]!r}")
    print("  OK: multi-turn tool calling works." if second.content else "  WARN: empty final answer.")


if __name__ == "__main__":
    asyncio.run(main())
