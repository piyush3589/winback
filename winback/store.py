"""Repository layer over SQLite/Postgres.

All SQL uses ``?`` placeholders and is transparently rewritten to ``%s`` for
PostgreSQL. Returned rows are plain dicts on both backends.
"""
from __future__ import annotations

from collections import Counter
from typing import Optional
from uuid import uuid4

from db import database
from winback.schemas import utcnow_iso


class Store:
    def __init__(self, backend: Optional[str] = None) -> None:
        self.backend = backend or database.ensure_ready()
        self._pg = self.backend == "postgres"

    def _connect(self):
        return database.pg_connect() if self._pg else database.sqlite_connect()

    def _adapt(self, sql: str) -> str:
        return sql.replace("?", "%s") if self._pg else sql

    def _exec(self, conn, sql: str, params: tuple):
        if self._pg:
            cur = conn.cursor()
            cur.execute(self._adapt(sql), params)
            return cur
        return conn.execute(sql, params)

    def execute(self, sql: str, params: tuple = ()) -> int:
        conn = self._connect()
        try:
            cur = self._exec(conn, sql, params)
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    def fetchall(self, sql: str, params: tuple = ()) -> list[dict]:
        conn = self._connect()
        try:
            cur = self._exec(conn, sql, params)
            return [dict(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def fetchone(self, sql: str, params: tuple = ()) -> Optional[dict]:
        rows = self.fetchall(sql, params)
        return rows[0] if rows else None

    # -- customers ---------------------------------------------------------
    def upsert_customer(self, c: dict) -> None:
        self.execute(
            """INSERT INTO customers
                   (id, name, email, phone, locale, last_order_at,
                    total_orders, total_spend, opted_out)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   name=excluded.name, email=excluded.email,
                   phone=excluded.phone, locale=excluded.locale""",
            (
                c["id"],
                c.get("name", ""),
                c.get("email", ""),
                c.get("phone", ""),
                c.get("locale", "en"),
                c.get("last_order_at"),
                int(c.get("total_orders", 0)),
                float(c.get("total_spend", 0.0)),
                int(bool(c.get("opted_out", False))),
            ),
        )

    def upsert_order(self, o: dict) -> None:
        self.execute(
            """INSERT INTO orders (id, customer_id, amount, created_at)
               VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
            (o["id"], o["customer_id"], float(o.get("amount", 0.0)), o["created_at"]),
        )

    def get_customers(self) -> list[dict]:
        return self.fetchall("SELECT * FROM customers ORDER BY id")

    def get_customer(self, customer_id: str) -> Optional[dict]:
        return self.fetchone("SELECT * FROM customers WHERE id = ? LIMIT 1", (customer_id,))

    def find_by_phone(self, phone: str) -> Optional[dict]:
        return self.fetchone("SELECT * FROM customers WHERE phone = ? LIMIT 1", (phone,))

    def set_customer_stats(self, customer_id: str, total_orders: int,
                           total_spend: float, last_order_at: Optional[str]) -> None:
        self.execute(
            """UPDATE customers SET total_orders = ?, total_spend = ?, last_order_at = ?
               WHERE id = ?""",
            (int(total_orders), float(total_spend), last_order_at, customer_id),
        )

    def set_opted_out(self, customer_id: str, flag: bool = True) -> None:
        self.execute(
            "UPDATE customers SET opted_out = ? WHERE id = ?",
            (int(bool(flag)), customer_id),
        )

    # -- campaigns ---------------------------------------------------------
    def create_campaign(self, c: dict) -> None:
        self.execute(
            """INSERT INTO campaigns (id, name, segment, offer, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (c["id"], c["name"], c["segment"], c.get("offer", ""),
             c.get("status", "draft"), c["created_at"]),
        )

    def update_campaign_status(self, campaign_id: str, status: str) -> None:
        self.execute("UPDATE campaigns SET status = ? WHERE id = ?", (status, campaign_id))

    def get_campaign(self, campaign_id: str) -> Optional[dict]:
        return self.fetchone("SELECT * FROM campaigns WHERE id = ? LIMIT 1", (campaign_id,))

    def list_campaigns(self) -> list[dict]:
        return self.fetchall("SELECT * FROM campaigns ORDER BY created_at DESC")

    # -- messages ----------------------------------------------------------
    def add_message(self, m: dict) -> None:
        self.execute(
            """INSERT INTO messages
                   (id, campaign_id, customer_id, channel, body, status,
                    idempotency_key, created_at, sent_at, reply_text, reply_label)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (m["id"], m["campaign_id"], m["customer_id"], m.get("channel", "whatsapp"),
             m.get("body", ""), m.get("status", "queued"), m.get("idempotency_key"),
             m["created_at"], m.get("sent_at"), m.get("reply_text"), m.get("reply_label")),
        )

    def get_message(self, message_id: str) -> Optional[dict]:
        return self.fetchone("SELECT * FROM messages WHERE id = ? LIMIT 1", (message_id,))

    def get_messages(self, campaign_id: str) -> list[dict]:
        return self.fetchall(
            "SELECT * FROM messages WHERE campaign_id = ? ORDER BY created_at", (campaign_id,)
        )

    def get_pending_messages(self, campaign_id: str) -> list[dict]:
        return self.fetchall(
            "SELECT * FROM messages WHERE campaign_id = ? AND status = 'queued'",
            (campaign_id,),
        )

    def mark_sent(self, message_id: str, sent_at: str) -> None:
        self.execute(
            "UPDATE messages SET status = 'sent', sent_at = ? WHERE id = ?",
            (sent_at, message_id),
        )

    def mark_failed(self, message_id: str) -> None:
        self.execute("UPDATE messages SET status = 'failed' WHERE id = ?", (message_id,))

    def set_reply(self, message_id: str, text: str, label: str, status: str) -> None:
        self.execute(
            "UPDATE messages SET reply_text = ?, reply_label = ?, status = ? WHERE id = ?",
            (text, label, status, message_id),
        )

    def latest_outbound_for_customer(self, customer_id: str) -> Optional[dict]:
        return self.fetchone(
            """SELECT * FROM messages
               WHERE customer_id = ? AND sent_at IS NOT NULL
               ORDER BY sent_at DESC LIMIT 1""",
            (customer_id,),
        )

    # -- idempotency -------------------------------------------------------
    def claim_idempotency(self, key: str, result: str = "") -> bool:
        rowcount = self.execute(
            """INSERT INTO idempotency (key, result, created_at) VALUES (?, ?, ?)
               ON CONFLICT(key) DO NOTHING""",
            (key, result, utcnow_iso()),
        )
        return rowcount == 1

    def release_idempotency(self, key: str) -> None:
        self.execute("DELETE FROM idempotency WHERE key = ?", (key,))

    def has_idempotency(self, key: str) -> bool:
        return self.fetchone("SELECT key FROM idempotency WHERE key = ? LIMIT 1", (key,)) is not None

    # -- events ------------------------------------------------------------
    def add_event(self, campaign_id: Optional[str], message_id: Optional[str],
                  event_type: str, detail: str = "") -> None:
        self.execute(
            """INSERT INTO events (id, campaign_id, message_id, type, ts, detail)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (uuid4().hex, campaign_id, message_id, event_type, utcnow_iso(), detail),
        )

    def get_events(self, campaign_id: str) -> list[dict]:
        return self.fetchall(
            "SELECT * FROM events WHERE campaign_id = ? ORDER BY ts", (campaign_id,)
        )

    # -- reporting ---------------------------------------------------------
    def campaign_report(self, campaign_id: str) -> dict:
        messages = self.get_messages(campaign_id)
        counts = Counter(m["status"] for m in messages)
        delivered = sum(1 for m in messages if m["sent_at"])
        replied = sum(1 for m in messages if m["reply_text"])
        converted = counts.get("converted", 0)
        unsubscribed = counts.get("unsubscribed", 0)
        return {
            "campaign_id": campaign_id,
            "total": len(messages),
            "by_status": dict(counts),
            "delivered": delivered,
            "failed": counts.get("failed", 0),
            "replied": replied,
            "converted": converted,
            "unsubscribed": unsubscribed,
            "reply_rate": round(replied / delivered, 3) if delivered else 0.0,
            "conversion_rate": round(converted / delivered, 3) if delivered else 0.0,
        }


_store: Optional[Store] = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def reset_store() -> None:
    global _store
    _store = None
    database.reset_cache()
