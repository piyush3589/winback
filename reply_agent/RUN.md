# How to run the reply agent

All commands run from `C:\Users\piyush\Desktop\winback\winback-prod`.

## 1. Install dependencies (once)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 2. Run offline (mock LLM, no key)

```powershell
python -m reply_agent.demo
```

This seeds a temporary SQLite database, dispatches a campaign, feeds four
inbound replies, and prints the agent result per message plus the campaign
report. Nothing external is required (no Postgres, no Redis, no API key).

Expected output per message:

| Reply | status | steps | actions |
| --- | --- | --- | --- |
| `STOP` | `unsubscribed` | 0 | `['guard:unsubscribe']` |
| `yes, send it` | `converted` | 1 | `['apply_offer']` |
| `do you have a discount?` | `converted` | 2 | `['list_offers', 'apply_offer']` |
| `can I talk to a real person?` | `replied` | 1 | `['escalate_to_human']` |

The result dict has `llm: "mock"` and each line includes `agent: True`.

## 3. Run the tests (optional, recommended)

```powershell
python -m pytest -q
```

Agent-only tests:

```powershell
python -m pytest tests\test_reply_agent.py -q
```

Evaluate the agent against the golden set (label + status + tool calls):

```powershell
python -m reply_agent.evals.run_evals
python -m reply_agent.evals.run_evals --json --min-accuracy 0.9
python -m reply_agent.evals.run_evals --repeat 3
```

## 4. Run with a real model (Groq)

```powershell
$env:WINBACK_LLM_PROVIDER="groq"
$env:WINBACK_GROQ_API_KEY="<your-groq-key>"
$env:WINBACK_REPLY_AGENT_ENABLED="true"
python -m reply_agent.demo
```

Expected: the same outcomes as step 2, but `llm: "groq"` instead of `"mock"`.
If it still shows `mock`, the provider/key environment variables were not set
(a blank key deliberately falls back to the mock).

Optional overrides:

```powershell
$env:WINBACK_LLM_MODEL="openai/gpt-oss-120b"   # default model
$env:WINBACK_REPLY_AGENT_MAX_STEPS="4"          # max tool-loop iterations
```

## Ask one message from PowerShell

```powershell
python -m reply_agent.ask "do you have a discount?"
python -m reply_agent.ask "yes, send it"
python -m reply_agent.ask "can I talk to a real person?"
python -m reply_agent.ask "not interested"
python -m reply_agent.ask "STOP"
```

Options:

```powershell
python -m reply_agent.ask "yes" --phone +912222222222
python -m reply_agent.ask "STOP" --db data/ask.db   # reuse a DB across messages
```

Each run prints the result dict as JSON. With Groq enabled it is the real model:

```powershell
$env:WINBACK_LLM_PROVIDER="groq"; $env:WINBACK_GROQ_API_KEY="gsk_..."
python -m reply_agent.ask "do you have a discount?"
```

## 5. Use it from your own code

```python
from winback.store import Store
from reply_agent.agent import handle_inbound

store = Store()
result = handle_inbound(store, "+912222222222", "yes, send it")
print(result)
```

The returned dict mirrors the rule-based handler and adds a trace:

```python
{
    "handled": True,
    "customer_id": "c2",
    "message_id": "msg_...",
    "label": "interested",
    "status": "converted",
    "agent": True,
    "llm": "mock",
    "steps": 1,
    "actions": ["apply_offer"],
}
```

## How to check it is working properly

- `status` is correct: `converted` / `unsubscribed` / `replied`.
- `actions` shows the expected tool calls in order (the trace is real).
- `unsubscribe` always reports `steps: 0` (the LLM is bypassed by design).
- Side effects exist: `store.get_events(campaign_id)` contains `offer_applied`
  or `handoff`, and the opted-out customer has `opted_out = 1`.
- If a model call fails, `actions` ends with `fallback:rules` and the label is
  still correct — that is the safety path, not a failure.

## Notes

- The demo uses a throwaway SQLite database and does not touch your real data.
- The package is a drop-in for `winback.replies.handle_inbound` but is not yet
  wired into the live webhook in `winback/api.py`. To use it in production, call
  it behind `WINBACK_REPLY_AGENT_ENABLED=true` with a recursion guard.
