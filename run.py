"""End-to-end demo: seed -> segment -> campaign -> send -> replies -> report.

    python run.py            # uses existing data or seeds it
    python run.py --reset    # wipe the SQLite DB first
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from winback import campaigns, pipeline, replies, segments
from winback.config import settings
from winback.logging_utils import configure_logging
from winback.store import get_store, reset_store


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="winback demo")
    parser.add_argument("--reset", action="store_true", help="delete the SQLite DB first")
    args = parser.parse_args(argv)

    configure_logging()
    if args.reset:
        Path(settings.sqlite_path).unlink(missing_ok=True)
        reset_store()

    store = get_store()
    print(f"backend: {store.backend}")

    print("seed:", pipeline.seed_demo(store))
    print("segments:", segments.segment_summary(store))

    created = campaigns.create_campaign(store, "Lapsed win-back", "lapsed")
    print("campaign:", created)
    print("dispatch:", campaigns.dispatch_campaign(store, created["campaign_id"]))

    print("reply c1 (YES):", replies.handle_inbound(store, "+911111111111", "yes, send it"))
    print("reply c2 (STOP):", replies.handle_inbound(store, "+912222222222", "stop"))
    print("reply c3 (question):", replies.handle_inbound(store, "+913333333333", "how much is it?"))

    report = campaigns.get_report(store, created["campaign_id"])
    print("\nreport:")
    print(json.dumps(report["campaign"], indent=2, default=str))
    print(json.dumps({k: v for k, v in report.items() if k not in ("campaign", "events")},
                     indent=2, default=str))

    print("\nsample outbound messages:")
    for message in store.get_messages(created["campaign_id"]):
        print(f"- {message['customer_id']} [{message['status']}] {message['body'][:90]}")


if __name__ == "__main__":
    main()
