"""Copywriting LLM: deterministic offline mock + OpenAI-compatible client."""
from __future__ import annotations

import json

from winback.config import settings


def _first_name(name: str) -> str:
    return (name or "there").split()[0]


class MockCopyWriter:
    """Deterministic, offline win-back copy. Default provider."""

    name = "mock"

    def write(self, customer: dict, segment: str, offer: str) -> tuple[str, float]:
        first = _first_name(customer.get("name", ""))
        spend = float(customer.get("total_spend") or 0)
        if segment == "high_value" and spend:
            body = (
                f"Hi {first}, as one of our top customers (₹{int(spend)} lifetime) "
                f"we'd love to welcome you back with {offer}. Reply YES to claim it, "
                f"or STOP to opt out."
            )
        else:
            body = (
                f"Hi {first}, we've missed you! Here's {offer} to pick up where you "
                f"left off. Reply YES to claim it, or STOP to opt out."
            )
        return body, 0.82


class OpenAICompatibleCopyWriter:
    """Groq / OpenAI copy generation with mock fallback on any error."""

    name = "openai"

    def __init__(self) -> None:
        if settings.llm_provider == "groq":
            self.base_url = settings.llm_base_url or "https://api.groq.com/openai/v1"
            self.api_key = settings.groq_api_key
        else:
            self.base_url = settings.llm_base_url or "https://api.openai.com/v1"
            self.api_key = settings.openai_api_key
        self.model = settings.llm_model

    def write(self, customer: dict, segment: str, offer: str) -> tuple[str, float]:
        import httpx

        system = (
            "You are a concise win-back copywriter for an e-commerce brand. Write a "
            "short, warm message (max 60 words) with a clear call to action and an "
            "opt-out line. Never invent prices."
        )
        user = json.dumps(
            {"customer_name": customer.get("name", ""), "segment": segment, "offer": offer}
        )
        try:
            resp = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "temperature": 0.6,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
                timeout=20,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"].strip()
            return content, 0.8
        except Exception:
            body, _ = MockCopyWriter().write(customer, segment, offer)
            return body, 0.5


def get_copywriter():
    if settings.llm_provider == "mock":
        return MockCopyWriter()
    if not (settings.groq_api_key or settings.openai_api_key):
        return MockCopyWriter()
    return OpenAICompatibleCopyWriter()
