-- winback initial schema (PostgreSQL).
-- Mounted into /docker-entrypoint-initdb.d by docker-compose so a fresh volume
-- bootstraps itself. Timestamps are stored as ISO-8601 TEXT for portability
-- with the SQLite fallback.

CREATE TABLE IF NOT EXISTS customers (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL DEFAULT '',
    email         TEXT NOT NULL DEFAULT '',
    phone         TEXT NOT NULL DEFAULT '',
    locale        TEXT NOT NULL DEFAULT 'en',
    last_order_at TEXT,
    total_orders  INTEGER NOT NULL DEFAULT 0,
    total_spend   DOUBLE PRECISION NOT NULL DEFAULT 0,
    opted_out     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id          TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    amount      DOUBLE PRECISION NOT NULL DEFAULT 0,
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
