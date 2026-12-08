# Winback

An AI-powered **customer reactivation engine** for WhatsApp and email. It ingests
past customers and orders, segments the lapsed (and high-value) ones, has an LLM
write a personalized win-back message, sends it through a **reliable, idempotent
Celery pipeline**, and handles inbound replies with a small classifier agent and
human handoff.

Built to model a real lifecycle-marketing product: server-side automation, LLM
copy generation, and reliable outbound messaging at scale.

## Why this exists

Re-activating a lapsed customer is far cheaper than acquiring a new one. The hard
parts are not the message text but the **pipeline around it**: computing the right
audience, personalizing at scale, never double-sending, retrying transient
failures without spamming, respecting opt-outs, and turning replies into
conversions. Winback focuses on those engineering problems.

## Features

- **Ingestion + segmentation** from raw orders into `lapsed`, `high_value`, and
  `all` segments (opt-outs always excluded, configurable lapse window).
- **LLM copy agent** with a deterministic offline `MockCopyWriter` and an
  OpenAI-compatible (Groq/OpenAI) client with automatic mock fallback.
- **Reliable delivery pipeline** on Celery + Redis: **idempotent sends**
  (per-recipient idempotency keys), **retries with exponential backoff**, and a
  **dead-letter** path for permanent failures.
- **Inbound reply handling**: WhatsApp webhook with optional HMAC signature
  verification, rule-based reply classification (interested / not interested /
  unsubscribe / question / human) and automatic opt-out + handoff events.
- **Conversion reporting**: delivered / replied / converted / unsubscribed and
  reply + conversion rates per campaign.
- **Runs fully offline** by default (mock LLM, SQLite, eager Celery) and switches
  to Postgres + Redis + a Celery worker via env vars with no code changes.

## Production hardening (Tier 1)

- **CI** (GitHub Actions): `ruff` lint + `mypy` typecheck + `pytest` on every
  push and pull request.
- **Observability**: Prometheus-format `/metrics` (plus `/metrics/json`), and
  separate `/healthz` (liveness) and `/readiness` (store reachable) probes.
- **Hardened container**: non-root user, Docker `HEALTHCHECK`, compose
  healthchecks, and a `.dockerignore`.
- **API safety**: optional `X-API-Key` auth on write endpoints, CORS middleware,
  and typed response models on the main endpoints.
- **Inbound correctness**: WhatsApp `GET hub.challenge` verification and
  **idempotent inbound dedupe** (repeated provider events are processed once).
- **Dev tooling**: `Makefile`, `pre-commit` (ruff/black/mypy), and project
  config in `pyproject.toml`.

## Architecture

```
 CSV / orders
     │
     ▼
┌─────────────┐    ┌──────────────┐    ┌───────────────┐    ┌──────────────────┐
│  ingest +   │──▶ │ segmentation │──▶ │  copy agent   │──▶ │  campaign runner │
│  stats      │    │ lapsed / vip │    │  (LLM)        │    │  (idempotent)    │
└─────────────┘    └──────────────┘    └───────────────┘    └────────┬─────────┘
                                                                     │ enqueue
                                                ┌────────────────────▼─────────┐
                                                │  Celery worker + Redis        │
                                                │  retries · backoff · DLQ      │
                                                └────────────────────┬─────────┘
                                                                     │ send
                                          ┌──────────────────────────▼─────────┐
                                          │  WhatsApp / Email channel adapters  │
                                          └──────────────────────────┬─────────┘
                                                                     │ inbound
                                                ┌────────────────────▼─────────┐
                                                │  webhook + reply classifier   │
                                                │  opt-out · conversion · handoff│
                                                └──────────────────────────────┘
```

## Quickstart (offline)

```bash
pip install -r requirements.txt
python run.py --reset
```

This seeds a demo dataset, builds a `lapsed` campaign, sends it, simulates a few
replies, and prints the campaign report. No Docker, Redis, or API keys required.

## Run the API

```bash
uvicorn winback.api:app --reload
```

Then:

