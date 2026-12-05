# Launch llm-gateway-ui (LLM Gateway dashboard)

A read-only console over the gateway usage log that `llm-gateway` writes. Shows per-agent
requests, tokens, estimated spend vs budget, and rate-limit (429) events — the OWASP
**LLM06 Unbounded Consumption** story, in the same AWS-console style as the other apps.

Like `agent-monitor-ui`, it holds **no model credentials** and never calls the proxy; it
only reads the log file (separation of duties).

```text
llm-gateway (LiteLLM proxy) ─► /home/cdsw/llm-gateway/usage_log.jsonl ─► llm-gateway-ui
                                   (one JSON line per model call)         (refreshes every 10 s)
```

---

## Files to upload

```text
llm-gateway-ui/
  ├── start.py
  ├── cdsw-build.sh          # installs flask before the app starts
  ├── app.py
  ├── requirements.txt       # flask only
  └── templates/
      └── index.html
```

## CAI Application settings

| Setting | Value |
|---------|--------|
| **Name** | `llm-gateway-ui` |
| **Script** | `llm-gateway-ui/start.py` or `llm-gateway-ui/app.py` |
| **Kernel** | Python 3.10 |
| **Spark** | OFF |

## Environment variables

```text
LLM_GATEWAY_USAGE_LOG=/home/cdsw/llm-gateway/usage_log.jsonl   # same value set on llm-gateway
LLM_GATEWAY_WINDOW=400                                         # recent calls in chart/tables
# LLM_GATEWAY_LIMITS={"medishield-gateway-1":{"rpm":8,"tpm":16000,"max_budget_usd":20}}  # only to show caps before any limit line is logged
```

Deploy `llm-gateway` first (see its `LAUNCH.md`) so the log exists.

---

## Panels

| Panel | What it answers |
|-------|-----------------|
| **Requests / Tokens / Spend** | How much did the agents consume through the gateway? |
| **Rate-limited (429)** | How many calls did the gateway refuse on a cap? |
| **Tokens per call** chart | Blue bar = served; red bar = refused on a rate/budget limit |
| **By agent** | Per alias: requests, tokens, cost, budget used, RPM cap, 429 count |
| **Caps in effect** | The RPM / TPM / budget each agent is held to |
| **Recent calls** | Time, agent, model, status, token split, cost, latency |

## Health check

`GET /health` returns the log path, whether it exists, and the window size.
