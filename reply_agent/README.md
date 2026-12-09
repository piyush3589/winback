# Winback Reply Agent

A bounded, tool-calling LLM agent that turns inbound WhatsApp replies into
business outcomes. For a lapsed customer it can apply the win-back offer, hand
the conversation to a human, schedule a follow-up, or opt the customer out -
persisting every decision to the same `Store` the rest of the application uses.

It is a drop-in alternative to the rule-based `winback.replies.handle_inbound`:
given the same `Store`, phone, and text it returns the same core fields
(`handled`, `customer_id`, `message_id`, `label`, `status`) plus an execution
trace (`agent`, `llm`, `steps`, `actions`). The package lives in its own
directory and does not modify the existing application.

## Highlights

- **Real function calling** - Groq / OpenAI-compatible chat completions with
  native `tools` and `tool_choice`, driven by a bounded agent loop.
- **Deterministic safety guard** - `STOP` / unsubscribe intent is handled
  before the model is ever called. Opt-out is never delegated to an LLM.
- **Allow-listed tools only** - the model cannot invent tools or side effects;
  a single `run_tool` function is the only path that touches the database.
- **Graceful degradation** - on any model/HTTP error or step overrun it falls
  back to the rule-based classifier, so reliability never drops.
- **Production-aware HTTP client** - retries `429`/`5xx` with backoff (honours
  `Retry-After`), surfaces the response body on `4xx`.
- **Offline-first** - a deterministic mock model and SQLite mean the whole loop
  runs with no API key, free of charge, in tests and CI.
- **Measured** - a golden set scores label, status, and tool-call correctness,
  and reports a fallback rate so API failures are visible, not hidden.

## How it works

For each inbound message:

1. **Opt-out guard** - `stop` / `unsubscribe` / `remove` are resolved
   deterministically, before any model call.
2. **Context lookup** - the customer is found by phone and their latest
   outbound campaign message is loaded.
3. **Bounded tool loop** - up to `WINBACK_REPLY_AGENT_MAX_STEPS` turns of
   model -> tool call -> observation. The model sees only allow-listed tools.
4. **Termination** - a terminal tool (`apply_offer`, `escalate_to_human`,
   `unsubscribe`) closes the loop; otherwise the model returns a JSON label.
5. **Persistence** - the reply is written with `set_reply`, an `events` row is
   recorded (`reply`, plus `offer_applied` / `handoff` / `followup_scheduled`),
   and `opted_out` is set on unsubscribe.
6. **Fallback** - any model error or step overrun routes to the rule-based
   classifier, with `fallback:rules` appended to the trace.

```
inbound text
    |
    v
[ STOP guard ] -- unsubscribe --> persist opted_out, status=unsubscribed
    |
    v
[ bounded loop: LLM <-> tools ] -- terminal tool --> apply_offer / escalate / unsubscribe
    |
    v
[ fallback: rules ] (on error or step overrun)
    |
    v
persist reply + events, return result + trace
```

## Tools

| Tool | Arguments | Terminal | Effect |
| --- | --- | --- | --- |
| `get_customer` | - | no | profile summary (name, spend, orders, locale) |
| `get_order_history` | - | no | recent orders |
| `list_offers` | - | no | available offers (`WIN15`, `WIN20`) |
| `apply_offer` | `offer_code` | yes -> `converted` | `offer_applied` event |
| `schedule_followup` | `days` (1-30) | no | `followup_scheduled` event |
| `escalate_to_human` | `reason` (optional) | yes -> `replied` | `handoff` event |
| `unsubscribe` | - | yes -> `unsubscribed` | sets `opted_out` |

## Quick start

### Requirements

- Python 3.11+
- The `winback` package (this repository) for `Store`, `replies`, `schemas`
- `httpx` (already a project dependency)

Run commands from the `winback-prod` directory (or set `PYTHONPATH` to it so
`import reply_agent` resolves).

### Run the offline demo

```powershell
python -m reply_agent.demo
```

This seeds a throwaway database, dispatches a campaign to four synthetic
customers, and runs four representative replies (`STOP`, `yes, send it`,
`do you have a discount?`, `can I talk to a real person?`) through the agent
using the deterministic mock model.

### Ask a single message (CLI)

```powershell
python -m reply_agent.ask "do you have a discount?"
python -m reply_agent.ask "yes, send it"
python -m reply_agent.ask "can I talk to a real person?"
python -m reply_agent.ask "STOP"

# a new phone is created automatically; --db reuses a database across messages
python -m reply_agent.ask "hi" --phone +919876543210
python -m reply_agent.ask "STOP" --db data/ask.db
```

Each run prints the result dictionary as JSON.

### Use it from Python

```python
from reply_agent.agent import handle_inbound

result = handle_inbound(store, "+912222222222", "yes, send it")
# {"handled": True, "label": "interested", "status": "converted",
#  "agent": True, "llm": "mock", "steps": 1, "actions": ["apply_offer"], ...}
```

Or construct the agent explicitly (e.g. to inject a fake model in tests):

```python
from reply_agent.agent import ReplyAgent

agent = ReplyAgent(store)
result = agent.handle("+912222222222", "yes, send it")
```

## Configuration

Settings are read from environment variables by `reply_agent.settings`; the
package deliberately does not import `winback.config`, so it can run under any
entry point.

