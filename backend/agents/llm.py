"""LLM provider factory, fallback chain and usage accounting.

One setting (LLM_PROVIDER) switches the whole app between providers. Every
provider is used through LangChain's common chat-model interface, so agent code
calls `.bind_tools()` / `.with_structured_output()` / `.ainvoke()` without caring
which one it is.

Resilience: `ResilientChatModel` holds an ordered list of models. If the first
fails (e.g. Gemini 503 "high demand" or 504 timeout), the call is retried on the
next model automatically. Measured on 2026-12-11 (free tier): gemini-3.8/3.7/3.6/3.5-flash
returned 503/504; gemini-3.5-flash-lite worked but intermittently 503'd; gemini-3.1-flash-lite
answered every call in ~1-3 s, so it is the primary and 3.5-flash-lite the fallback.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import Runnable

from backend.config import Settings, get_settings

DEFAULT_MODELS = {
    "gemini": "gemini-3.1-flash-lite",
    "groq": "openai/gpt-oss-120b",
    "openai": "gpt-5.4-mini",
    "ollama": "qwen2.5:3b",
}
DEFAULT_FALLBACKS = {
    "gemini": ["gemini-3.5-flash-lite"],
}

# USD per 1M tokens (input, output). Used only for *estimated* cost reporting.
# Gemini rates: aistudio.google.com/docs/pricing (read 2026-12-11; Flash-Lite rows
# from a page summary, to re-verify). The free tier costs $0; these rates apply
# only if billing is enabled.
PRICING_USD_PER_M = {
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "gpt-5.4-mini": (0.75, 4.50),
    "qwen2.5:3b": (0.0, 0.0),
}


class LLMConfigurationError(RuntimeError):
    pass


def model_chain(settings: Settings | None = None) -> list[str]:
    settings = settings or get_settings()
    primary = settings.llm_model or DEFAULT_MODELS[settings.llm_provider]
    fallbacks = ([m.strip() for m in settings.llm_fallback_models.split(",") if m.strip()]
                 if settings.llm_fallback_models is not None
                 else DEFAULT_FALLBACKS.get(settings.llm_provider, []))
    return [primary] + [m for m in fallbacks if m != primary]


def model_name(settings: Settings | None = None) -> str:
    return model_chain(settings)[0]


def provider_label(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    chain = model_chain(settings)
    return {
        "provider": settings.llm_provider,
        "model": chain[0],
        "fallbacks": chain[1:],
        "mode": "OFFLINE (local Ollama, lower quality)" if settings.llm_provider == "ollama" else "ONLINE",
    }


def _build_one(settings: Settings, name: str) -> BaseChatModel:
    provider = settings.llm_provider
    if provider == "gemini":
        if not settings.google_api_key:
            raise LLMConfigurationError("GOOGLE_API_KEY is not set. Add it to .env (see .env.example).")
        from langchain_google_genai import ChatGoogleGenerativeAI

        # Gemini 3 models use fixed sampling defaults, so temperature is not sent.
        return ChatGoogleGenerativeAI(model=name, google_api_key=settings.google_api_key,
                                      timeout=settings.llm_timeout_seconds, max_retries=settings.llm_max_retries)
    if provider in ("groq", "openai"):
        key = settings.groq_api_key if provider == "groq" else settings.openai_api_key
        if not key:
            raise LLMConfigurationError(f"{provider.upper()}_API_KEY is not set. Add it to .env.")
        from langchain_openai import ChatOpenAI

        base_url = "https://api.groq.com/openai/v1" if provider == "groq" else None
        return ChatOpenAI(model=name, api_key=key, base_url=base_url, temperature=settings.llm_temperature,
                          timeout=settings.llm_timeout_seconds, max_retries=settings.llm_max_retries)
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=name, base_url=settings.ollama_base_url, temperature=settings.llm_temperature)
    raise LLMConfigurationError(f"Unknown LLM_PROVIDER '{provider}'.")


COOLDOWN_SECONDS = 60.0
RETRY_PAUSE_SECONDS = 2.0
# model name -> monotonic time until which it is skipped (process-wide circuit breaker)
_cooldown_until: dict[str, float] = {}


def _is_transient(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}"
    return any(s in text for s in ("503", "504", "429", "UNAVAILABLE", "DEADLINE", "RESOURCE_EXHAUSTED",
                                   "Timeout", "timed out", "overloaded", "high demand"))


class _FallbackRunnable:
    """Tries each (model name, runnable) in order; skips models in cooldown.

    A transient failure (503/504/429/timeout) puts that model in a 60 s cooldown so
    the next calls go straight to a healthy model instead of paying the failure again.
    Non-transient errors (bad request, auth) are raised immediately.
    """

    def __init__(self, candidates: list[tuple[str, Runnable]]) -> None:
        self.candidates = candidates

    async def ainvoke(self, messages: Any, **kwargs: Any) -> Any:
        import time

        from backend.mcp_client.hub import current_event_sink

        now = time.monotonic()
        healthy = [c for c in self.candidates if _cooldown_until.get(c[0], 0) <= now]
        # models in cooldown are not dropped, only moved to the end (last resort)
        ordered = healthy + [c for c in self.candidates if c not in healthy]
        sink = current_event_sink.get()
        attempts = ordered + ordered[:1]  # every model once, then one retry of the first after a short pause
        for i, (name, runnable) in enumerate(attempts):
            if i == len(ordered):
                await asyncio.sleep(RETRY_PAUSE_SECONDS)
            try:
                return await runnable.ainvoke(messages, **kwargs)
            except Exception as exc:
                if not _is_transient(exc) or i == len(attempts) - 1:
                    raise
                _cooldown_until[name] = time.monotonic() + COOLDOWN_SECONDS
                if sink:
                    await sink({"type": "llm_fallback", "from_model": name, "to_model": attempts[i + 1][0],
                                "reason": str(exc)[:120],
                                "retry_after_pause": i + 1 == len(ordered)})
        raise RuntimeError("No model available")


class ResilientChatModel:
    """Primary model + ordered fallbacks, exposing the three methods agents use."""

    def __init__(self, models: list[BaseChatModel], names: list[str] | None = None) -> None:
        if not models:
            raise LLMConfigurationError("No LLM models configured.")
        self.models = models
        self.names = names or [getattr(m, "model", None) or getattr(m, "model_name", f"model{i}")
                               for i, m in enumerate(models)]

    def _wrap(self, build: Any) -> _FallbackRunnable:
        return _FallbackRunnable([(n, build(m)) for n, m in zip(self.names, self.models, strict=True)])

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> _FallbackRunnable:
        return self._wrap(lambda m: m.bind_tools(tools, **kwargs))

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _FallbackRunnable:
        return self._wrap(lambda m: m.with_structured_output(schema, **kwargs))

    async def ainvoke(self, messages: Any, **kwargs: Any) -> Any:
        return await self._wrap(lambda m: m).ainvoke(messages, **kwargs)


def get_chat_model(settings: Settings | None = None) -> ResilientChatModel:
    settings = settings or get_settings()
    names = model_chain(settings)
    return ResilientChatModel([_build_one(settings, name) for name in names], names)


def responding_model(message: Any) -> str | None:
    """Which model actually answered (matters when a fallback was used)."""
    meta = getattr(message, "response_metadata", None) or {}
    return meta.get("model_name") or meta.get("model")


@dataclass
class UsageTracker:
    """Accumulates token usage across all LLM calls in one chat run."""

    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    models_used: set[str] = field(default_factory=set)
    per_step: list[dict[str, Any]] = field(default_factory=list)

    def record(self, step: str, usage: dict[str, Any] | None, duration_ms: int,
               model: str | None = None) -> dict[str, Any]:
        inp = int((usage or {}).get("input_tokens", 0) or 0)
        out = int((usage or {}).get("output_tokens", 0) or 0)
        used = (model or self.model).removeprefix("models/")
        rate_in, rate_out = PRICING_USD_PER_M.get(used, (0.0, 0.0))
        self.calls += 1
        self.input_tokens += inp
        self.output_tokens += out
        self.cost_usd += inp / 1e6 * rate_in + out / 1e6 * rate_out
        self.models_used.add(used)
        entry = {"step": step, "model": used, "input_tokens": inp, "output_tokens": out, "duration_ms": duration_ms}
        self.per_step.append(entry)
        return entry

    @property
    def estimated_cost_usd(self) -> float:
        return round(self.cost_usd, 6)

    def totals(self) -> dict[str, Any]:
        return {"model": self.model, "models_used": sorted(self.models_used), "llm_calls": self.calls,
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "estimated_cost_usd_if_paid": self.estimated_cost_usd}
