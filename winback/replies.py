"""Inbound reply classification + handling (webhook -> action)."""
from __future__ import annotations

import re

from winback.schemas import ReplyLabel
from winback.store import Store

_UNSUB_WORDS = {"stop", "unsubscribe", "remove", "cancel"}
_UNSUB_PHRASES = ("opt out", "opt-out", "don't contact", "do not contact", "leave me")
_HUMAN_WORDS = {"human", "agent", "person", "representative", "support"}
_HUMAN_PHRASES = ("call me", "talk to", "speak to", "real person")
_INTERESTED_WORDS = {"yes", "yeah", "yep", "sure", "interested", "deal"}
_INTERESTED_PHRASES = ("sounds good", "send it", "count me in", "why not", "sign me up")
_NEG_INTEREST_PHRASES = ("not interested", "no interest", "uninterested", "don't care")
_NOT_INTERESTED_WORDS = {"no", "nope", "pass", "later"}
_NOT_INTERESTED_PHRASES = ("not interested", "no thanks", "no thank you", "maybe later")
_QUESTION_WORDS = {"how", "what", "when", "where", "which", "price", "cost", "discount"}


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z']+", text))


def classify_reply(text: str) -> ReplyLabel:
    t = (text or "").strip().lower()
    if not t:
        return ReplyLabel.unknown
    words = _tokens(t)

    if words & _UNSUB_WORDS or any(p in t for p in _UNSUB_PHRASES):
        return ReplyLabel.unsubscribe
    if words & _HUMAN_WORDS or any(p in t for p in _HUMAN_PHRASES):
        return ReplyLabel.human
    if any(p in t for p in _NEG_INTEREST_PHRASES) or ("not" in words and "interested" in words):
        return ReplyLabel.not_interested
    if words & _INTERESTED_WORDS or any(p in t for p in _INTERESTED_PHRASES):
        return ReplyLabel.interested
    if words & _NOT_INTERESTED_WORDS or any(p in t for p in _NOT_INTERESTED_PHRASES):
        return ReplyLabel.not_interested
    if "?" in t or words & _QUESTION_WORDS:
        return ReplyLabel.question
    return ReplyLabel.unknown


def _status_for(label: ReplyLabel) -> str:
    if label == ReplyLabel.interested:
        return "converted"
    if label == ReplyLabel.unsubscribe:
        return "unsubscribed"
    return "replied"


def handle_inbound(store: Store, phone: str, text: str) -> dict:
    customer = store.find_by_phone(phone)
    if not customer:
        return {"handled": False, "reason": "unknown_customer"}

    label = classify_reply(text)
    status = _status_for(label)
    message = store.latest_outbound_for_customer(customer["id"])

    if message:
        store.set_reply(message["id"], text, label.value, status)
    if label == ReplyLabel.unsubscribe:
        store.set_opted_out(customer["id"], True)

    campaign_id = message["campaign_id"] if message else None
    message_id = message["id"] if message else None
    store.add_event(campaign_id, message_id, "reply", f"{label.value}: {text[:120]}")
    if label == ReplyLabel.human:
        store.add_event(campaign_id, message_id, "handoff", "needs_human")

    return {
        "handled": True,
        "customer_id": customer["id"],
        "message_id": message_id,
        "label": label.value,
        "status": status,
    }