| Variable | Default | Purpose |
| --- | --- | --- |
| `WINBACK_REPLY_AGENT_ENABLED` | `false` | Convenience flag for your call site. The package does **not** gate itself; see [Integration](#integration). |
| `WINBACK_REPLY_AGENT_MAX_STEPS` | `4` | Upper bound on model/tool turns. |
| `WINBACK_LLM_PROVIDER` | `mock` | `mock`, `groq`, or `openai`. |
| `WINBACK_LLM_MODEL` | `openai/gpt-oss-120b` | Model name passed to the API. |
| `WINBACK_LLM_BASE_URL` | provider default | Overrides the chat-completions base URL. |
| `WINBACK_GROQ_API_KEY` | - | Required for `provider=groq`. |
| `WINBACK_OPENAI_API_KEY` | - | Required for `provider=openai`. |

A real provider is used only when `provider` is `groq`/`openai` **and** the
matching API key is set; otherwise the agent silently uses the mock model
(`llm` in the result reports which one ran).

### Enable Groq

```powershell
$env:WINBACK_LLM_PROVIDER = "groq"
$env:WINBACK_GROQ_API_KEY = "gsk_..."
python -m reply_agent.demo
```

Requests go to `{base_url}/chat/completions` with `tools`, `tool_choice="auto"`,
and `temperature=0`.

## Output

Every call returns one dictionary:

| Field | Meaning |
| --- | --- |
| `handled` | `True` if the message was processed; `False` with a `reason` otherwise. |
| `customer_id` | Customer identifier (omitted when `handled` is `False`). |
| `message_id` | The outbound message the reply is attached to, or `null`. |
| `label` | `interested`, `not_interested`, `question`, `unknown`, `human`, `unsubscribe`. |
| `status` | `converted`, `replied`, or `unsubscribed`. |
| `agent` | Always `True` for agent-handled messages. |
| `llm` | Adapter that produced the decision (`mock`, `groq`, `openai`). |
| `steps` | Number of model turns consumed. |
| `actions` | Ordered trace of tools called (e.g. `["list_offers", "apply_offer"]`). |

An unknown phone returns:

```python
{"handled": False, "reason": "unknown_customer"}
```

## Integration

The agent is **not wired in by default** - inbound webhooks still use the
rule-based `winback.replies.handle_inbound`. To enable it, wrap the handler and
gate on the flag yourself (the package reads the flag but does not enforce it):

```python
import os

from reply_agent.agent import handle_inbound as agent_handle_inbound
from winback import replies


def handle_inbound(store, phone, text):
    if os.getenv("WINBACK_REPLY_AGENT_ENABLED", "").lower() in {"1", "true", "yes", "on"}:
        return agent_handle_inbound(store, phone, text)
    return replies.handle_inbound(store, phone, text)
```

This wrapper is safe from recursion: the agent's own fallback uses an internal
classifier and never calls back into `replies.handle_inbound`.

Recommended rollout: run the [evaluation](#evaluation) against the target model
first, enable the flag in staging, compare fallback and conversion rates, then
promote.

## Evaluation

A golden set (`reply_agent/evals/golden_replies.jsonl`, 24 cases) scores each
case on **label accuracy**, **status accuracy**, and **tool-call correctness**
(expected tools must appear in order; extra read-only lookups are allowed). Each
case runs on a fresh throwaway SQLite database with no Celery, so the score
reflects the agent only.

```powershell
python -m reply_agent.evals.run_evals
python -m reply_agent.evals.run_evals --json --min-accuracy 0.9
python -m reply_agent.evals.run_evals --repeat 3
python -m reply_agent.evals.run_evals --delay 2   # free-tier rate limits
```

The report includes a **fallback rate**; it must stay at `0%` for a real-model
run. Any value above zero means the API failed and rules took over. With
`WINBACK_LLM_PROVIDER=groq` and a key set, the same command evaluates the real
model and reports `provider=groq`.

## Tests

```powershell
pytest -q                      # full suite
pytest tests/test_reply_agent.py tests/test_agent_evals.py -q
```

Static checks:

```powershell
ruff check .
mypy reply_agent
```

## Reliability and safety

- **Opt-out before the model** - deterministic, never model-dependent.
- **Allow-listed tools** - side effects go through one `run_tool`; the model
  cannot create new tools or execute arbitrary SQL.
- **Bounded execution** - the loop is capped by `WINBACK_REPLY_AGENT_MAX_STEPS`.
- **Retries** - `429`/`5xx` retried up to 4 times with exponential backoff,
  honouring `Retry-After` (capped at 20s).
- **Diagnosable failures** - `4xx` errors raise with the response body, and
  every execution records its `actions` and `llm`.
- **Fallback** - rule-based classification whenever the model cannot be used.

## Project structure

```
reply_agent/
  agent.py                 # ReplyAgent loop, STOP guard, system prompt, finalize
  tools.py                 # allow-listed tool schemas + run_tool
  llm.py                   # MockReplyLLM, OpenAICompatReplyLLM, get_reply_llm
  settings.py              # env-driven AgentSettings
  ask.py                   # CLI: ask one message
  demo.py                  # end-to-end offline demo
  evals/
    golden_replies.jsonl   # 24 golden cases
    run_evals.py           # scorecard CLI
  README.md
  RUN.md
  ENABLE_GROQ.md
  EVAL_ON_GROQ.md
  EXAMPLES.md
  .env.example
```

## Limitations

- Not wired into the API by default; enabling it is a deliberate call-site
  change (see [Integration](#integration)).
- Single bounded agent - not a multi-agent framework, and not tuned for very
  high throughput.
- Offer catalogue (`WIN15`, `WIN20`) is static and defined in `tools.py`.
- Goldens focus on reply handling; they do not benchmark throughput or cost.
- Behavior depends on the chosen model; always evaluate before promoting a
  provider or model change.

## Further reading

- `RUN.md` - step-by-step setup and commands
- `ENABLE_GROQ.md` - enabling the real model
- `EVAL_ON_GROQ.md` - evaluating against Groq, including rate-limit notes
- `EXAMPLES.md` - example messages and expected traces
