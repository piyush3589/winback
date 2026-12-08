# How to Run Winback

All commands run from the project root:

```powershell
cd C:\Users\piyush\Desktop\winback
```

Prerequisites: Python 3.11+ (Docker optional). Defaults run fully offline — no
Docker, Redis, Postgres, or API keys required (uses SQLite + eager Celery + mock
LLM).

---

## 1. Install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

(If you already have the packages installed globally you can skip the venv.)

---

## 2. One-command offline demo (fastest way to see it work)

```powershell
python run.py --reset
```

What it does:
1. Seeds 6 demo customers + 10 orders (dates relative to now).
2. Segments them (`lapsed`, `high_value`, `all`; opt-outs excluded).
3. Creates a `lapsed` campaign and has the LLM write per-customer copy.
4. Sends through the Celery pipeline (eager/inline when Redis is absent).
5. Simulates 3 replies (YES → converted, STOP → unsubscribed, question → replied).
6. Prints the conversion report and sample outbound messages.

`--reset` deletes the local SQLite DB first. Omit it to reuse existing data.

Expected output (abridged):

```
backend: sqlite
seed: {'customers': 6, 'orders': 10}
segments: {'segments': {'lapsed': 4, 'high_value': 2, 'all': 5}, ...}
campaign: {..., 'recipients': 4}
dispatch: {..., 'queued': 4, 'remaining': 0}
reply c1 (YES): {..., 'status': 'converted'}
reply c2 (STOP): {..., 'status': 'unsubscribed'}
reply c3 (question): {..., 'status': 'replied'}
report: {..., 'delivered': 4, 'converted': 1, 'reply_rate': 0.75, ...}
```

---

## 3. Run the API

```powershell
uvicorn winback.api:app --reload
```

- Interactive docs (Swagger): http://localhost:8000/docs
- Health: http://localhost:8000/healthz
- Metrics: http://localhost:8000/metrics

### Exercise it with curl

```powershell
# seed demo data
curl -X POST localhost:8000/customers/import -H "content-type: application/json" -d '{\"seed\": true}'

# view segment sizes
curl localhost:8000/segments

# create + dispatch a campaign
curl -X POST localhost:8000/campaigns -H "content-type: application/json" -d '{\"name\":\"Winback Q1\",\"segment\":\"lapsed\",\"dispatch\":true}'

# list campaigns and grab the id, then:
curl localhost:8000/campaigns/<CAMPAIGN_ID>/report
curl localhost:8000/campaigns/<CAMPAIGN_ID>/messages

# simulate an inbound reply
curl -X POST localhost:8000/webhooks/whatsapp -H "content-type: application/json" -d '{\"phone\":\"+911111111111\",\"text\":\"yes, send it\"}'
```

PowerShell alternative if `curl` misbehaves with JSON quoting — use `Invoke-RestMethod`:

```powershell
Invoke-RestMethod -Method Post -Uri localhost:8000/customers/import -ContentType "application/json" -Body '{"seed": true}'
```

---

## 4. Run the tests

```powershell
python -m pytest -q
```

Current suite: 14 tests covering ingestion/segmentation, campaign build +
dispatch, send idempotency, reply classification/handling, and the full API flow.

---

## 5. Full stack (Postgres + Redis + Celery worker)

```powershell
Copy-Item .env.example .env
docker compose up --build
```

- API: http://localhost:8000
- Postgres: `localhost:5432` (user/pass/db: `winback`)
- Redis: `localhost:6379`
- Worker: consumes `winback.send_message` tasks from the Redis queue

Stop and clean up:

```powershell
docker compose down          # keep volumes
docker compose down -v       # also delete the Postgres volume
```

---

## 6. Enable a real LLM (Groq)

Edit `.env`:

```
WINBACK_LLM_PROVIDER=groq
WINBACK_GROQ_API_KEY=your_key_here
WINBACK_LLM_MODEL=openai/gpt-oss-120b
```

The copy agent calls the model per recipient; on any error it falls back to the
offline mock so a campaign never stalls. Restart the API/worker after editing
`.env`.

For OpenAI instead:

```
WINBACK_LLM_PROVIDER=openai
WINBACK_OPENAI_API_KEY=your_key_here
WINBACK_LLM_MODEL=gpt-4o-mini
```

---

## 7. Configuration reference (env prefix `WINBACK_`)

| Variable | Default | Purpose |
|----------|---------|---------|
| `WINBACK_LLM_PROVIDER` | `mock` | `mock` \| `groq` \| `openai` |
| `WINBACK_GROQ_API_KEY` / `WINBACK_OPENAI_API_KEY` | empty | LLM credentials |
| `WINBACK_DATABASE_URL` | `postgresql+psycopg2://winback:winback@localhost:5432/winback` | Postgres; falls back to SQLite if unreachable |
| `WINBACK_SQLITE_PATH` | `data/winback.db` | SQLite fallback file |
| `WINBACK_REDIS_URL` | `redis://localhost:6379/0` | Rate limiter + Celery broker |
| `WINBACK_CELERY_BROKER_URL` | empty | Override broker; empty = Redis if up else eager |
| `WINBACK_LAPSED_DAYS` | `90` | Lapse window for the `lapsed` segment |
| `WINBACK_HIGH_VALUE_THRESHOLD` | `5000` | Spend cutoff for `high_value` |
| `WINBACK_DEFAULT_OFFER` | `15% off your next order` | Default campaign offer |
| `WINBACK_MAX_SEND_RETRIES` | `3` | Send retry attempts |
| `WINBACK_RATE_LIMIT_PER_MINUTE` | `60` | API rate limit |
| `WINBACK_WHATSAPP_SECRET` | empty | If set, verify `X-Hub-Signature-256` on inbound webhook |
| `WINBACK_WHATSAPP_VERIFY_TOKEN` | empty | If set, required for `GET` `hub.challenge` verification |
| `WINBACK_API_KEY` | empty | If set, require `X-API-Key` on write endpoints |
| `WINBACK_CORS_ORIGINS` | `*` | Comma-separated allowed CORS origins |
| `WINBACK_LOG_LEVEL` | `INFO` | Log level |

---

## 8. Optional: import your own CSV instead of the demo

CSV column formats (see `data/seed/`):

- `customers.csv`: `id,name,email,phone,locale,opted_out`
- `orders.csv`: `id,customer_id,amount,created_at`

```powershell
curl -X POST localhost:8000/customers/import -H "content-type: application/json" -d '{"customers_path":"data/seed/customers.csv","orders_path":"data/seed/orders.csv"}'
```

---

## Troubleshooting

- **`ModuleNotFoundError: winback`** → run commands from the project root
  (`C:\Users\piyush\Desktop\winback`), or activate the venv first.
- **Port 8000 in use** → `uvicorn winback.api:app --port 8001`.
- **Uses SQLite instead of Postgres** → expected when Docker/Postgres isn't up;
  `/healthz` reports the active backend.
- **Tasks run inline (no worker)** → expected; Celery runs eagerly when Redis is
  unreachable. Start `docker compose up` for the real worker/queue.
- **Want a clean slate** → `python run.py --reset` (deletes `data/winback.db`).
