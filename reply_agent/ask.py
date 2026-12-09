"""Ask the reply agent one inbound message from PowerShell/terminal.

    python -m reply_agent.ask "do you have a discount?"
    python -m reply_agent.ask "yes, send it" --phone +912222222222
    python -m reply_agent.ask "STOP" --db data/ask.db

Uses a fresh temporary SQLite DB by default. Pass ``--db`` to reuse the same
database across messages (e.g. to see STOP after an earlier reply).
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from uuid import uuid4

from reply_agent.agent import handle_inbound
from winback.config import settings
from winback.schemas import utcnow_iso
from winback.store import Store


def _seed(store: Store, phone: str) -> None:
    customer = store.find_by_phone(phone)
    if not customer:
        customer_id = "cust_" + "".join(ch for ch in phone if ch.isdigit())
        store.upsert_customer({"id": customer_id, "name": "CLI", "phone": phone})
        customer = store.find_by_phone(phone)
    if customer and not store.latest_outbound_for_customer(customer["id"]):
        now = utcnow_iso()
        store.add_message(
            {
                "id": f"msg_cli_{uuid4().hex[:8]}",
                "campaign_id": "cmp_cli",
                "customer_id": customer["id"],
                "channel": "whatsapp",
                "body": "We miss you - 15% off your next order",
                "status": "sent",
                "created_at": now,
                "sent_at": now,
            }
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ask the reply agent one message.")
    parser.add_argument("text", help="the inbound reply text")
    parser.add_argument("--phone", default="+912222222222", help="customer phone")
    parser.add_argument("--db", default=None, help="sqlite path (default: temp)")
    args = parser.parse_args(argv)

    db_path = args.db or os.path.join(
        tempfile.mkdtemp(prefix="reply_agent_ask_"), "ask.db"
    )
    settings.sqlite_path = db_path
    store = Store(backend="sqlite")
    _seed(store, args.phone)

    result = handle_inbound(store, args.phone, args.text)
    print(json.dumps(result, indent=2))
    return 0 if result.get("handled") else 1


if __name__ == "__main__":
    raise SystemExit(main())
