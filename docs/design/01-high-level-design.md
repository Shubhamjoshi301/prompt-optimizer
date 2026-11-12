# High-Level Design (HLD)

| | |
|---|---|
| **Status** | Draft v1 |
| **Date** | 2026-11-12 |
| **Requirements baseline** | [Requirements & HLD, Draft v2](../requirements-and-design.md) |
| **Related** | [Index & traceability](README.md) · [Data model](02-data-model.md) · [Low-level design](03-low-level-design.md) · [Design patterns](04-design-patterns.md) |

Each section begins with a **Satisfies** line that links to the requirements it implements. The [traceability matrix](README.md#traceability-matrix) shows the same links from the requirements side.

---

## Architecture at a glance

| Concern | Decision | Pattern |
|---|---|---|
| Overall style | **Modular monolith**: one codebase and two process types (`api`, `worker`) sharing one PostgreSQL database | [PAT-01](04-design-patterns.md#pat-01-hexagonal-architecture-ports-and-adapters) |
| Internal structure | **Hexagonal** (ports and adapters). The domain and use cases don't depend on Vertex, Jev, the filesystem, or SQL | [PAT-01](04-design-patterns.md#pat-01-hexagonal-architecture-ports-and-adapters) |
| Long-running work | **Transactional work queue in Postgres**. The unit of work is one *(case, sample)* model call plus its evaluation | [PAT-10](04-design-patterns.md#pat-10-competing-consumers-on-a-transactional-queue) |
| Optimization loop | **Process manager** built on a checkpointed LangGraph workflow. It starts ordinary evaluation runs and resumes when they finish | [PAT-11](04-design-patterns.md#pat-11-process-manager-with-a-checkpointed-workflow) |
| "Same conditions" | **Immutable, content-addressed snapshots** plus a **comparison-context hash** | [PAT-12](04-design-patterns.md#pat-12-immutable-snapshots-and-content-addressing) |
| Spend safety | **Hierarchical budgets** that reserve before every model call | [PAT-13](04-design-patterns.md#pat-13-reservation-escrow-budgets) |
| Model access | **One provider-neutral `GenerationPort` plus a model catalog**. Vertex AI is primary. An OpenAI-compatible adapter reaches free or local models (Ollama, vLLM). Target, judge, and optimizer are chosen separately. ([HLD-15](#hld-15-model-providers)) | [PAT-03](04-design-patterns.md#pat-03-adapter), [PAT-08](04-design-patterns.md#pat-08-registry-and-factory) |
| Pluggable evaluation | **Strategy, Composite, and Specification** behind one `Evaluator` port | [PAT-05](04-design-patterns.md#pat-05-strategy), [PAT-06](04-design-patterns.md#pat-06-composite), [PAT-07](04-design-patterns.md#pat-07-specification) |

**Why a modular monolith rather than microservices:** the team is small and internal, and the tool needs transactions across modules. For example, "persist result, update counters, enqueue finalize" must commit together. Running a separate service per module would make that a distributed transaction and add deployment overhead, for no benefit at v1 scale. The module boundaries in [HLD-04](#hld-04-modules) and the ports in [HLD-03](#hld-03-backend-layering) leave room to extract a service later, for example the worker pool on Cloud Run Jobs.

---

## HLD-01 System context

**Satisfies:** [G1–G4](../requirements-and-design.md#12-goals) · [EVL-06, EVL-09](../requirements-and-design.md#55-evaluation-evl) · [SEC-02](../requirements-and-design.md#9-security-and-data-handling)

```mermaid
flowchart TB
  owner["Prompt owner<br/>(internal user)"]
  reviewer["Reviewer<br/>(internal user)"]
  subgraph sys["Agentic Prompt Optimizer"]
    app["Web UI + API + workers"]
  end
  idp["Corporate SSO / IdP"]
  vertex["Vertex AI - Gemini<br/>primary model provider"]
  oai["OpenAI-compatible endpoint (optional)<br/>local Ollama / vLLM or free hosted tier"]
  vxeval["Vertex AI<br/>Gen AI evaluation (optional)"]
  jev["TypeSafe Jev<br/>typed judgments (optional)"]
  files[("Dataset files<br/>host mount in v1, GCS later")]
  owner -->|"author prompts, load data, run, accept"| app
  reviewer -->|"inspect evidence, compare versions"| app
  app -->|"OIDC via SSO proxy"| idp
  app -->|"generateContent"| vertex
  app -->|"chat/completions"| oai
  app -->|"evaluation API"| vxeval
  app -->|"typed questions"| jev
  app -->|"read-only"| files
```

| External system | Used for | If it is unavailable |
|---|---|---|
| Vertex AI (Gemini) | Target-model outputs, rubric judge, optimizer | Retries and backoff ([LLD-22](03-low-level-design.md#lld-22-error-handling)). Cases end as `error`, not `fail`. Runs can be resumed or re-run. |
| OpenAI-compatible endpoint | Free or local models in any role (target, judge, optimizer) | Same handling as Vertex. A local server that is down gives connection errors, which are retried and then become case `error`. |
| Vertex Gen AI evaluation | Optional managed rubric metrics | Only evaluators configured to use it are affected. Deterministic metrics still run. |
| Jev | Optional typed judgments: score, yes/no, failure category | Same as above |
| SSO / IdP | User identity | The app can't be reached. There is no local fallback login. |
| Dataset storage | CSV and PDF, image, or TXT files | Validation fails with actionable errors. Running cases fail with a "file unavailable" error. |

---

## HLD-02 Containers

**Satisfies:** [RUN-02](../requirements-and-design.md#54-execution-run) · [NFR-06, NFR-07](../requirements-and-design.md#8-non-functional-requirements-nfr) · [SEC-01](../requirements-and-design.md#9-security-and-data-handling)

```mermaid
flowchart LR
  browser["Browser<br/>React SPA"]
  subgraph host["Internal Docker host"]
    proxy["sso-proxy<br/>OIDC reverse proxy"]
    web["web<br/>static SPA via nginx"]
    api["api<br/>FastAPI, stateless"]
    worker["worker x N<br/>Python asyncio"]
    db[("postgres<br/>metadata, results, queues,<br/>budgets, checkpoints, blobs")]
    mount[["dataset root<br/>read-only bind mount"]]
    llm["model-server - optional<br/>Ollama or vLLM, profile local-llm"]
  end
  vertex["Vertex AI"]
  jev["Jev"]
  browser --> proxy
  proxy -->|"/"| web
  proxy -->|"/api/v1/*"| api
  api --> db
  api -->|"validate and preview"| mount
  worker --> db
  worker -->|"read files"| mount
  worker --> vertex
  worker -->|"OpenAI-compatible API, internal network"| llm
  worker --> jev
```

| Container | Technology | Responsibility | Scaling |
|---|---|---|---|
| `sso-proxy` | oauth2-proxy or IAP-style proxy | Authenticates every request and forwards the verified identity header | 1 |
| `web` | React + TypeScript (Vite build), served by nginx | UI only. Holds no secrets. | 1 |
| `api` | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 | REST API, validation, use cases, enqueueing work. **Never calls model providers.** | Horizontally, since it's stateless |
| `worker` | Python 3.12 asyncio, same codebase | Runs jobs and case tasks, model calls, evaluation, the optimization workflow, and periodic maintenance | Horizontally. Total concurrency is set to fit Vertex quota |
| `postgres` | PostgreSQL 16 | System of record, work queues, budget ledger, LangGraph checkpoints, blob store | Vertical in v1 |
| dataset root | Bind mount, read-only | Source of CSVs and attached files | n/a |
| `model-server` *(optional)* | Ollama (simplest) or vLLM (higher throughput, Linux + NVIDIA) | Serves free local models through an OpenAI-compatible API. Reachable only from the worker. | One per GPU host. Concurrency is set per model in the catalog. |

Only the API sits on the request path. Model calls happen only in workers, so a slow provider can never block the UI.

---

## HLD-03 Backend layering

**Satisfies:** [EVL-01, EVL-09](../requirements-and-design.md#55-evaluation-evl) · [DS-10](../requirements-and-design.md#53-datasets-and-files-ds) (extension point) · [Non-goal: providers](../requirements-and-design.md#13-non-goals-v1) (kept swappable)

```mermaid
flowchart TB
  subgraph entry["Driving adapters - entrypoints"]
    rest["REST routers<br/>FastAPI"]
    handlers["Worker job handlers"]
    cli["Admin CLI<br/>migrations, purge"]
  end
  subgraph appl["Application layer"]
    uc["Use cases<br/>StartEvaluationRun, AcceptVersion,<br/>StartOptimizationJob, CompareRuns ..."]
    ports["Ports - interfaces<br/>Repositories, UnitOfWork, GenerationPort,<br/>JudgePort, JevPort, StoragePort,<br/>JobQueue, CaseTaskQueue, BudgetGuard, Clock"]
  end
  subgraph dom["Domain layer - pure Python, no I/O"]
    ent["Entities and value objects"]
    dsvc["Domain services<br/>renderer, evaluators, guards,<br/>ranking, diff, context hashing"]
  end
  subgraph driven["Driven adapters - infrastructure"]
    pg["SQLAlchemy repositories + UoW"]
    vx["Vertex generation / eval adapters"]
    jv["Jev adapter"]
    fs["LocalFs / GCS storage"]
    q["Postgres queues"]
    lg["LangGraph runtime + PostgresSaver"]
  end
  entry --> uc
  uc --> dom
  uc --> ports
  driven -. "implements" .-> ports
```

**Dependency rule.** Dependencies point inwards: `entrypoints → application → domain`. Infrastructure implements ports defined in `application`. The domain imports only the standard library and Pydantic models. An import-linter contract in CI enforces this ([LLD-01](03-low-level-design.md#lld-01-package-structure)).

**Why:** the parts most likely to change are providers (Vertex today, maybe others later), storage (a mount today, GCS later), and evaluators (deterministic, Vertex eval, Jev). These are exactly the parts behind ports. The rules that must stay stable — rendering, comparison, guards, budgets — are pure functions that are cheap to test. More in [PAT-01](04-design-patterns.md#pat-01-hexagonal-architecture-ports-and-adapters).

---

## HLD-04 Modules

**Satisfies:** [EXP-02](../requirements-and-design.md#51-projects-and-experiments-exp) · and organizes every requirement area

| Module | Responsibility | Owns tables ([data model](02-data-model.md)) |
|---|---|---|
| `experiments` | Projects, experiments, draft, current-version pointer, acceptance | `project`, `experiment`, `version_acceptance` |
| `prompts` | Template parsing and rendering, prompt versions, content hashing | `prompt_version` |
| `datasets` | CSV ingest, validation, files, splits | `dataset_version`, `dataset_case`, `case_file`, `split_scheme`, `case_split` |
| `configs` | Generation and evaluation configs, comparison contexts | `generation_config`, `evaluation_config`, `comparison_context` |
| `execution` | Evaluation runs, case tasks, case execution, finalization, rescoring | `evaluation_run`, `case_task`, `case_result` |
| `evaluation` | Evaluator interface and implementations, pass criteria, failure clustering | `metric_result`, `run_failure_cluster` |
| `optimization` | Jobs, iterations, candidates, guards, ranking, the workflow graph | `optimization_job`, `optimization_iteration`, `candidate` |
| `budget` | Limits resolution, estimation, reservations, the ledger | `budget`, `budget_ledger` |
| `comparison` | Prompt diffs, run comparison, context mismatch | — (read-only) |
| `reporting` | Exports, overview read models | — (read-only) |
| `platform` | Queue, storage, providers, auth, blobs, telemetry, audit | `job`, `blob`, `app_user`, `audit_event` |

```mermaid
flowchart LR
  optimization --> execution
  optimization --> evaluation
  optimization --> prompts
  optimization --> budget
  execution --> evaluation
  execution --> prompts
  execution --> datasets
  execution --> configs
  execution --> budget
  experiments --> prompts
  comparison --> execution
  comparison --> prompts
  comparison --> configs
  reporting --> execution
  reporting --> comparison
  configs --> datasets
  evaluation --> configs
  execution --> platform
  optimization --> platform
  datasets --> platform
  evaluation --> platform
```

Rules: no cycles, and a module reaches another module only through that module's application-layer API, never its tables. `platform` depends on nothing in the domain.

---

## HLD-05 Execution model

**Satisfies:** [RUN-01, RUN-02, RUN-03, RUN-04, RUN-08, RUN-09](../requirements-and-design.md#54-execution-run) · [NFR-04, NFR-06, NFR-07](../requirements-and-design.md#8-non-functional-requirements-nfr)

There are two levels of queued work, both stored in Postgres:

| Level | Table | Granularity | Examples |
|---|---|---|---|
| **Job** | `job` | Coarse. One handler call. | `validate_dataset`, `start_run`, `finalize_run`, `optimization_step`, `rescore_run`, `export`, `purge_retention` |
| **Case task** | `case_task` | Fine. One *(run, case, sample)*: one model call plus its evaluation. | Created in bulk by `start_run` |

```mermaid
flowchart LR
  A["POST /runs"] -->|"tx: run + snapshot + job start_run"| Q1[("job queue")]
  Q1 --> S["start_run handler<br/>creates N x R case tasks<br/>status queued to running"]
  S --> Q2[("case_task queue")]
  Q2 --> W1["worker 1"]
  Q2 --> W2["worker 2"]
  Q2 --> W3["worker N"]
  W1 & W2 & W3 -->|"tx: case_result + metrics +<br/>task done + run counters"| DB[("postgres")]
  DB -->|"last task done:<br/>enqueue finalize_run"| Q1
  Q1 --> F["finalize_run handler<br/>aggregates, clusters,<br/>terminal status, wake parent job"]
```

Key properties:

- **Idempotent case work.** `case_result` is unique on `(run_id, case_id, sample_index)`. If a worker dies after the model call but before commit, the lease expires, the task is claimed again, and the case runs again. A duplicate commit is impossible ([PAT-14](04-design-patterns.md#pat-14-idempotent-consumer-with-retry-and-backoff)).
- **Leases, not locks.** Claimed tasks carry `lease_expires_at`, and workers send heartbeats. A reaper returns expired leases to `pending`. This gives resume after a crash (RUN-09) without long-held transactions.
- **Concurrency.** Each worker runs up to `worker.case_concurrency` tasks at once (an asyncio semaphore). Total in-flight calls equal workers × concurrency, sized to the Vertex quota. HTTP 429 triggers adaptive backoff ([LLD-06](03-low-level-design.md#lld-06-generation-client)).
- **Fairness.** Claim order is run priority, then oldest `next_attempt_at`. Candidate runs inside an optimization job share their parent's priority, so one big run can't starve other users indefinitely.
- **Finalization exactly once.** The transaction that completes the last task enqueues `finalize_run` with a dedupe key equal to the run ID.

The detailed sequence and state diagrams are in [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) and [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle).

---

## HLD-06 Optimization orchestration

**Satisfies:** [OPT-01 to OPT-14](../requirements-and-design.md#56-optimization-opt) · [Optimization loop behavior](../requirements-and-design.md#7-optimization-loop-behavior) · [NFR-02](../requirements-and-design.md#8-non-functional-requirements-nfr)

An optimization job is a **process manager**. It owns the loop state but delegates every candidate evaluation to an ordinary evaluation run. Results, comparison, and export then work the same way for candidates as for user-started runs.

```mermaid
flowchart TB
  J["optimization_job<br/>status running"] --> G["LangGraph thread<br/>checkpointed in Postgres"]
  G --> A["analyze failures"]
  A --> GEN["generate K candidates<br/>optimizer model"]
  GEN --> GU["guards"]
  GU --> L["launch child evaluation runs"]
  L --> I(["interrupt: wait for runs<br/>worker slot released"])
  I -.->|"last child run finalized:<br/>enqueue optimization_step"| R["resume thread"]
  R --> RK["rank, select parent"]
  RK --> SC{"stop?"}
  SC -->|"no"| A
  SC -->|"yes"| H["launch holdout runs"]
  H --> I2(["interrupt: wait"])
  I2 -.-> FIN["finalize: tradeoff table,<br/>terminal status"]
```

- **No worker is held while waiting.** The graph uses LangGraph `interrupt()` after it launches child runs. The `optimization_step` handler returns, and the thread's state stays in the Postgres checkpointer. When the last child run finalizes, it enqueues `optimization_step(job_id)`, which resumes the thread with `Command(resume=...)`.
- **Checkpoints hold IDs, not payloads.** Case results stay in relational tables. Graph state carries only `job_id`, `iteration`, run and candidate IDs, and counters, so checkpoints stay small.
- **No automatic continuation.** The graph has only one entry point, the user's `POST /optimization-jobs`. When it stops, it never enqueues another job (NFR-02).

The node-level design is in [LLD-14](03-low-level-design.md#lld-14-optimization-workflow).

---

## HLD-07 Budgets and limits

**Satisfies:** [NFR-01, NFR-02, NFR-03, NFR-05](../requirements-and-design.md#8-non-functional-requirements-nfr) · [OPT-10, OPT-11](../requirements-and-design.md#56-optimization-opt)

```mermaid
flowchart TB
  SYS["System hard maximums<br/>deployment config, not editable in UI"] --> DEF["Deployment defaults"]
  DEF --> USER["User-chosen limits<br/>clamped to system maximums"]
  USER --> JB["Job budget<br/>optimization job"]
  USER --> RB0["Run budget<br/>user-started run"]
  JB --> RB1["Child run budget<br/>candidate 1"]
  JB --> RB2["Child run budget<br/>candidate K"]
  JB --> OB["Optimizer and analysis calls<br/>charged to job budget"]
```

- **Limit types:** model calls, tokens, estimated cost (USD), wall-clock deadline, iterations, and candidates per iteration. Every limit is `NOT NULL` in the database, so "unlimited" can't be represented.
- **Reserve, then call, then settle.** Before every provider call, the `BudgetGuard` reserves the *worst-case* usage (estimated input tokens plus `max_output_tokens`) across the whole budget chain (child run → job). After the call it settles to actual usage. If a reservation fails, the call isn't made ([PAT-13](04-design-patterns.md#pat-13-reservation-escrow-budgets)).
- **Bounded overrun.** The only allowed overrun is from calls already in flight when a limit or cancel happens. Those calls were reserved anyway, so actual usage stays at or below the reserved amount.
- **Visibility.** `POST /estimates` returns the worst-case and expected cost before any run starts (NFR-03). Live usage is read from the budget rows.

Details are in [LLD-10](03-low-level-design.md#lld-10-budget-guard) and [DB-09](02-data-model.md#db-09-budgets).

---

## HLD-08 Reproducibility and comparability

**Satisfies:** [RUN-05, RUN-06, RUN-07](../requirements-and-design.md#54-execution-run) · [CMP-02, CMP-03](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [NFR-05](../requirements-and-design.md#8-non-functional-requirements-nfr) · [OPT-08, OPT-09](../requirements-and-design.md#56-optimization-opt)

```mermaid
flowchart LR
  DV["dataset_version.content_hash<br/>CSV bytes + file hashes"] --> CC
  SP["split scheme + partition"] --> CC
  GC["generation_config.content_hash<br/>pinned model id + params"] --> CC
  EC["evaluation_config.content_hash<br/>evaluators, rules, rubric,<br/>judge model, pass criteria"] --> CC
  RP["repeats R"] --> CC
  CC["comparison_context.context_hash<br/>sha256 of canonical JSON"] --> RUN["evaluation_run"]
  PV["prompt_version.content_hash"] --> RUN
```

- Everything that feeds a result is **immutable and content-addressed**: prompt versions, dataset versions (including file bytes), generation configs, evaluation configs, and comparison contexts. Editing creates a new row, never an update.
- Two runs are a **controlled comparison** only if their `context_hash` values are equal. Otherwise `ComparisonContext.diff()` lists the fields that differ, and the UI labels the comparison *uncontrolled* (CMP-03).
- **Run reuse** (RUN-07): `(prompt_version_id, comparison_context_id)` identifies a result. If a completed run already exists for that pair, the API offers it instead of re-running.
- Model IDs are pinned. Each case result also records the `model_version` the provider reports, so silent provider-side changes are visible.

---

## HLD-09 Security architecture

**Satisfies:** [SEC-01 to SEC-06](../requirements-and-design.md#9-security-and-data-handling) · [OPT-04](../requirements-and-design.md#56-optimization-opt) · [DS-05, DS-06](../requirements-and-design.md#53-datasets-and-files-ds)

```mermaid
flowchart LR
  subgraph untrusted["Untrusted zone"]
    B["Browser"]
    DATA["Dataset content<br/>CSV values, files, expected outputs"]
    OUT["Model outputs"]
  end
  subgraph edge["Trust boundary 1 - identity"]
    P["SSO proxy"]
  end
  subgraph app["Application zone"]
    API["api"]
    WK["worker"]
    PG[("postgres")]
  end
  subgraph secrets["Secret zone"]
    SA["Service-account credentials<br/>Docker secret / Secret Manager"]
  end
  B --> P --> API
  API --> PG
  WK --> PG
  SA -.->|"mounted into worker only"| WK
  DATA -->|"Trust boundary 2 - path jail, type sniffing, size limits"| API
  DATA --> WK
  OUT -->|"Trust boundary 3 - delimited as data in meta-prompts, escaped in UI"| WK
```

| Control | Where | Requirement |
|---|---|---|
| Credentials only in the worker container. The API and browser never see them. | Deployment ([HLD-10](#hld-10-deployment)) | SEC-01 |
| SSO proxy authenticates. The API trusts only the proxy's identity header, on the internal network, and rejects requests without it. | `platform.auth` | SEC-02 |
| Dataset and output content is wrapped in delimited `<untrusted_data>` blocks with an instruction hierarchy, and the optimizer and judge return structured output | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow), [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) | SEC-03, OPT-04 |
| Root-jailed path resolution, symlink check, magic-byte sniffing, size caps, read-only mount | [LLD-05](03-low-level-design.md#lld-05-file-storage) | SEC-04, DS-05, DS-06 |
| Retention classes and an expiry purge for rendered inputs and outputs | [DB-10](02-data-model.md#db-10-blobs-and-retention) | SEC-05 |
| Outputs rendered as text nodes only. Strict CSP. File previews served with `nosniff` and a sandboxed PDF viewer. | [LLD-21](03-low-level-design.md#lld-21-frontend) | SEC-06 |
| Prompts and file contents never logged | [HLD-11](#hld-11-observability) | NFR-09 |
| Every model has a data-policy label. `external_free_tier` is off by default and blocked for sensitive experiments. The local model server sits on the internal network only. | [HLD-15](#hld-15-model-providers), [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) | SEC-07, PRV-09 |

---

## HLD-10 Deployment

**Satisfies:** [A2](../requirements-and-design.md#4-assumptions-and-constraints) · [SEC-01](../requirements-and-design.md#9-security-and-data-handling) · [NFR-06](../requirements-and-design.md#8-non-functional-requirements-nfr)

```mermaid
flowchart TB
  subgraph compose["docker compose - internal host"]
    proxy["sso-proxy :443"]
    web["web :8080"]
    api["api :8000<br/>runs alembic upgrade on deploy job"]
    worker["worker - replicas N"]
    pg[("postgres :5432<br/>volume pgdata")]
    llm["model-server :11434<br/>profile local-llm, volume models, GPU optional"]
  end
  vol1[["host: /srv/prompt-optimizer/datasets<br/>to /data/datasets:ro"]]
  sec[["secret: vertex-sa.json<br/>worker only"]]
  proxy --> web
  proxy --> api
  api --> pg
  worker --> pg
  vol1 --> api
  vol1 --> worker
  sec --> worker
  worker -.-> llm
```

| Setting | Value / source |
|---|---|
| Dataset root | `DATASET_ROOT=/data/datasets` (read-only bind mount). Host path is decided by infra ([Q12](../requirements-and-design.md#12-open-decisions-with-proposed-defaults)). |
| Vertex | `GOOGLE_CLOUD_PROJECT`, `VERTEX_LOCATION`, `GOOGLE_APPLICATION_CREDENTIALS=/run/secrets/vertex-sa.json` (worker only) |
| Limits | `config/limits.yaml`: system maximums and defaults ([HLD-07](#hld-07-budgets-and-limits)) |
| Model catalog | `config/models.yaml`: provider, pinned model, endpoint, capabilities, context window, concurrency, price per 1M tokens (0 for free or local), data policy ([LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing)). This also serves as the pricing table for *estimated* cost. |
| Local models | Optional compose profile `local-llm` starts `model-server` (Ollama). `docker compose --profile local-llm up`. See the [setup guide](../guides/local-free-models.md). |
| Migrations | A one-shot `migrate` service runs `alembic upgrade head` before `api` and `worker` start |

**Future hosted target (not v1):** Cloud Run (web, api), Cloud Run worker pool or GKE (worker), Cloud SQL Postgres, GCS for datasets via the `GcsStorage` adapter, Secret Manager, and IAP. The application code doesn't change. Only adapters and configuration do.

---

## HLD-11 Observability

**Satisfies:** [NFR-09](../requirements-and-design.md#8-non-functional-requirements-nfr) · [RUN-02](../requirements-and-design.md#54-execution-run)

- **Logs:** JSON lines with `trace_id`, `experiment_id`, `run_id`, `job_id`, `case_id`, `sample_index`, `model_id`, `call_kind`, `status`, `latency_ms`, `error_class`. **Never** prompt text, variables, file bytes, or outputs (log redaction happens in the telemetry decorator).
- **Metrics (OpenTelemetry → Prometheus):** `provider_calls_total{model,kind,outcome}`, `provider_latency_seconds`, `tokens_total{direction}`, `estimated_cost_usd_total`, `case_tasks{state}`, `queue_lag_seconds`, `lease_expirations_total`, `budget_reservation_failures_total`.
- **Traces:** one trace per case task, with spans for render, file load, generate (per attempt), and each evaluator.
- **Health:** `GET /healthz` (process alive) and `GET /readyz` (database reachable, migrations at head). Workers expose a heartbeat timestamp in the `worker_heartbeat` view.

---

## HLD-12 Frontend architecture

**Satisfies:** [EXP-04](../requirements-and-design.md#51-projects-and-experiments-exp) · [CMP-01, CMP-02, CMP-05](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [RES-01 to RES-03](../requirements-and-design.md#58-results-and-export-res) · [NFR-03, NFR-08](../requirements-and-design.md#8-non-functional-requirements-nfr)

```mermaid
flowchart LR
  subgraph spa["React SPA"]
    router["Router"]
    subgraph features["Feature modules"]
      fx["experiments"]
      fp["prompt editor"]
      fd["datasets"]
      fr["runs and results"]
      fo["optimization"]
      fc["compare and diff"]
    end
    shared["Shared UI kit<br/>tables, diff viewer,<br/>JSON viewer, status badges"]
    apiClient["Typed API client<br/>generated from OpenAPI"]
    cache["Server-state cache<br/>TanStack Query"]
  end
  router --> features
  features --> shared
  features --> cache
  cache --> apiClient
  apiClient -->|"REST + polling"| API["api"]
```

- **Server state, not a client store.** Almost all state lives on the server. TanStack Query caches it and polls non-terminal runs and jobs (every 2 s, backing off to 10 s, stopping at a terminal status). There's no Redux-style global store ([PAT-17](04-design-patterns.md#pat-17-server-state-cache-with-polling-frontend)).
- **Typed client.** It's generated from the FastAPI OpenAPI schema, so the backend and frontend contracts can't drift.
- **Large tables.** Pagination, sorting, and filtering happen server-side, with virtualized rows (NFR-08).

---

## HLD-13 API conventions

**Satisfies:** [RUN-02](../requirements-and-design.md#54-execution-run) · [RES-02, RES-04](../requirements-and-design.md#58-results-and-export-res) · [NFR-08](../requirements-and-design.md#8-non-functional-requirements-nfr)

| Concern | Convention |
|---|---|
| Base path and versioning | `/api/v1/...`. Breaking changes go to `/api/v2`. |
| Async operations | `POST` returns `202 Accepted` with the resource (status `queued`). Clients poll `GET`. |
| Idempotency | `Idempotency-Key` header is required on `POST /runs`, `/optimization-jobs`, and `/rescore`. A retried POST returns the same resource. |
| Pagination | Cursor based: `?cursor=&limit=` (max 200). Responses carry `next_cursor`. |
| Filtering | Explicit query parameters (`verdict=fail&metric=json.score&lt=0.8`). No free-form query language. |
| Errors | RFC 9457 `application/problem+json` with `type`, `title`, `detail`, and `errors[]` (row, column, code, hint for dataset validation) |
| Concurrency on drafts | `PUT /draft` requires `If-Match: <draft_revision>`. A stale revision returns `409` with the current draft. |
| Time | RFC 3339 UTC |

---

## HLD-14 Failure scenarios

**Satisfies:** [RUN-03, RUN-04, RUN-09](../requirements-and-design.md#54-execution-run) · [NFR-02, NFR-04, NFR-07](../requirements-and-design.md#8-non-functional-requirements-nfr)

| Scenario | Behavior |
|---|---|
| Worker crashes mid-call | Lease expires (default 120 s). The task returns to `pending`. Another worker redoes the call. The duplicate reservation is released by the ledger reconciliation in the reaper. |
| Vertex returns a burst of 429s | Per-attempt backoff with jitter that respects `Retry-After`. Worker-wide adaptive concurrency is cut by half for 60 s. After max attempts, the case is `error`. |
| Safety block (`finish_reason=SAFETY`) | This isn't an infrastructure error. The result is stored with an empty output and a `blocked` metric, and the verdict is `fail`, because the prompt caused it. |
| Budget exhausted mid-run | Reservation fails. The task is `skipped`. The run sets `stop_reason=limit` and stops claiming. Finalize sets `limit_reached` with a reason. Completed cases are kept. |
| User cancels a job with 3 child runs in flight | The job and its children get `cancel_requested_at`. Children go to `cancelling` and drain in-flight calls, then become `cancelled`. The job resumes, sees the cancel, skips holdout, and becomes `cancelled`. |
| A dataset file changes on disk after validation | The case task re-hashes the file before sending it. On mismatch the case gets `error: file_changed` and the run is flagged. A new dataset version is needed. |
| Postgres restarts | API returns 503 from `/readyz`. Workers back off and reconnect. Leases expire and work resumes. Nothing is lost that was committed. |
| Optimizer returns malformed JSON | One repair retry with the schema error. If it fails again, the candidate is stored with status `rejected` and reason `malformed_output`. The iteration continues with the remaining candidates. |
| Local model server is down or out of GPU memory | Connection refused or 5xx is retryable, with backoff. After max attempts the case is `error`. The circuit breaker fails the run after N consecutive errors, so the time budget isn't wasted. |

---

## HLD-15 Model providers

**Satisfies:** [PRV-01 to PRV-12](../requirements-and-design.md#59-model-providers-prv) · [SEC-07](../requirements-and-design.md#9-security-and-data-handling) · [NFR-01, NFR-06](../requirements-and-design.md#8-non-functional-requirements-nfr) · **Patterns:** [PAT-03](04-design-patterns.md#pat-03-adapter), [PAT-08](04-design-patterns.md#pat-08-registry-and-factory), [PAT-04](04-design-patterns.md#pat-04-decorator)

```mermaid
flowchart LR
  subgraph roles["Model roles - chosen separately"]
    T["Target<br/>generation_config.model_key"]
    J["Judge<br/>evaluation_config.judge_model_key"]
    O["Optimizer<br/>optimization_job.optimizer_config.model_key"]
  end
  CAT[("Model catalog<br/>config/models.yaml<br/>capabilities, pins, price, data policy")]
  R["ProviderRouter"]
  DEC["Decorator chain<br/>budget, retry, rate limit per model, telemetry"]
  VX["VertexGenerationAdapter"]
  OA["OpenAiCompatibleAdapter"]
  RP["ReplayAdapter<br/>dev and tests"]
  T --> CAT
  J --> CAT
  O --> CAT
  CAT --> R
  R --> DEC
  DEC --> VX --> V["Vertex AI"]
  DEC --> OA --> L["Ollama / vLLM / llama.cpp / LM Studio<br/>or free hosted tier"]
  DEC --> RP
```

**How it works**

- Configs never name an SDK. They name a **catalog key**. `ProviderRouter` resolves the key to an adapter. The decorator chain wraps every adapter, so budgets, retries, per-model concurrency, and redacted logging apply to free models exactly as they do to Vertex.
- **One adapter for all non-Vertex models.** Ollama, vLLM, llama.cpp server, LM Studio, and most hosted gateways expose the OpenAI Chat Completions API, so a single `OpenAiCompatibleAdapter` with a configurable `base_url` covers them (decision D10).
- **The catalog entry is snapshotted** into the generation or evaluation config, including the pinned version or local digest. Changing a model therefore changes the comparison context ([HLD-08](#hld-08-reproducibility-and-comparability)).

**Guards that make free models safe to use**

| Guard | Where | Requirement |
|---|---|---|
| Capability check: images, PDFs, JSON-schema output, and context window vs. estimated prompt tokens | `StartEvaluationRun` and `StartOptimizationJob` ([LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing)) | PRV-06 |
| Data-policy check: `external_free_tier` is disabled by default and never allowed for sensitive experiments | Catalog loading and use-case checks | PRV-09, SEC-07 |
| Production-model warning when target ≠ production model | Experiment overview, results, compare, accept dialog | PRV-07 |
| Call, token, and time limits still apply when the price is 0 | Budget guard ([HLD-07](#hld-07-budgets-and-limits)) | PRV-08 |
| Per-model concurrency, so a laptop GPU isn't overloaded | `RateLimitedGeneration` keyed by catalog entry | NFR-06 |

**Recommended role setups**

| Situation | Target | Judge | Optimizer |
|---|---|---|---|
| Production prompt, Vertex available | Production Gemini model | Strong Gemini model | Strongest Gemini model |
| Zero spend, prompt will be deployed on a local model | That local model | Largest local model the host can run | Largest local model |
| Low spend, prompt will be deployed on Gemini | Gemini (only target calls cost money) | Local model, with deterministic pass criteria first | Local model |
| Development, demos, CI | Small local model or `replay` | `replay` or small local model | Small local model |

The local setup steps are in the [free and local models guide](../guides/local-free-models.md).
