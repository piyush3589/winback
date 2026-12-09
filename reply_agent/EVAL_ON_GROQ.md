# How to run the agent eval on Groq

Run from `C:\Users\piyush\Desktop\winback\winback-prod`.

## 1. Set the Groq environment

```powershell
$env:WINBACK_LLM_PROVIDER="groq"
$env:WINBACK_GROQ_API_KEY="gsk_..."
```

## 2. Run the eval

```powershell
python -m reply_agent.evals.run_evals --min-accuracy 0.9
```

Expected: the header shows `provider=groq models=['groq']`, followed by the
accuracy, label, status, tool, fallback, and latency lines.

## Useful variants

```powershell
# real model, machine-readable summary
python -m reply_agent.evals.run_evals --json --min-accuracy 0.9

# stability across 3 passes
python -m reply_agent.evals.run_evals --repeat 3

# free tier: slow down between cases to avoid 429s
python -m reply_agent.evals.run_evals --delay 2
```

## If you see 400 / 429

- `429 Too Many Requests` is Groq free-tier rate limiting. The client retries
  with backoff automatically; if it still trips, add `--delay 2` (or more) and
  avoid `--repeat` runs back-to-back. A high `fallback rate` after 429s is an
  infrastructure limit, not a model-quality problem.
- `400 Bad Request` now raises with the response body in the message (e.g. a
  model/tool-support issue). If it mentions tools not being supported, switch
  `WINBACK_LLM_MODEL` to a tool-capable Groq model.
- `fallback rate > 0` counts cases where the API failed and rules took over.
  Target `0%`; anything above means the model/API did not answer that turn.

## Notes

- If it still shows `models=['mock']`, the key/provider did not load. A blank
  `WINBACK_GROQ_API_KEY` intentionally falls back to the mock.
- If the API returns HTTP 400 about tools, set `WINBACK_LLM_MODEL` to a
  tool-capable Groq model (default is `openai/gpt-oss-120b`).
- `fallback rate > 0` means the model or API errored and the rule-based path
  took over. That is the signal that the model is not working correctly.
- The environment variables are session-only. To persist them, put them in
  `winback-prod\.env` (do not commit that file).

## One-liner

```powershell
$env:WINBACK_LLM_PROVIDER="groq"; $env:WINBACK_GROQ_API_KEY="gsk_..."; python -m reply_agent.evals.run_evals
```
