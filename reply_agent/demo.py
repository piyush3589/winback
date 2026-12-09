"""Run a self-contained demo on a throwaway SQLite database.

    python -m reply_agent.demo

Uses the deterministic mock LLM. Set WINBACK_LLM_PROVIDER=groq and
WINBACK_GROQ_API_KEY to drive the real tool-calling model instead.
"""
from __future__ import annotations

import os
import tempfile

from db import database
from reply_agent.agent import handle_inbound
from winback import campaigns, pipeline
from winback.config import settings
from winback.store import Store

SCRIPT = [
    ("+911111111111", "STOP"),
    ("+912222222222", "yes, send it"),
    ("+913333333333", "do you have a discount?"),
    ("+915555555555", "can I talk to a real person?"),
]


def main() -> None:
    settings.sqlite_path = os.path.join(tempfile.mkdtemp(prefix="reply_agent_"), "demo.db")
    database.reset_cache()

    store = Store()
    pipeline.seed_demo(store)
    created = campaigns.create_campaign(store, "Reply agent demo", "lapsed")
    campaign_id = created["campaign_id"]
    campaigns.dispatch_campaign(store, campaign_id)
    print("campaign:", created)

    for phone, text in SCRIPT:
        print(phone, text, "->", handle_inbound(store, phone, text))

    report = campaigns.get_report(store, campaign_id)
    keys = ("total", "delivered", "replied", "converted", "unsubscribed")
    print("report:", {k: report.get(k) for k in keys})


if __name__ == "__main__":
    main()
