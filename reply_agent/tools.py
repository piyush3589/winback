"""Allow-listed tools the reply agent may call.

The JSON schemas are what the model sees; ``run_tool`` is the only place that
touches the store, so the model can never invent a side effect. Terminal tools
(``apply_offer`` / ``escalate_to_human`` / ``unsubscribe``) close the loop.
"""
from __future__ import annotations

from typing import Optional

from winback.schemas import ReplyLabel
from winback.store import Store

OFFERS = [
    {"code": "WIN15", "label": "15% off your next order"},
    {"code": "WIN20", "label": "20% off orders over 2000"},
]

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_customer",
            "description": "Return the customer profile summary (name, spend, orders, locale).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_order_history",
            "description": "Return the customer's most recent orders.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_offers",
            "description": "List the win-back offers available to apply.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_offer",
            "description": "Apply an offer to the customer and mark the conversation converted.",
            "parameters": {
                "type": "object",
                "properties": {
                    "offer_code": {
                        "type": "string",
                        "enum": [offer["code"] for offer in OFFERS],
                    }
                },
                "required": ["offer_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_followup",
            "description": "Schedule a follow-up message in N days.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "minimum": 1, "maximum": 30}
                },
                "required": ["days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_human",
            "description": "Hand the conversation to a human agent.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "unsubscribe",
            "description": "Opt the customer out of all future messages.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def customer_summary(customer: dict) -> dict:
    return {
        "id": customer.get("id"),
        "name": customer.get("name", ""),
        "locale": customer.get("locale", "en"),
        "total_orders": customer.get("total_orders", 0),
        "total_spend": customer.get("total_spend", 0),
        "last_order_at": customer.get("last_order_at"),
    }


def run_tool(store: Store, customer: dict, ctx: dict, name: str,
             args: dict) -> tuple[dict, Optional[dict]]:
    """Execute one tool call. Returns ``(observation, terminal_result_or_None)``."""
    cid = customer["id"]
    campaign_id = ctx.get("campaign_id")
    message_id = ctx.get("message_id")

    if name == "get_customer":
        return {"customer": customer_summary(customer)}, None
    if name == "get_order_history":
        rows = store.fetchall(
            "SELECT id, amount, created_at FROM orders WHERE customer_id = ? "
            "ORDER BY created_at DESC",
            (cid,),
        )
        return {"orders": rows, "count": len(rows)}, None
    if name == "list_offers":
        return {"offers": OFFERS}, None
    if name == "apply_offer":
        code = str(args.get("offer_code") or OFFERS[0]["code"])
        store.add_event(campaign_id, message_id, "offer_applied", f"{cid}:{code}")
        return (
            {"applied": code},
            {
                "label": ReplyLabel.interested,
                "status": "converted",
                "action": f"apply_offer:{code}",
            },
        )
    if name == "schedule_followup":
        try:
            days = max(1, int(args.get("days", 3)))
        except (TypeError, ValueError):
            days = 3
        store.add_event(campaign_id, message_id, "followup_scheduled", f"{cid}:+{days}d")
        return {"scheduled_in_days": days}, None
    if name == "escalate_to_human":
        return {"escalated": True}, {
            "label": ReplyLabel.human,
            "status": "replied",
            "action": "escalate",
        }
    if name == "unsubscribe":
        store.set_opted_out(cid, True)
        return {"unsubscribed": True}, {
            "label": ReplyLabel.unsubscribe,
            "status": "unsubscribed",
            "action": "unsubscribe",
        }
    return {"error": f"unknown tool {name}"}, None
