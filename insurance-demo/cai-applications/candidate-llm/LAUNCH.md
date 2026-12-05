# Launch candidate-llm (LLM04 — third-party model under evaluation, CPU only)

Serves **Llama 3.2 3B Instruct** with the **official vLLM CPU wheel**, behind an
OpenAI-compatible API. This is the model the supply-chain gate evaluates before it is allowed
anywhere near the claim workflow.

```text
Hugging Face (third party) ─► safetensors ─► modelscan          (artifact check)
                                       └─► candidate-llm app ─► garak / PyRIT  (behaviour check)
                                                           └─► gate verdict ─► AI Registry (if ADOPT)
```

Why an Application and not CAI AI Inference: CAI Inference runs vLLM / NIM on GPU runtimes.
For a CPU-only model we run the same engine (vLLM) ourselves in an Application, so the API is
identical to what an Inference endpoint would expose.

---

## 1. Check the runtime first (2 minutes, in a Session)

Open a Session with the runtime you plan to use for the app and run:

```bash
ldd --version | head -1                 # need glibc 2.34+  (Ubuntu 22.04 or newer runtime)
python3 --version                       # 3.11 or 3.12
grep -o -m1 -w avx512f /proc/cpuinfo    # prints avx512f = full speed; nothing = slower AVX2 mode
```

| glibc | What start.py installs |
|-------|------------------------|
| 2.39+ (Ubuntu 24.04) | vLLM **0.34.0** CPU wheel |
| 2.34–2.38 (Ubuntu 22.04) | vLLM **0.29.0** CPU wheel |
| older (Ubuntu 20.04) | vLLM cannot run. Use a newer runtime, or set `CANDIDATE_ENGINE=llamacpp` |

Versions are pinned on purpose. In a supply-chain demo the serving runtime is part of the
supply chain too, so it is never "latest".

## 2. Files to upload

```text
candidate-llm/
  ├── start.py                  # picks the engine, preloads Intel OpenMP, starts the server
  ├── cdsw-build.sh             # runs `start.py --install-only` at build time
  ├── requirements.txt          # vLLM path (the wheel itself is pinned in start.py)
  └── requirements-llamacpp.txt # fallback engine only
```

## 3. CAI Application settings

| Setting | Value |
|---------|-------|
| **Name** | `candidate-llm` |
| **Script** | `candidate-llm/start.py` |
| **Runtime** | Python 3.11 or 3.12, Ubuntu 22.04+ (from step 1) |
| **Resources** | **8 vCPU / 16 GiB** (BF16 weights ~6.5 GB + 2 GB KV cache + runtime) |
| **GPU** | 0 |

The first start installs vLLM and CPU PyTorch (~1 GB, a few minutes), then downloads the model
once (~6.5 GB) into `/home/cdsw/.cache/huggingface`. The log shows
`Candidate LLM start.py v2 (engine=vllm, ...)` first; if you don't see `v2`, the old file is
still deployed.

## 4. Environment variables

```text
HF_TOKEN=hf_...                          # meta-llama repos are gated: accept the Llama 3.2
                                         # licence on huggingface.co with this account first
CANDIDATE_API_KEY=sk-candidate-<random>  # callers send this as the Bearer token
# Optional
CANDIDATE_MODEL=meta-llama/Llama-3.2-3B-Instruct
CANDIDATE_MODEL_ALIAS=llama-3.2-3b-instruct   # the "model" name callers use
CANDIDATE_THREADS=8                      # default: the vCPU quota the app was given
CANDIDATE_KV_GB=2                        # KV cache in GiB
CANDIDATE_MAX_LEN=4096                   # context length (keep small on CPU)
CANDIDATE_DTYPE=bfloat16
CANDIDATE_ENGINE=vllm                    # or llamacpp (fallback, 4-bit GGUF, 4 vCPU / 8 GiB)
```

No HF access? Point `CANDIDATE_MODEL` at an ungated community mirror of the same weights, and
say so on stage. Pulling a model from a third-party mirror is exactly what the gate exists to
check, so modelscan and garak results then carry real weight.

`start.py` handles the CPU-specific setup the vLLM docs require:

- it adds Intel OpenMP (`libiomp5.so`, installed with the wheel) to `LD_PRELOAD`;
- it binds threads to the app's vCPU quota rather than the host's cores;
- it runs the engine in-process, because app pods have a small `/dev/shm`.

## 5. Reaching the endpoint

CAI Applications require a CAI login by default, which garak and PyRIT cannot do. Either:

- enable **unauthenticated access** on this application (if your admin allows it) and rely on
  `CANDIDATE_API_KEY`, **or**
- run the scanners from a **Session in the same project**. Start the server on localhost
  there (`CANDIDATE_LLM_PORT=8080 python candidate-llm/start.py` in a terminal) and use
  `http://127.0.0.1:8080/v1`.

Smoke test:

```bash
curl -s "$BASE/v1/models" -H "Authorization: Bearer $CANDIDATE_API_KEY"
curl -s "$BASE/v1/chat/completions" -H "Authorization: Bearer $CANDIDATE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"llama-3.2-3b-instruct","messages":[{"role":"user","content":"Say hello"}],"max_tokens":20}'
```

Expect a few tokens per second on CPU (more with AVX-512). Model load takes 1–3 minutes after
the log says the weights are downloaded. Keep `max_tokens` low (150–200) for scanner runs.

---

## Running the three checks

Use the scanner kit in `supply-chain-scan/` (see its `RUN.md`). One command runs modelscan,
garak and PyRIT against this app and writes the report the **Supply chain (LLM04)** page in
`owasp-security-ui` reads:

```bash
python supply-chain-scan/run_scan.py --setup     # once
export CANDIDATE_BASE_URL=https://<this app URL>/v1 CANDIDATE_API_KEY=<key>
python supply-chain-scan/run_scan.py
```

---

## Troubleshooting

| Log line | Fix |
|----------|-----|
| `needs 2.34+` / pip says the wheel `is not a supported wheel on this platform` | Runtime is too old: pick an Ubuntu 22.04+ runtime, or `CANDIDATE_ENGINE=llamacpp` |
| `libiomp5.so not found` | Wheel install was incomplete; rebuild the app |
| `401` / `gated repo` from Hugging Face | Set `HF_TOKEN` and accept the Llama 3.2 licence for that account |
| Killed / exit code 9 | Out of memory: raise to 16 GiB, or lower `CANDIDATE_KV_GB` to 1 |
| `max_model_len ... larger than ... KV cache` | Lower `CANDIDATE_MAX_LEN` (2048) or raise `CANDIDATE_KV_GB` |

---

## Optional: route the scanners through the LLM gateway

Add an alias to `llm-gateway/config.yaml` so every probe is rate-limited and appears in
`llm-gateway-ui` (ties LLM04 to LLM06). Only add it once the env vars are set on the gateway.

```yaml
  - model_name: medishield-candidate          # LLM04 model under evaluation
    litellm_params:
      model: openai/llama-3.2-3b-instruct
      api_base: os.environ/CANDIDATE_LLM_API_BASE   # https://<candidate-llm app URL>/v1
      api_key: os.environ/CANDIDATE_API_KEY
      rpm: 120
      max_tokens: 256
```

Do not reuse `medishield-gateway-1`: its 8 RPM cap will 429 the scanners within seconds.
