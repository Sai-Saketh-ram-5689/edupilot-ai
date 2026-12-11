"""LLM provider factory + usage accounting.

One setting (LLM_PROVIDER) switches the whole app between providers. Every
provider is used through LangChain's common chat-model interface, so agent code
calls `.bind_tools()` / `.with_structured_output()` without caring which one it is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from backend.config import Settings, get_settings

DEFAULT_MODELS = {
    "gemini": "gemini-3.8-flash",
    "groq": "openai/gpt-oss-120b",
    "openai": "gpt-5.4-mini",
    "ollama": "qwen2.5:3b",
}

# USD per 1M tokens (input, output). Used only for *estimated* cost reporting.
# Sources: aistudio.google.com/docs/pricing (read 2026-12-11); others from provider pages.
# The free tier costs $0; these rates apply only if billing is enabled.
PRICING_USD_PER_M = {
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "gpt-5.4-mini": (0.75, 4.50),
    "qwen2.5:3b": (0.0, 0.0),
}


class LLMConfigurationError(RuntimeError):
    pass


def model_name(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return settings.llm_model or DEFAULT_MODELS[settings.llm_provider]


def provider_label(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    return {
        "provider": settings.llm_provider,
        "model": model_name(settings),
        "mode": "OFFLINE (local Ollama, lower quality)" if settings.llm_provider == "ollama" else "ONLINE",
    }


def get_chat_model(settings: Settings | None = None) -> BaseChatModel:
    settings = settings or get_settings()
    provider, name = settings.llm_provider, model_name(settings)
    common = {"temperature": settings.llm_temperature, "max_retries": settings.llm_max_retries}

    if provider == "gemini":
        if not settings.google_api_key:
            raise LLMConfigurationError("GOOGLE_API_KEY is not set. Add it to .env (see .env.example).")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=name, google_api_key=settings.google_api_key,
                                      timeout=settings.llm_timeout_seconds, **common)
    if provider in ("groq", "openai"):
        key = settings.groq_api_key if provider == "groq" else settings.openai_api_key
        if not key:
            raise LLMConfigurationError(f"{provider.upper()}_API_KEY is not set. Add it to .env.")
        from langchain_openai import ChatOpenAI

        base_url = "https://api.groq.com/openai/v1" if provider == "groq" else None
        return ChatOpenAI(model=name, api_key=key, base_url=base_url,
                          timeout=settings.llm_timeout_seconds, **common)
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=name, base_url=settings.ollama_base_url, temperature=settings.llm_temperature)
    raise LLMConfigurationError(f"Unknown LLM_PROVIDER '{provider}'.")


@dataclass
class UsageTracker:
    """Accumulates token usage across all LLM calls in one chat run."""

    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    per_step: list[dict[str, Any]] = field(default_factory=list)

    def record(self, step: str, usage: dict[str, Any] | None, duration_ms: int) -> dict[str, Any]:
        inp = int((usage or {}).get("input_tokens", 0) or 0)
        out = int((usage or {}).get("output_tokens", 0) or 0)
        self.calls += 1
        self.input_tokens += inp
        self.output_tokens += out
        entry = {"step": step, "input_tokens": inp, "output_tokens": out, "duration_ms": duration_ms}
        self.per_step.append(entry)
        return entry

    @property
    def estimated_cost_usd(self) -> float:
        rate_in, rate_out = PRICING_USD_PER_M.get(self.model, (0.0, 0.0))
        return round(self.input_tokens / 1e6 * rate_in + self.output_tokens / 1e6 * rate_out, 6)

    def totals(self) -> dict[str, Any]:
        return {"model": self.model, "llm_calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "estimated_cost_usd_if_paid": self.estimated_cost_usd}
