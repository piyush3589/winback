"""Offline evaluation harness for Winback.

Two suites:

* ``reply_classification`` — labeled inbound replies vs their expected label.
* ``campaign_e2e`` — segment -> create -> dispatch -> replies -> report, checked
  against a golden outcome (including idempotency and opt-out behaviour).

Run standalone (also usable as a CI gate):

    python -m evals.run_evals            # human-readable scorecard
    python -m evals.run_evals --json     # machine-readable, for tooling
    python -m evals.run_evals --min-accuracy 0.95

Exit code is 0 only when every suite passes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVAL_DIR = Path(__file__).resolve().parent
GOLDEN_REPLIES = EVAL_DIR / "golden_replies.jsonl"
GOLDEN_CAMPAIGN = EVAL_DIR / "golden_campaign.json"


def configure_isolation() -> None:
    """Force an offline SQLite store so evals never touch a real database."""
    db = Path(tempfile.gettempdir()) / "winback_eval.db"
    db.unlink(missing_ok=True)
    os.environ["WINBACK_LLM_PROVIDER"] = "mock"
    os.environ["WINBACK_LOG_LEVEL"] = "ERROR"
    os.environ["WINBACK_SQLITE_PATH"] = str(db)
    os.environ["WINBACK_DATABASE_URL"] = (
        "postgresql+psycopg2://invalid:invalid@127.0.0.1:1/none"
    )
    os.environ["WINBACK_REDIS_URL"] = "redis://127.0.0.1:1/0"


def load_reply_cases() -> list[dict]:
    with GOLDEN_REPLIES.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def eval_replies(min_accuracy: float = 1.0) -> dict:
    """Score the reply classifier against the golden labeled set."""
    from winback.replies import classify_reply

    cases = load_reply_cases()
    failures: list[dict] = []
    per_label: dict[str, dict] = {}
    for case in cases:
        expected = case["expected_label"]
        got = classify_reply(case["text"]).value
        bucket = per_label.setdefault(expected, {"total": 0, "correct": 0})
        bucket["total"] += 1
        if got == expected:
            bucket["correct"] += 1
        else:
            failures.append(
                {"id": case["id"], "text": case["text"], "expected": expected, "got": got}
            )

    total = len(cases)
    passed = total - len(failures)
    accuracy = round(passed / total, 3) if total else 0.0
    return {
        "name": "reply_classification",
        "total": total,
        "passed": passed,
        "failed": len(failures),
        "accuracy": accuracy,
        "min_accuracy": min_accuracy,
        "ok": accuracy >= min_accuracy,
        "per_label": per_label,
        "failures": failures,
    }


def eval_campaign(store=None) -> dict:
    """Score an end-to-end campaign against the golden outcome."""
    from winback import campaigns, pipeline, replies
    from winback.segments import segment_summary

    expected = json.loads(GOLDEN_CAMPAIGN.read_text(encoding="utf-8"))
    if store is None:
        from winback.store import get_store, reset_store

        reset_store()
        store = get_store()

    checks: list[dict] = []

    def check(name: str, actual, want) -> None:
        checks.append({"check": name, "expected": want, "actual": actual, "ok": actual == want})

    pipeline.seed_demo(store)
    summary = segment_summary(store)["segments"]
    for seg, want in expected["segments"].items():
        check(f"segment:{seg}", summary.get(seg), want)

    created = campaigns.create_campaign(store, "Eval", "lapsed")
    campaign_id = created["campaign_id"]
    check("campaign:recipients", created["recipients"], expected["campaign"]["recipients"])
    campaigns.dispatch_campaign(store, campaign_id)

    for phone, text in expected["replies"]:
        replies.handle_inbound(store, phone, text)

    report = store.campaign_report(campaign_id)
    for key, want in expected["report"].items():
        check(f"report:{key}", report.get(key), want)

    events = store.get_events(campaign_id)
    sent = sum(1 for e in events if e["type"] == "sent")
    replied = sum(1 for e in events if e["type"] == "reply")
    handoffs = sum(1 for e in events if e["type"] == "handoff")
    check("events:sent", sent, expected["events"]["sent"])
    check("events:reply", replied, expected["events"]["reply"])
    check("events:handoff", handoffs, expected["events"]["handoff"])

    phone = expected.get("unsubscribed_phone")
    if phone:
        customer = store.find_by_phone(phone)
        opted = int(store.get_customer(customer["id"])["opted_out"]) if customer else None
        check("unsubscribe:opted_out", opted, 1)

    campaigns.dispatch_campaign(store, campaign_id)
    sent_after = sum(1 for e in store.get_events(campaign_id) if e["type"] == "sent")
    check(
        "idempotent:no_resend",
        sent_after,
        expected["idempotent_sent_after_redispatch"],
    )

    passed = sum(1 for c in checks if c["ok"])
    return {
        "name": "campaign_e2e",
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "ok": passed == len(checks),
        "checks": checks,
    }


def _print_reply(block: dict) -> None:
    status = "PASS" if block["ok"] else "FAIL"
    print(
        f"[{status}] reply_classification  {block['passed']}/{block['total']} "
        f"(accuracy {block['accuracy']:.1%}, min {block['min_accuracy']:.0%})"
    )
    for label, bucket in sorted(block["per_label"].items()):
        print(f"    {label:<15} {bucket['correct']}/{bucket['total']}")
    for failure in block["failures"]:
        print(
            f"    x {failure['id']}: expected {failure['expected']}, "
            f"got {failure['got']} -> {failure['text']!r}"
        )


def _print_campaign(block: dict) -> None:
    status = "PASS" if block["ok"] else "FAIL"
    print(f"[{status}] campaign_e2e          {block['passed']}/{block['total']} checks")
    for check in block["checks"]:
        mark = "ok" if check["ok"] else "x "
        print(f"    {mark} {check['check']}: expected {check['expected']}, got {check['actual']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Winback offline evals")
    parser.add_argument("--min-accuracy", type=float, default=1.0)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)

    configure_isolation()
    reply_result = eval_replies(min_accuracy=args.min_accuracy)
    campaign_result = eval_campaign()
    ok = reply_result["ok"] and campaign_result["ok"]

    if args.json:
        print(json.dumps({"ok": ok, "suites": [reply_result, campaign_result]}, indent=2))
    else:
        print("Winback evaluation scorecard")
        print("=" * 60)
        _print_reply(reply_result)
        _print_campaign(campaign_result)
        print("=" * 60)
        print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
