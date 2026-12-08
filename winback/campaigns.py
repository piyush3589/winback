"""Campaign orchestration: build, dispatch, and send individual messages."""
from __future__ import annotations

from uuid import uuid4

from winback import segments
from winback.channels import send_on_channel
from winback.config import settings
from winback.llm import get_copywriter
from winback.logging_utils import get_logger
from winback.metrics import metrics
from winback.schemas import utcnow_iso
from winback.store import Store

log = get_logger("winback.campaigns")


def _value(enum_or_str) -> str:
    return getattr(enum_or_str, "value", enum_or_str)


def create_campaign(store: Store, name: str, segment, offer: str | None = None,
                    channel: str | None = None, lapsed_days: int | None = None) -> dict:
    seg = _value(segment)
    offer = offer or settings.default_offer
    channel = channel or settings.default_channel

    recipients = segments.select_segment(store, seg, lapsed_days=lapsed_days)
    campaign_id = f"cmp_{uuid4().hex[:12]}"
    store.create_campaign(
        {
            "id": campaign_id,
            "name": name,
            "segment": seg,
            "offer": offer,
            "status": "draft",
            "created_at": utcnow_iso(),
        }
    )

    writer = get_copywriter()
    for customer in recipients:
        body, _confidence = writer.write(customer, seg, offer)
        store.add_message(
            {
                "id": f"msg_{uuid4().hex[:12]}",
                "campaign_id": campaign_id,
                "customer_id": customer["id"],
                "channel": channel,
                "body": body,
                "status": "queued",
                "idempotency_key": f"send:{campaign_id}:{customer['id']}",
                "created_at": utcnow_iso(),
            }
        )

    metrics.incr("campaigns_created")
    log.info("campaign created", extra={"campaign_id": campaign_id})
    return {
        "campaign_id": campaign_id,
        "name": name,
        "segment": seg,
        "offer": offer,
        "channel": channel,
        "recipients": len(recipients),
    }


def dispatch_campaign(store: Store, campaign_id: str) -> dict:
    campaign = store.get_campaign(campaign_id)
    if not campaign:
        raise KeyError("campaign not found")

    pending = store.get_pending_messages(campaign_id)
    store.update_campaign_status(campaign_id, "running")

    from winback import tasks  # lazy import to avoid an import cycle

    for message in pending:
        tasks.submit_send(message["id"])

    remaining = len(store.get_pending_messages(campaign_id))
    if remaining == 0:
        store.update_campaign_status(campaign_id, "done")
    log.info("campaign dispatched", extra={"campaign_id": campaign_id})
    return {"campaign_id": campaign_id, "queued": len(pending), "remaining": remaining}


def send_message(store: Store, message_id: str) -> dict:
    """Send one queued message. Idempotent: re-delivery will not double-send."""
    message = store.get_message(message_id)
    if not message:
        return {"status": "missing", "message_id": message_id}
    if message["status"] != "queued":
        return {"status": message["status"], "message_id": message_id, "skipped": True}

    key = message["idempotency_key"] or f"send:{message_id}"
    if not store.claim_idempotency(key):
        return {"status": "duplicate", "message_id": message_id, "skipped": True}

    customer = store.get_customer(message["customer_id"])
    if not customer:
        store.mark_failed(message_id)
        store.add_event(message["campaign_id"], message_id, "failed", "unknown_customer")
        store.release_idempotency(key)
        return {"status": "failed", "message_id": message_id, "error": "unknown_customer"}

    recipient = customer["phone"] if message["channel"] == "whatsapp" else customer["email"]
    result = send_on_channel(message["channel"], recipient, message["body"])

    if result.ok:
        store.mark_sent(message_id, utcnow_iso())
        store.add_event(message["campaign_id"], message_id, "sent", result.provider_id)
        metrics.incr("messages_sent")
        return {"status": "sent", "message_id": message_id, "provider_id": result.provider_id}

    store.mark_failed(message_id)
    store.add_event(message["campaign_id"], message_id, "failed", result.error)
    store.release_idempotency(key)
    metrics.incr("messages_failed")
    return {"status": "failed", "message_id": message_id, "error": result.error}


def get_report(store: Store, campaign_id: str) -> dict:
    campaign = store.get_campaign(campaign_id)
    if not campaign:
        raise KeyError("campaign not found")
    report = store.campaign_report(campaign_id)
    report["campaign"] = campaign
    report["events"] = store.get_events(campaign_id)
    return report
