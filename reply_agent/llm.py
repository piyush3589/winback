"""LLM adapters for the reply agent.

Both adapters satisfy one tiny contract: ``chat(messages, tools)`` returns an
OpenAI-style assistant message dict (``content`` and/or ``tool_calls``). The
generic agent loop appends that message and runs any tool calls, so the offline
mock and the real Groq/OpenAI function-calling path share the same loop.
"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

from reply_agent.settings import AgentSettings, load_settings
from winback.replies import classify_reply
from winback.schemas import ReplyLabel

Message = dict[str, Any]


def _tool_call(name: str, args: dict, call_id: str = "call_mock") -> Message:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def _final(label: ReplyLabel) -> Message:
    return {"role": "assistant", "content": json.dumps({"label": label.value})}


def extract_reply(messages: list[Message]) -> str:
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content") or ""
        try:
            data = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            return str(content)
        if isinstance(data, dict):
            return str(data.get("reply", ""))
        return str(content)
    return ""


def offers_already_seen(messages: list[Message]) -> bool:
    return any(
        m.get("role") == "tool" and '"offers"' in (m.get("content") or "")
        for m in messages
    )


class MockReplyLLM:
    """Deterministic policy so the loop runs offline and in tests."""

    name = "mock"

    def chat(self, messages: list[Message], tools: list[dict]) -> Message:
        label = classify_reply(extract_reply(messages))
        if label == ReplyLabel.unsubscribe:
            return _final(ReplyLabel.unsubscribe)
        if label == ReplyLabel.human:
            return _tool_call("escalate_to_human", {"reason": "customer asked for a human"})
        if label == ReplyLabel.interested:
            return _tool_call("apply_offer", {"offer_code": "WIN15"})
        if label == ReplyLabel.question:
            if offers_already_seen(messages):
                return _tool_call("apply_offer", {"offer_code": "WIN15"})
            return _tool_call("list_offers", {})
        return _final(label)


class OpenAICompatReplyLLM:
    """Groq / OpenAI chat-completions with function calling over httpx.

    Retries 429 / 5xx with backoff (free tiers rate-limit quickly) and surfaces
    the response body on 4xx so a bad request is diagnosable, not just a status.
    """

    MAX_ATTEMPTS = 4

    def __init__(self, settings: AgentSettings) -> None:
        self.settings = settings
        self.name = settings.provider

    def chat(self, messages: list[Message], tools: list[dict]) -> Message:
        payload = {
            "model": self.settings.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0,
        }
        last_status = None
        for attempt in range(self.MAX_ATTEMPTS):
            response = httpx.post(
                f"{self.settings.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=payload,
                timeout=30.0,
            )
            if response.status_code == 429 or response.status_code >= 500:
                last_status = response.status_code
                time.sleep(self._backoff_seconds(response, attempt))
                continue
            if response.status_code >= 400:
                detail = response.text[:400] if response.text else response.reason_phrase
                raise RuntimeError(f"{self.name} {response.status_code}: {detail}")
            return self._clean_reply(response.json()["choices"][0]["message"])
        raise RuntimeError(
            f"{self.name} rate limited (status {last_status}) after "
            f"{self.MAX_ATTEMPTS} attempts"
        )

    @staticmethod
    def _backoff_seconds(response: httpx.Response, attempt: int) -> float:
        retry_after = response.headers.get("retry-after")
        if retry_after:
            try:
                return min(float(retry_after), 20.0)
            except ValueError:
                pass
        return min(2.0 * (attempt + 1), 20.0)

    @staticmethod
    def _clean_reply(message: dict) -> Message:
        clean: Message = {"role": "assistant", "content": message.get("content")}
        tool_calls = message.get("tool_calls")
        if tool_calls:
            clean["tool_calls"] = tool_calls
        return clean


def get_reply_llm(settings: AgentSettings | None = None):
    cfg = settings or load_settings()
    if cfg.provider in ("groq", "openai") and cfg.api_key:
        return OpenAICompatReplyLLM(cfg)
    return MockReplyLLM()
