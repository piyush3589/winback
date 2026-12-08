"""Outbound channel adapters.

The default build is fully offline: sending is simulated and the outcome is
recorded by the campaign runner. Replace ``send_on_channel`` with a real
WhatsApp Cloud API / SMTP client for production delivery.
"""
from __future__ import annotations

from uuid import uuid4

from winback.schemas import SendResult


def send_on_channel(channel: str, recipient: str, body: str) -> SendResult:
    if not body:
        return SendResult(ok=False, error="empty body")
    if not recipient:
        return SendResult(ok=False, error="missing recipient")

    # --- production hook (left as a mock for the offline demo) -------------
    # if channel == "whatsapp": return _whatsapp_cloud_send(recipient, body)
    # if channel == "email":    return _smtp_send(recipient, body)
    # -----------------------------------------------------------------------
    return SendResult(ok=True, provider_id=f"{channel}-{uuid4().hex[:12]}")
