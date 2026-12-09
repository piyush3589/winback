# How to enable Groq

## 1. Get a key

Create one at https://console.groq.com/keys.

## 2. Set the environment variables

PowerShell (current session):

```powershell
$env:WINBACK_LLM_PROVIDER="groq"
$env:WINBACK_GROQ_API_KEY="gsk_..."
$env:WINBACK_REPLY_AGENT_ENABLED="true"
```

Or put them in `winback-prod\.env` (do not commit this file):

```ini
WINBACK_LLM_PROVIDER=groq
WINBACK_GROQ_API_KEY=gsk_...
WINBACK_REPLY_AGENT_ENABLED=true
# optional:
# WINBACK_LLM_MODEL=openai/gpt-oss-120b
```

Optional overrides:

```powershell
$env:WINBACK_LLM_MODEL="openai/gpt-oss-120b"   # default
$env:WINBACK_REPLY_AGENT_MAX_STEPS="4"          # max tool-loop iterations
```

## 3. Verify

From `C:\Users\piyush\Desktop\winback\winback-prod`:

```powershell
python -m reply_agent.demo
```

Success = each result shows `llm: "groq"` instead of `"mock"`.

If it still shows `mock`, the provider/key did not load. A blank
`WINBACK_GROQ_API_KEY` intentionally falls back to the mock.

## Notes

- Default model is `openai/gpt-oss-120b`; it must support tool calling on Groq.
  If you get a 400 from the API, set `WINBACK_LLM_MODEL` to another
  tool-capable model.
- This enables Groq for the `reply_agent` package (the demo and your own code).
- The production webhook still uses the rule-based handler because the agent is
  not wired into `winback/api.py` yet. Enabling the flag alone does not change
  live traffic.