```bash
curl -X POST localhost:8000/customers/import -H "content-type: application/json" -d '{"seed": true}'
curl localhost:8000/segments
curl -X POST localhost:8000/campaigns -H "content-type: application/json" \
     -d '{"name":"Winback Q1","segment":"lapsed","dispatch":true}'
curl localhost:8000/campaigns/<id>/report
curl -X POST localhost:8000/webhooks/whatsapp -H "content-type: application/json" \
     -d '{"phone":"+911111111111","text":"yes, send it"}'
```

## Run with Postgres + Redis + worker

```bash
cp .env.example .env
docker compose up --build
```

The API uses Postgres and Redis; the worker consumes send tasks. With Postgres up,
segmentation happens over the SQL store; with Redis up, the rate limiter is shared
across API replicas.

## Enabling a real LLM

Set in `.env`:

```
WINBACK_LLM_PROVIDER=groq
WINBACK_GROQ_API_KEY=...
WINBACK_LLM_MODEL=openai/gpt-oss-120b
```

The copy agent calls the model per recipient; if the call fails it transparently
falls back to the mock writer so a campaign never stalls.

## API reference

| Method | Path                              | Description                              |
|--------|-----------------------------------|------------------------------------------|
| GET    | `/healthz`                        | Health + active storage backend          |
| GET    | `/metrics`                        | Counters + p50/p95/p99 latencies         |
| POST   | `/customers/import`               | Seed demo data or import CSV paths       |
| GET    | `/segments`                       | Segment sizes                            |
| GET    | `/segments/{segment}`             | Customers in a segment                   |
| GET    | `/customers`                      | All customers                            |
| POST   | `/campaigns`                      | Create (and optionally dispatch)         |
| GET    | `/campaigns`                      | List campaigns                           |
| GET    | `/campaigns/{id}`                 | Campaign detail                          |
| POST   | `/campaigns/{id}/dispatch`        | Dispatch pending messages                |
| GET    | `/campaigns/{id}/messages`        | Per-recipient messages + statuses        |
| GET    | `/campaigns/{id}/report`          | Conversion report + event log            |
| POST   | `/webhooks/whatsapp`              | Inbound reply (optional HMAC verify)     |

## Reliability details

- **Idempotency**: each `(campaign, customer)` gets a unique send key claimed in an
  `idempotency` table via `INSERT ... ON CONFLICT DO NOTHING`. Re-delivered tasks
  are no-ops, so retries and at-least-once delivery never double-send.
- **Retries / DLQ**: the Celery task retries transient failures with exponential
  backoff and records a `dead_letter` event on permanent failure.
- **Opt-out safety**: unsubscribes mark the customer `opted_out` and are excluded
  from every future segment.
- **Idempotent dispatch**: dispatching an already-sent campaign finds no queued
  messages and does nothing.

## Project layout

```
winback/
  winback/
    api.py          FastAPI endpoints + webhook
    campaigns.py    build / dispatch / send / report
    tasks.py        Celery app (idempotent, retries, DLQ)
    segments.py     lapsed / high_value / all segmentation
    pipeline.py     CSV ingestion + demo seeding + stat rollup
    llm.py          mock + OpenAI-compatible copywriter
    channels.py     WhatsApp / email adapters (mock by default)
    replies.py      reply classifier + inbound handling
    store.py        SQLite/Postgres repository
    config.py       settings (WINBACK_ prefix)
  db/
    database.py     connections + schema bootstrap
    migrations/     Postgres DDL
  tests/            pytest suite
  run.py            one-command offline demo
```

## Tests

```bash
pytest -q
```

Covers ingestion/segmentation, campaign build + dispatch, send idempotency, reply
classification/handling, and the full API flow.

## Evaluation

A small offline eval harness scores the two things that matter — reply
classification quality and the end-to-end campaign outcome:

```bash
python -m evals.run_evals            # scorecard, exits non-zero on failure
python -m evals.run_evals --json     # machine-readable
make eval                            # same as the first command
```

- `evals/golden_replies.jsonl` — labeled inbound replies (25 cases) with
  per-label accuracy.
- `evals/golden_campaign.json` — expected segments, report metrics, events,
  opt-out, and idempotency for a seeded lapsed campaign.
- Runs fully offline (mock LLM, isolated SQLite) and is wired into CI as a gate.

