"""Score the reply agent against a labeled golden set.

    python -m reply_agent.evals.run_evals
    python -m reply_agent.evals.run_evals --json --min-accuracy 0.9
    python -m reply_agent.evals.run_evals --repeat 3

Each case runs on a fresh throwaway SQLite database with a fabricated
already-sent outbound message, so no Celery or copywriter is involved. The agent
honours WINBACK_LLM_PROVIDER, so running with a Groq key scores the real model.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Optional
from uuid import uuid4

from reply_agent.agent import handle_inbound
from reply_agent.settings import load_settings
from reply_agent.tools import TOOLS
from winback.config import settings
from winback.schemas import utcnow_iso
from winback.store import Store

GOLDEN = Path(__file__).with_name("golden_replies.jsonl")
TOOL_NAMES = {tool["function"]["name"] for tool in TOOLS}


def load_cases(path: Optional[str] = None) -> list[dict]:
    source = Path(path) if path else GOLDEN
    cases: list[dict] = []
    with open(source, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def _agent_tools(actions: list[str]) -> list[str]:
    return [action for action in actions if action in TOOL_NAMES]


def _tools_match(expected: list[str], actual: list[str]) -> bool:
    """Expected tools must appear in order; extra lookup tools are allowed."""
    index = 0
    for tool in actual:
        if index < len(expected) and tool == expected[index]:
            index += 1
    return index == len(expected)


def _run_case(case: dict, db_path: str) -> tuple[dict, float]:
    settings.sqlite_path = db_path
    store = Store(backend="sqlite")
    if case.get("handled", True):
        now = utcnow_iso()
        store.upsert_customer({"id": "cust_eval", "phone": case["phone"]})
        store.add_message(
            {
                "id": f"msg_eval_{uuid4().hex[:10]}",
                "campaign_id": "cmp_eval",
                "customer_id": "cust_eval",
                "channel": "whatsapp",
                "body": "win-back offer",
                "status": "sent",
                "created_at": now,
                "sent_at": now,
            }
        )

    started = time.perf_counter()
    result = handle_inbound(store, case["phone"], case["text"])
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return result, elapsed_ms


def evaluate(cases: Optional[list[dict]] = None, repeat: int = 1,
             delay: float = 0.0) -> dict:
    cases = cases if cases is not None else load_cases()
    repeat = max(1, repeat)
    saved = {"sqlite_path": settings.sqlite_path}
    workdir = tempfile.mkdtemp(prefix="reply_agent_eval_")
    rows: list[dict] = []
    try:
        for run in range(repeat):
            for index, case in enumerate(cases):
                db_path = os.path.join(workdir, f"run{run}_case{index}.db")
                result, elapsed_ms = _run_case(case, db_path)
                expected_handled = bool(case.get("handled", True))
                handled_match = bool(result.get("handled")) == expected_handled
                if expected_handled:
                    label_match = result.get("label") == case.get("label")
                    status_match = result.get("status") == case.get("status")
                    tools_match = _tools_match(
                        case.get("tools", []), _agent_tools(result.get("actions", []))
                    )
                else:
                    label_match = status_match = tools_match = True
                rows.append(
                    {
                        "run": run,
                        "phone": case["phone"],
                        "text": case["text"],
                        "expected": {
                            "handled": expected_handled,
                            "label": case.get("label"),
                            "status": case.get("status"),
                            "tools": case.get("tools", []),
                        },
                        "actual": {
                            "handled": result.get("handled"),
                            "label": result.get("label"),
                            "status": result.get("status"),
                            "tools": _agent_tools(result.get("actions", [])),
                            "llm": result.get("llm"),
                        },
                        "label_match": label_match,
                        "status_match": status_match,
                        "tools_match": tools_match,
                        "fallback": "fallback:rules" in result.get("actions", []),
                        "elapsed_ms": round(elapsed_ms, 1),
                        "passed": handled_match and label_match and status_match and tools_match,
                    }
                )
                if delay > 0:
                    time.sleep(delay)
    finally:
        for key, value in saved.items():
            setattr(settings, key, value)

    total = len(rows)
    passed = sum(1 for row in rows if row["passed"])
    models = sorted({row["actual"]["llm"] for row in rows if row["actual"]["llm"]})

    def ratio(predicate) -> float:
        return round(sum(1 for row in rows if predicate(row)) / total, 4) if total else 0.0

    return {
        "provider": load_settings().provider,
        "models": models,
        "cases": total,
        "passed": passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "label_accuracy": ratio(lambda row: row["label_match"]),
        "status_accuracy": ratio(lambda row: row["status_match"]),
        "tool_accuracy": ratio(lambda row: row["tools_match"]),
        "fallback_rate": ratio(lambda row: row["fallback"]),
        "avg_latency_ms": (
            round(sum(row["elapsed_ms"] for row in rows) / total, 1) if total else 0.0
        ),
        "rows": rows,
    }


def _quiet() -> None:
    for name in ("celery", "winback.campaigns", "winback.pipeline"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _print_report(score: dict) -> None:
    print("Reply agent evaluation")
    print("=" * 60)
    print(f"provider={score['provider']} models={score['models']} cases={score['cases']}")
    for row in score["rows"]:
        if row["passed"]:
            continue
        exp, act = row["expected"], row["actual"]
        print(f"FAIL run={row['run']} {row['phone']} {row['text']!r}")
        print(f"     label  exp={exp['label']} got={act['label']}")
        print(f"     status exp={exp['status']} got={act['status']}")
        print(f"     tools  exp={exp['tools']} got={act['tools']}")
    print("-" * 60)
    print(f"accuracy        {score['passed']}/{score['cases']} ({score['accuracy'] * 100:.1f}%)")
    print(f"label accuracy  {score['label_accuracy'] * 100:.1f}%")
    print(f"status accuracy {score['status_accuracy'] * 100:.1f}%")
    print(f"tool accuracy   {score['tool_accuracy'] * 100:.1f}%")
    print(f"fallback rate   {score['fallback_rate'] * 100:.1f}%")
    print(f"avg latency     {score['avg_latency_ms']} ms")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the reply agent.")
    parser.add_argument("--cases", default=None, help="path to a golden JSONL file")
    parser.add_argument("--repeat", type=int, default=1, help="number of passes")
    parser.add_argument(
        "--min-accuracy", type=float, default=0.9, help="0-1 (or 0-100) pass bar"
    )
    parser.add_argument(
        "--delay", type=float, default=0.0,
        help="seconds to sleep between cases (raise for free-tier rate limits)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable summary")
    args = parser.parse_args(argv)
    _quiet()

    threshold = args.min_accuracy / 100.0 if args.min_accuracy > 1 else args.min_accuracy
    score = evaluate(load_cases(args.cases), repeat=args.repeat, delay=max(0.0, args.delay))

    if args.json:
        print(json.dumps({k: v for k, v in score.items() if k != "rows"}, indent=2))
    else:
        _print_report(score)

    passed = score["accuracy"] >= threshold
    verdict = "PASS" if passed else "FAIL"
    print(
        f"RESULT: {verdict} (accuracy {score['accuracy'] * 100:.1f}%, "
        f"threshold {threshold * 100:.0f}%)"
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
