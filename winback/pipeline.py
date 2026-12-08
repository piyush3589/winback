"""Ingestion + demo seeding and customer-stat aggregation."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from winback.config import SEED_DIR
from winback.schemas import utcnow
from winback.store import Store


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def refresh_customer_stats(store: Store) -> int:
    """Roll raw orders up into each customer's order count, spend, last order."""
    rows = store.fetchall("SELECT customer_id, amount, created_at FROM orders")
    agg: dict[str, dict] = {}
    for r in rows:
        a = agg.setdefault(r["customer_id"], {"n": 0, "spend": 0.0, "last": None})
        a["n"] += 1
        a["spend"] += float(r["amount"] or 0)
        created = r["created_at"]
        if a["last"] is None or created > a["last"]:
            a["last"] = created
    for customer_id, a in agg.items():
        store.set_customer_stats(customer_id, a["n"], round(a["spend"], 2), a["last"])
    return len(agg)


def ingest_csv(store: Store, customers_path: str | Path, orders_path: str | Path) -> dict:
    n_customers = n_orders = 0
    with open(customers_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            store.upsert_customer(
                {
                    "id": row["id"],
                    "name": row.get("name", ""),
                    "email": row.get("email", ""),
                    "phone": row.get("phone", ""),
                    "locale": row.get("locale", "en"),
                    "opted_out": str(row.get("opted_out", "")).lower() in ("1", "true", "yes"),
                }
            )
            n_customers += 1
    with open(orders_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            store.upsert_order(
                {
                    "id": row["id"],
                    "customer_id": row["customer_id"],
                    "amount": float(row.get("amount") or 0),
                    "created_at": row["created_at"],
                }
            )
            n_orders += 1
    refresh_customer_stats(store)
    return {"customers": n_customers, "orders": n_orders}


def seed_demo(store: Store) -> dict:
    """Create a demo dataset with order dates relative to now (deterministic)."""
    now = utcnow()
    customers = [
        ("c1", "Priya", "+911111111111", "priya@example.com", False),
        ("c2", "Ravi", "+912222222222", "ravi@example.com", False),
        ("c3", "Anita", "+913333333333", "anita@example.com", False),
        ("c4", "Sam", "+914444444444", "sam@example.com", False),
        ("c5", "Divya", "+915555555555", "divya@example.com", False),
        ("c6", "Opted Out", "+916666666666", "opted@example.com", True),
    ]
    for cid, name, phone, email, opted in customers:
        store.upsert_customer(
            {"id": cid, "name": name, "phone": phone, "email": email, "locale": "en",
             "opted_out": opted}
        )

    def order(oid: str, cid: str, amount: float, days_ago: int) -> None:
        store.upsert_order(
            {"id": oid, "customer_id": cid, "amount": amount,
             "created_at": _iso(now - timedelta(days=days_ago))}
        )

    order("o1", "c1", 1500, 200)
    order("o2", "c1", 1500, 205)
    order("o3", "c2", 1500, 180)
    order("o4", "c3", 1200, 210)
    order("o5", "c3", 6800, 215)
    order("o6", "c4", 800, 10)
    order("o7", "c5", 3000, 120)
    order("o8", "c5", 3000, 130)
    order("o9", "c5", 3000, 140)
    order("o10", "c6", 2000, 300)

    refresh_customer_stats(store)
    return {"customers": len(customers), "orders": 10}


def ingest_seed_files(store: Store,
                      customers_path: Optional[str] = None,
                      orders_path: Optional[str] = None) -> dict:
    cp = Path(customers_path) if customers_path else SEED_DIR / "customers.csv"
    op = Path(orders_path) if orders_path else SEED_DIR / "orders.csv"
    return ingest_csv(store, cp, op)
