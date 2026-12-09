"""Point the OpenAI Agents SDK at any OpenAI-compatible provider (Gemini, Groq, OpenRouter, Ollama, ...).

Set in .env:
  JOBHUNT_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
  JOBHUNT_LLM_API_KEY=<that provider's key>
  JOBHUNT_OPENAI_MODEL=<that provider's model name>
Leave JOBHUNT_LLM_BASE_URL unset to use OpenAI with OPENAI_API_KEY.
"""
from __future__ import annotations

from agents import set_default_openai_api, set_default_openai_client, set_tracing_disabled
from openai import AsyncOpenAI

from ..config import Settings

_configured = False


def configure_llm(settings: Settings) -> None:
    global _configured
    if _configured or not settings.llm_base_url:
        return
    if not settings.openai_model:
        raise RuntimeError("JOBHUNT_LLM_BASE_URL is set, so JOBHUNT_OPENAI_MODEL must name a model of that provider.")
    client = AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or "not-needed",  # local servers like Ollama ignore the key
        max_retries=settings.llm_max_retries,          # free tiers rate-limit (HTTP 429); back off and retry
    )
    set_default_openai_client(client, use_for_tracing=False)
    set_default_openai_api("chat_completions")  # other providers implement Chat Completions, not Responses
    set_tracing_disabled(True)                  # traces upload to OpenAI, which needs an OpenAI key
    _configured = True
