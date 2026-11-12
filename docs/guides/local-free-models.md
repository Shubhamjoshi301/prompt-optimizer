# Guide — Running with Free or Local Models

| | |
|---|---|
| **Status** | Draft v1 |
| **Date** | 2026-11-12 |
| **Audience** | Admins and developers setting up the tool without Vertex AI, or with zero model spend |
| **Related** | Requirements [§5.9 Model providers](../requirements-and-design.md#59-model-providers-prv) · [HLD-15](../design/01-high-level-design.md#hld-15-model-providers) · [LLD-23 Model catalog](../design/03-low-level-design.md#lld-23-model-catalog-and-provider-routing) |

> **Model names, versions, and hardware numbers below are examples as of writing.** Open models change quickly. Check the [Ollama library](https://ollama.com/library) or Hugging Face for current equivalents, and always **pin** what you choose (step 5).

---

## 1. Decide before you install

**1. Which model will the prompt be deployed on?** Prompts tuned on one model often don't carry over to another. A free model works well as the target **only if you will deploy on that same model**. Otherwise, use free models for the **judge**, the **optimizer**, or **development**, and keep the target on your production model. The app warns you when the target isn't the production model (PRV-07).

| Situation | Target | Judge | Optimizer |
|---|---|---|---|
| Will deploy on a local model, zero spend | That local model | Largest local model you can run | Largest local model you can run |
| Will deploy on Gemini, low spend | Gemini | Local model (rely on deterministic pass criteria first) | Local model |
| Development, demos, CI | Small local model, or `replay` | `replay` or small local model | Small local model |

**2. Which option fits your hardware and data?**

| Option | Cost | Needs | Data leaves your machine? | Best for |
|---|---|---|---|---|
| **A. Ollama** (recommended) | Free | Windows, macOS, or Linux. GPU optional but strongly recommended. | No | Most teams. Easiest setup. |
| **B. vLLM** | Free | Linux + NVIDIA GPU | No | Higher throughput, larger datasets |
| **C. LM Studio / llama.cpp server** | Free | Any desktop | No | Single-user experiments |
| **D. Free hosted tier** (OpenAI-compatible) | Free within rate limits | API key only | **Yes.** It may be kept or used for training. | No hardware, non-sensitive data only |

Option D is **disabled by default** and blocked for experiments marked sensitive (PRV-09, SEC-07).

**3. Do your cases attach files?**
- **Images:** you need a vision model, e.g. `gemma3` (4B and larger), `qwen2.5vl`, or `llama3.2-vision`.
- **PDFs:** the OpenAI-compatible API doesn't accept PDFs. PDF cases are blocked on local models unless the PDF conversion option (PRV-11, later) is enabled. Use Gemini as the target for PDF datasets.
- **TXT:** works with any model. The text is sent as part of the prompt.

---

## 2. Hardware sizing (rough)

These are 4-bit quantized models (Ollama's default). The VRAM figures are the model weights, plus headroom for a 16k context.

| Model size | Example models | VRAM (GPU) | CPU-only? | Good for |
|---|---|---|---|---|
| 3–4B | `qwen2.5:3b`, `gemma3:4b` | ~3–4 GB | Usable, slow | CI, smoke tests |
| 7–9B | `qwen2.5:7b-instruct`, `llama3.1:8b` | ~6–8 GB | Slow (a few tokens/s) | Development target, simple judging |
| 12–14B | `gemma3:12b` (vision), `qwen2.5:14b` | ~10–12 GB | Very slow | Vision tasks, better judge |
| 27–32B | `gemma3:27b`, `qwen2.5:32b` | ~20–24 GB | Not practical | Judge and optimizer |
| 70B | `llama3.3:70b` | ~42–48 GB | No | Strongest local judge and optimizer |

Rules of thumb:
- **The judge and optimizer need the most capable model you can run.** Small models give noisy scores and weak prompt edits.
- A longer context window uses more memory. If you run out of VRAM, reduce the context size or parallelism before you switch to a smaller model.
- Running the target and the judge as two models at once needs memory for both. Otherwise Ollama swaps them in and out, which is slow.

---

## 3. Option A — Ollama

### 3a. Install

**Windows (native):**

```powershell
winget install Ollama.Ollama
```

Or download the installer from [ollama.com/download](https://ollama.com/download). Ollama runs as a background app and listens on `http://localhost:11434`.

**macOS:** install the app from [ollama.com/download](https://ollama.com/download).

**Linux:** follow the install steps on [ollama.com/download](https://ollama.com/download). Read any install script before you run it.

**Docker** (any OS; for GPU, add `--gpus=all` and install the NVIDIA Container Toolkit, or use WSL2 + NVIDIA drivers on Windows):

```bash
docker run -d --name ollama -p 127.0.0.1:11434:11434 -v ollama:/root/.ollama ollama/ollama:<pinned-version>
```

Pin a specific image version, not `latest`, so the server doesn't change under you.

### 3b. Configure the context window and parallelism

Ollama's default context window is small. **Prompts longer than the window are silently truncated**, which gives misleading results. Set these environment variables, then restart Ollama.

| Variable | Suggested | Why |
|---|---|---|
| `OLLAMA_CONTEXT_LENGTH` | `16384` (or larger if your prompts and files need it) | Must be ≥ the `context_window` in the catalog |
| `OLLAMA_NUM_PARALLEL` | `1`–`2` | Parallel requests per model. Keep it ≤ the catalog's `max_concurrency`. |
| `OLLAMA_MAX_LOADED_MODELS` | `2` | Keeps the target and judge both in memory |
| `OLLAMA_KEEP_ALIVE` | `30m` | Avoids reloading the model between cases |

On Windows (PowerShell, as the user), then quit and restart Ollama from the tray:

```powershell
[Environment]::SetEnvironmentVariable("OLLAMA_CONTEXT_LENGTH", "16384", "User")
```

Repeat the same command for the other variables. If you need a per-model setting instead, create a Modelfile with `PARAMETER num_ctx 16384` and run `ollama create`.

### 3c. Pull models

```bash
ollama pull qwen2.5:7b-instruct
```

```bash
ollama pull gemma3:12b
```

### 3d. Smoke test the OpenAI-compatible endpoint

Bash:

```bash
curl http://localhost:11434/v1/chat/completions -H "Content-Type: application/json" -d '{"model":"qwen2.5:7b-instruct","messages":[{"role":"system","content":"Reply in JSON."},{"role":"user","content":"Return {\"ok\": true}"}],"temperature":0}'
```

PowerShell:

```powershell
Invoke-RestMethod -Uri http://localhost:11434/v1/chat/completions -Method Post -ContentType "application/json" -Body '{"model":"qwen2.5:7b-instruct","messages":[{"role":"user","content":"Say hello"}],"temperature":0}'
```

A JSON response with `choices[0].message.content` and a `usage` block means the server is ready.

### 3e. Run it inside the app's Docker Compose (recommended for shared setups)

The app's `docker-compose.yml` has an optional `model-server` service under the `local-llm` profile. It **publishes no ports**, so only the worker can reach it on the internal network (SEC-07).

```yaml
services:
  model-server:
    image: ollama/ollama:<pinned-version>
    profiles: ["local-llm"]
    volumes:
      - ollama-models:/root/.ollama
    environment:
      OLLAMA_CONTEXT_LENGTH: "16384"
      OLLAMA_NUM_PARALLEL: "2"
      OLLAMA_MAX_LOADED_MODELS: "2"
      OLLAMA_KEEP_ALIVE: "30m"
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia          # remove this block for CPU-only hosts
              count: all
              capabilities: [gpu]
    networks: [internal]

volumes:
  ollama-models:
```

Start it and pull models into it:

```bash
docker compose --profile local-llm up -d
```

```bash
docker compose exec model-server ollama pull qwen2.5:7b-instruct
```

In the catalog, use `base_url: http://model-server:11434/v1`.

**If Ollama runs on the host instead** (for example, natively on Windows) and the app runs in Docker Desktop, use `base_url: http://host.docker.internal:11434/v1`. If the worker can't connect, Ollama may be listening only on loopback. You can set `OLLAMA_HOST=0.0.0.0:11434`, but **then block port 11434 from other machines with the firewall**. Ollama has no authentication.

---

## 4. Option B — vLLM (Linux + NVIDIA, higher throughput)

```bash
docker run -d --gpus all --ipc=host -p 127.0.0.1:8000:8000 -v ~/.cache/huggingface:/root/.cache/huggingface vllm/vllm-openai:<pinned-version> --model Qwen/Qwen2.5-7B-Instruct --revision <hf-commit-sha> --served-model-name qwen2.5-7b --max-model-len 16384
```

- `--revision` pins the exact Hugging Face commit. Use it as `model_pin` in the catalog.
- Gated models need a Hugging Face token. Pass it as a secret environment variable, never in the command line history.
- Catalog: `base_url: http://model-server:8000/v1`, `model_name: qwen2.5-7b`. vLLM handles many parallel requests, so `max_concurrency` can be 8–32, depending on the GPU.

## 5. Option C — LM Studio or llama.cpp server

Both expose an OpenAI-compatible server. LM Studio has a "Local Server" tab (default `http://localhost:1234/v1`). llama.cpp ships `llama-server -m model.gguf -c 16384 --port 8080`, which serves at `/v1`. Configure them like Ollama in the catalog. Pin them by the GGUF file's SHA-256.

## 6. Option D — Free hosted tier (no hardware)

Use this only for **non-sensitive** data.

1. Create an API key with a provider that offers an OpenAI-compatible endpoint and a free tier. **Read its data-use terms.** Free tiers commonly allow the provider to keep or train on your inputs.
2. Store the key as a server-side secret (e.g. `secret:free_tier_api_key`). Never put it in the YAML file or the browser.
3. Add a catalog entry with `data_policy: external_free_tier` and `max_concurrency: 1`, because free tiers have tight rate limits. An admin must set `enabled: true`.
4. Expect HTTP 429s. The app backs off and retries automatically, but runs will be slow.

---

## 7. Add the model to the catalog

Edit `config/models.yaml` (admin-managed) and restart the worker. Full field reference: [LLD-23](../design/03-low-level-design.md#lld-23-model-catalog-and-provider-routing).

```yaml
models:
  local-text-small:
    provider: openai_compatible
    base_url: http://model-server:11434/v1
    model_name: qwen2.5:7b-instruct
    model_pin: sha256:<full digest>
    api_key_ref: null
    capabilities: { images: false, pdf: false, json_schema: true, system_role: true, seed: true }
    context_window: 16384          # must not exceed the server's context setting
    max_concurrency: 2             # match OLLAMA_NUM_PARALLEL
    timeout_seconds: 300           # first call after a model load can be slow
    pricing: { input_per_1m_usd: 0, output_per_1m_usd: 0 }
    data_policy: local
    enabled: true
```

**Getting the pin (digest):** the full digest is in Ollama's `GET /api/tags` response (`models[].digest`). `ollama list` shows only a short ID. With the compose setup, the worker's model check prints the digest it finds for each entry at startup. If the pin is missing or doesn't match, the entry is marked unavailable. This stops a silently updated model from invalidating your comparisons (PRV-12).

**Setting capabilities honestly matters.** The app trusts these flags for its pre-run checks:
- Set `images: true` only for vision models.
- Set `json_schema: true` only if the server supports structured output for that model. Recent Ollama and vLLM versions do. If unsure, set `false`, and the app falls back to JSON mode plus a repair retry.

## 8. Use it in an experiment

1. **Config page:** pick the target, judge, and optimizer models separately. Free models show a **free** label and a data-policy badge.
2. Set the experiment's **production model**. If the target differs, you'll see a warning on results and when you accept a version.
3. Budgets: cost shows as "n/a (free model)". **Call, token, and time limits still apply.** Set the time limit to fit your hardware.
4. Start with a **5–10 case smoke run**. Check latency per case, any `truncated` metrics, and judge explanations before you run the full dataset or an optimization job.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Run blocked: "Row N needs ~X tokens, model allows Y" | Context window too small | Raise `OLLAMA_CONTEXT_LENGTH` (or `--max-model-len`) **and** `context_window` in the catalog, or shorten the prompt or files |
| Outputs cut off, `truncated` metric | `max_output_tokens` too low, or context exhausted | Raise `max_output_tokens` in the generation config. Check the context size. |
| Many `json.valid_strict = false` | Small model ignores the format | Enable `response_mime_type` / JSON schema. Use a larger model. Check the lenient-parse metric. |
| Very slow, CPU at 100% | Running on CPU, or the model doesn't fit in VRAM | Use a smaller or more quantized model, reduce context, check that the GPU is detected (`ollama ps` shows GPU %) |
| Out-of-memory errors, then case `error` | Too many parallel requests or models loaded | Lower `OLLAMA_NUM_PARALLEL` and `max_concurrency`, or set `OLLAMA_MAX_LOADED_MODELS=1` |
| "Model entry unavailable: pin mismatch" | The model was re-pulled or updated | Check the change was intended, update `model_pin`, and expect results not to be comparable with earlier runs |
| Worker can't connect to Ollama on the host | Ollama bound to loopback only | See the host networking note in §3e |
| Lots of 429s (free tier) | Rate limit | `max_concurrency: 1`. Accept slower runs, or move to a local model. |
| Judge scores look random | Judge model too weak | Use a larger judge, rely on deterministic pass criteria, spot-check explanations, use repeats |
