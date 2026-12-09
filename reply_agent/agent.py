"""Reply agent: a bounded tool-calling loop for inbound replies.

Per inbound message:
  1. deterministic STOP/opt-out guard (never trust the model for this)
  2. bounded loop of LLM -> allow-listed tool -> observation (<= max_steps)
  3. a terminal tool (offer applied / escalated / unsubscribed) or model label
  4. persist the reply + events on the same Store the rest of the app uses

On any model error or step overrun it falls back to the rule-based classifier,
so enabling the agent never makes delivery less reliable.
"""
from __future__ import annotations

import json
from typing import Optional

from reply_agent.llm import get_reply_llm
from reply_agent.settings import AgentSettings, load_settings
from reply_agent.tools import TOOLS, customer_summary, run_tool
from winback.logging_utils import get_logger
from winback.replies import classify_reply
from winback.schemas import ReplyLabel
from winback.store import Store

log = get_logger("winback.reply_agent")

SYSTEM_PROMPT = (
    "You are a win-back assistant for a local merchant replying to a lapsed "
    "customer on WhatsApp. Follow these rules strictly:\n"
    "- Clear acceptance (yes, sure, sounds good, send it, count me in): call "
    "apply_offer with WIN15 immediately. Do not list offers first.\n"
    "- Price/discount/offer question: call list_offers, then apply_offer WIN15 "
    "on the next step.\n"
    "- Asks for a human or support: call escalate_to_human.\n"
    "- Unsubscribe intent: call unsubscribe.\n"
    '- Clear refusal: return JSON {"label": "not_interested"}.\n'
    '- Otherwise return JSON {"label": "question"} or {"label": "unknown"}.\n'
    "Only call the provided tools; never invent tools or arguments."
)


def _label_from_content(content: Optional[str], fallback: str) -> ReplyLabel:
    if content:
        try:
            data = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict) and data.get("label"):
            try:
                return ReplyLabel(str(data["label"]))
            except ValueError:
                pass
    return classify_reply(fallback)


class ReplyAgent:
    def __init__(self, store: Store, settings: AgentSettings | None = None,
                 llm=None) -> None:
        self.store = store
        self.settings = settings or load_settings()
        self.llm = llm or get_reply_llm(self.settings)

    def handle(self, phone: str, text: str) -> dict:
        customer = self.store.find_by_phone(phone)
        if not customer:
            return {"handled": False, "reason": "unknown_customer"}

        message = self.store.latest_outbound_for_customer(customer["id"])
        ctx = {
            "campaign_id": message["campaign_id"] if message else None,
            "message_id": message["id"] if message else None,
        }

        if classify_reply(text) == ReplyLabel.unsubscribe:
            return self._finalize(
                customer, text, ReplyLabel.unsubscribe, "unsubscribed",
                steps=0, actions=["guard:unsubscribe"],
            )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {"reply": text, "customer": customer_summary(customer)}
                ),
            },
        ]
        actions: list[str] = []

        for step in range(self.settings.max_steps):
            try:
                msg = self.llm.chat(messages, TOOLS)
            except Exception as exc:
                log.warning("reply agent llm failed, using rules: %s", exc)
                return self._fallback(customer, text, actions)

            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                label = _label_from_content(msg.get("content"), text)
                return self._finalize(
                    customer, text, label, self._status_for(label),
                    steps=step + 1, actions=actions + [f"final:{label.value}"],
                )

            for call in calls:
                fn = call.get("function") or {}
                name = str(fn.get("name", ""))
                args = self._parse_args(fn.get("arguments"))
                observation, terminal = run_tool(self.store, customer, ctx, name, args)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", "call"),
                        "content": json.dumps(observation),
                    }
                )
                actions.append(name)
                if terminal:
                    return self._finalize(
                        customer, text, terminal["label"], terminal["status"],
                        steps=step + 1, actions=actions,
                    )

        log.warning("reply agent exceeded %s steps, using rules", self.settings.max_steps)
        return self._fallback(customer, text, actions)

    @staticmethod
    def _parse_args(raw) -> dict:
        if isinstance(raw, dict):
            return raw
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _status_for(label: ReplyLabel) -> str:
        if label == ReplyLabel.interested:
            return "converted"
        if label == ReplyLabel.unsubscribe:
            return "unsubscribed"
        return "replied"

    def _fallback(self, customer: dict, text: str, actions: list[str]) -> dict:
        label = classify_reply(text)
        return self._finalize(
            customer, text, label, self._status_for(label),
            steps=len(actions), actions=actions + ["fallback:rules"],
        )

    def _finalize(self, customer: dict, text: str, label: ReplyLabel, status: str,
                  steps: int, actions: list[str]) -> dict:
        message = self.store.latest_outbound_for_customer(customer["id"])
        if message:
            self.store.set_reply(message["id"], text, label.value, status)
        if label == ReplyLabel.unsubscribe:
            self.store.set_opted_out(customer["id"], True)

        campaign_id = message["campaign_id"] if message else None
        message_id = message["id"] if message else None
        self.store.add_event(campaign_id, message_id, "reply", f"{label.value}: {text[:120]}")
        if label == ReplyLabel.human:
            self.store.add_event(campaign_id, message_id, "handoff", "needs_human")

        return {
            "handled": True,
            "customer_id": customer["id"],
            "message_id": message_id,
            "label": label.value,
            "status": status,
            "agent": True,
            "llm": getattr(self.llm, "name", "unknown"),
            "steps": steps,
            "actions": actions,
        }


def handle_inbound(store: Store, phone: str, text: str) -> dict:
    """Drop-in replacement for ``winback.replies.handle_inbound``."""
    return ReplyAgent(store).handle(phone, text)
