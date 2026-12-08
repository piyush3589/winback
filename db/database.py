"""Database connections and schema bootstrap.

Runtime defaults to PostgreSQL when reachable (production path) and otherwise
falls back to a local SQLite file (offline/dev path), mirroring the sibling
projects. All timestamps are stored as ISO-8601 TEXT so the same SQL works on
both engines.
"""
from __future__ import annotations

import pathlib
import sqlite3
from typing import Optional

from winback.config import ROOT, settings

MIGRATIONS_DIR = ROOT / "db" / "migrations"

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL DEFAULT '',
    email         TEXT NOT NULL DEFAULT '',
    phone         TEXT NOT NULL DEFAULT '',
    locale        TEXT NOT NULL DEFAULT 'en',
    last_order_at TEXT,
    total_orders  INTEGER NOT NULL DEFAULT 0,
    total_spend   REAL NOT NULL DEFAULT 0,
    opted_out     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id          TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    amount      REAL NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_orders_customer ON orders (customer_id);

CREATE TABLE IF NOT EXISTS campaigns (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    segment    TEXT NOT NULL,
    offer      TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    campaign_id     TEXT NOT NULL,
    customer_id     TEXT NOT NULL,
    channel         TEXT NOT NULL DEFAULT 'whatsapp',
    body            TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'queued',
    idempotency_key TEXT UNIQUE,
    created_at      TEXT NOT NULL,
    sent_at         TEXT,
    reply_text      TEXT,
    reply_label     TEXT
);
CREATE INDEX IF NOT EXISTS ix_messages_campaign ON messages (campaign_id);
CREATE INDEX IF NOT EXISTS ix_messages_customer ON messages (customer_id);

CREATE TABLE IF NOT EXISTS events (
    id          TEXT PRIMARY KEY,
    campaign_id TEXT,
    message_id  TEXT,
    type        TEXT NOT NULL,
    ts          TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_events_campaign ON events (campaign_id);

CREATE TABLE IF NOT EXISTS idempotency (
    key        TEXT PRIMARY KEY,
    result     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _parse_pg_url(url: str) -> dict:
    raw = url.split("://", 1)[-1]
    creds, _, tail = raw.partition("@")
    user, _, password = creds.partition(":")
    host_port, _, database = tail.partition("/")
    host, _, port = host_port.partition(":")
    return {
        "user": user or "winback",
        "password": password or "winback",
        "host": host or "localhost",
        "port": port or "5432",
        "dbname": database.split("?")[0] or "winback",
    }


def pg_available() -> bool:
    try:
        import psycopg2

        conn = psycopg2.connect(connect_timeout=1, **_parse_pg_url(settings.database_url))
        conn.close()
        return True
    except Exception:
        return False


def pg_connect():
    import psycopg2
    from psycopg2.extras import RealDictCursor

    conn = psycopg2.connect(connect_timeout=2, **_parse_pg_url(settings.database_url))
    conn.cursor_factory = RealDictCursor
    return conn


def init_postgres(conn) -> None:
    with conn.cursor() as cur:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            cur.execute(path.read_text(encoding="utf-8"))
    conn.commit()


def sqlite_connect() -> sqlite3.Connection:
    path = pathlib.Path(settings.sqlite_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    has_schema = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='customers'"
    ).fetchone()
    if not has_schema:
        conn.executescript(SQLITE_SCHEMA)
        conn.commit()
    return conn


_ready: Optional[str] = None


def ensure_ready() -> str:
    """Return the active backend name: 'postgres' or 'sqlite'."""
    global _ready
    if _ready is not None:
        return _ready
    if pg_available():
        conn = pg_connect()
        try:
            init_postgres(conn)
        finally:
            conn.close()
        _ready = "postgres"
    else:
        sqlite_connect().close()
        _ready = "sqlite"
    return _ready


def reset_cache() -> None:
    """Force backend re-detection (used by tests after changing settings)."""
    global _ready
    _ready = None
