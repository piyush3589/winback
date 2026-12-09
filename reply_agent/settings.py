"""Environment-driven settings for the standalone reply agent.

Reads the same ``WINBACK_*`` variables the rest of the app already uses, plus
two agent-specific flags. It deliberately does not import ``winback.config`` so
the package can be dropped into another entry point without pulling in the app.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

_TRUE = {"1", "true", "yes", "on"}
_DEFAULT_MODEL = "openai/gpt-oss-120b"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in _TRUE


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class AgentSettings:
    enabled: bool = False
    max_steps: int = 4
    provider: str = "mock"
    model: str = _DEFAULT_MODEL
    base_url: str = ""
    api_key: str = ""


def load_settings() -> AgentSettings:
    provider = os.getenv("WINBACK_LLM_PROVIDER", "mock").strip().lower() or "mock"
    if provider == "groq":
        base_url = os.getenv("WINBACK_LLM_BASE_URL", "").strip() or "https://api.groq.com/openai/v1"
        api_key = os.getenv("WINBACK_GROQ_API_KEY", "").strip()
    elif provider == "openai":
        base_url = os.getenv("WINBACK_LLM_BASE_URL", "").strip() or "https://api.openai.com/v1"
        api_key = os.getenv("WINBACK_OPENAI_API_KEY", "").strip()
    else:
        base_url = os.getenv("WINBACK_LLM_BASE_URL", "").strip()
        api_key = ""

    return AgentSettings(
        enabled=_env_bool("WINBACK_REPLY_AGENT_ENABLED", False),
        max_steps=max(1, _env_int("WINBACK_REPLY_AGENT_MAX_STEPS", 4)),
        provider=provider,
        model=os.getenv("WINBACK_LLM_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL,
        base_url=base_url,
        api_key=api_key,
    )
