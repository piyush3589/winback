"""Shared Pydantic models used across the pipeline, store, and API."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().isoformat()


class Segment(str, Enum):
    lapsed = "lapsed"
    high_value = "high_value"
    all = "all"


class Channel(str, Enum):
    whatsapp = "whatsapp"
    email = "email"


class MessageStatus(str, Enum):
    queued = "queued"
    sent = "sent"
    failed = "failed"
    replied = "replied"
    converted = "converted"
    unsubscribed = "unsubscribed"


class ReplyLabel(str, Enum):
    interested = "interested"
    not_interested = "not_interested"
    unsubscribe = "unsubscribe"
    question = "question"
    human = "human"
    unknown = "unknown"


class Customer(BaseModel):
    id: str
    name: str = ""
    email: str = ""
    phone: str = ""
    locale: str = "en"
    last_order_at: Optional[str] = None
    total_orders: int = 0
    total_spend: float = 0.0
    opted_out: bool = False


class Order(BaseModel):
    id: str
    customer_id: str
    amount: float = 0.0
    created_at: str


class Campaign(BaseModel):
    id: str
    name: str
    segment: Segment
    offer: str
    status: str = "draft"  # draft | running | done
    created_at: str = Field(default_factory=utcnow_iso)


class CampaignMessage(BaseModel):
    id: str
    campaign_id: str
    customer_id: str
    channel: Channel = Channel.whatsapp
    body: str = ""
    status: MessageStatus = MessageStatus.queued
    idempotency_key: str = ""
    created_at: str = Field(default_factory=utcnow_iso)
    sent_at: Optional[str] = None
    reply_text: Optional[str] = None
    reply_label: Optional[str] = None


class SendResult(BaseModel):
    ok: bool
    provider_id: str = ""
    error: str = ""
