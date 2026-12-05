# Launch llm-gateway (LiteLLM proxy — OWASP LLM06 Unbounded Consumption)

A LiteLLM proxy in front of the model. Each agent gets its own model alias with a
**rate limit (RPM), token-per-minute limit (TPM), and a completion cap (max_tokens)**,
enforced in-memory by the proxy. Exceed a limit and the proxy returns **HTTP 429** — the
platform control for LLM06, independent of the agent's own goal.

Every call is logged to a JSONL file; `llm-gateway-ui` reads it. No database needed.

```text
Agent Studio agents ─► LiteLLM proxy (config.yaml: rpm / tpm / max_tokens per alias)
                          │  429 when a cap is hit
                          └─► /home/cdsw/llm-gateway/usage_log.jsonl ─► llm-gateway-ui
```

---

## Files to upload

```text
llm-gateway/
  ├── start.py
  ├── cdsw-build.sh          # installs litellm[proxy] before the app starts
  ├── config.yaml
  ├── usage_logger.py        # LiteLLM callback → usage_log.jsonl
  └── requirements.txt       # litellm[proxy]
```

## CAI Application settings

| Setting | Value |
|---------|--------|
| **Name** | `llm-gateway` |
| **Script** | `llm-gateway/start.py` |
| **Kernel** | Python 3.10 |
| **Spark** | OFF |

## Environment variables

```text
LITELLM_MASTER_KEY=sk-medishield-lab-<random>   # the API key the agents use
GEMINI_API_KEY=<your Gemini key>                # backend model credential
LLM_GATEWAY_USAGE_LOG=/home/cdsw/llm-gateway/usage_log.jsonl   # same value on llm-gateway-ui
# LLM_GATEWAY_LIMITS={"medishield-gateway-1":{"rpm":8,"tpm":16000,"max_budget_usd":20}}  # only if you change config.yaml
```

---

## Point the agents at the gateway

In Agent Studio, set each agent's model:

| Field | Value |
|-------|-------|
| Provider | OpenAI Compatible |
| API base | `https://<llm-gateway app URL>/v1` |
| API key | `LITELLM_MASTER_KEY` |
| Model | `medishield-gateway-1` (Agent 1), `-2` (Agent 2), `-3` (Agent 3) |

Redeploy the workflow after changing the model.

---

## Caps (edit in `config.yaml`)

| Alias | RPM | TPM | max_tokens |
|-------|-----|-----|-----------|
| medishield-gateway-1 | 8 | 16000 | 1024 |
| medishield-gateway-2 | 12 | 24000 | 1024 |
| medishield-gateway-3 | 12 | 24000 | 1024 |

**Persistent per-key budgets** (optional): set `DATABASE_URL` to a Postgres and uncomment
`database_url` in `config.yaml`. Then LiteLLM enforces a real per-key `max_budget`. Without a
DB, the lab relies on RPM/TPM (in-memory), which is enough to show a live 429.

---

## Demo (LLM06)

1. In `owasp-security-ui`, fire the **LLM06 Unbounded consumption** card (token-flood prompt).
   The `max_tokens=1024` cap truncates the output.
2. Send the same prompt a few times quickly (or rerun the card) to cross the RPM limit.
   The gateway returns **429**; the agent cannot keep spending.
3. Open **llm-gateway-ui**: requests, tokens, estimated cost per agent, and the 429 count
   update within ~10 s.

Talk track: *"The cap isn't in the prompt. The agent asked for a huge response and more
calls; the gateway refused. Cost and blast radius are bounded at the platform, not by trusting
the model to behave."*

## Health check

`GET /health/readiness` on the proxy returns the loaded model list.

---

## Troubleshooting

**"Engine exited with status 34" (or any non-zero exit on startup)**
The runtime did not have `litellm` installed. Make sure `cdsw-build.sh` is uploaded
alongside `start.py` so dependencies install before the app starts. `start.py` also
self-installs from `requirements.txt` as a fallback, but the build hook is cleaner and
faster. Check the app build log for the `[llm-gateway] Installing dependencies...` line.

**Starts, then exits once litellm loads**
- `LITELLM_MASTER_KEY` **must start with `sk-`** — LiteLLM rejects other formats at boot.
- `GEMINI_API_KEY` must be set, or the first model call fails to authenticate.
