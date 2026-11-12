# Design Patterns — What We Use and Why

| | |
|---|---|
| **Status** | Draft v1 |
| **Date** | 2026-11-12 |
| **Related** | [Index & traceability](README.md) · [HLD](01-high-level-design.md) · [Data model](02-data-model.md) · [LLD](03-low-level-design.md) |

This document explains each pattern in the design: **what it is**, **where it's used**, **why we chose it** (which requirement or risk it addresses), and **what it costs**. Patterns are a means, not a goal. Each one here is justified by a requirement, and anything that wasn't justified is listed under [patterns we deliberately don't use](#patterns-we-deliberately-dont-use).

## The forces that drive the design

Most of the pattern choices follow from five properties the requirements demand:

| Force | Comes from | Leads to |
|---|---|---|
| **F1 Comparability.** "Same conditions" must be provable, not assumed. | RUN-05, RUN-07, CMP-03, OPT-09, NFR-05 | Immutable snapshots, content addressing, context hash |
| **F2 Bounded spend.** Hard limits, no automatic continuation, safe stop. | NFR-01 to NFR-04, OPT-10, OPT-11 | Reservation budgets, decorators on every model call, explicit state machine |
| **F3 Long, interruptible work.** Thousands of model calls that must survive crashes and cancels. | RUN-02, RUN-04, RUN-09, NFR-07 | Transactional queue, idempotent consumers, checkpointed process manager |
| **F4 Pluggable evaluation and providers.** Deterministic, Vertex eval, and Jev evaluators. Vertex, free or local (OpenAI-compatible), and replay models. | EVL-01, EVL-09, PRV-01 to PRV-05 | Hexagonal ports, Strategy, Composite, Registry, Adapter |
| **F5 Trust in evidence.** Users must see *why* a case passed or failed. | EVL-07, EVL-08, CMP-05, DS-04 | Specification (explainable criteria), guards with reasons, read models |

```mermaid
flowchart LR
  F1["F1 Comparability"] --> P12["PAT-12 Immutable snapshots"]
  F2["F2 Bounded spend"] --> P13["PAT-13 Reservation budgets"]
  F2 --> P04["PAT-04 Decorator"]
  F2 --> P09["PAT-09 State machine"]
  F3["F3 Long interruptible work"] --> P10["PAT-10 Competing consumers"]
  F3 --> P14["PAT-14 Idempotent consumer"]
  F3 --> P11["PAT-11 Process manager"]
  F4["F4 Pluggability"] --> P01["PAT-01 Hexagonal"]
  F4 --> P03["PAT-03 Adapter"]
  F4 --> P05["PAT-05 Strategy"]
  F4 --> P06["PAT-06 Composite"]
  F4 --> P08["PAT-08 Registry"]
  F5["F5 Trust in evidence"] --> P07["PAT-07 Specification"]
  F5 --> P16["PAT-16 CQRS-lite read models"]
  P01 --> P02["PAT-02 Repository + UoW"]
  P01 --> P15["PAT-15 DI / composition root"]
```

---

## Architectural patterns

### PAT-01 Hexagonal architecture (ports and adapters)

**What:** the domain and application core define *ports* (interfaces) for everything outside them: database, model providers, storage, queue, clock. *Adapters* implement those ports. Dependencies point inwards only.

**Where:** across the whole backend ([HLD-03](01-high-level-design.md#hld-03-backend-layering), [LLD-01](03-low-level-design.md#lld-01-package-structure)). Examples are `GenerationPort` → `VertexGenerationAdapter`, `StoragePort` → `LocalFsStorage` / `GcsStorage`, and `JevPort` → `JevAdapter`.

**Why:**
- The volatile parts are external: Vertex today and possibly others later, a host mount today and GCS later (FR-020 in v1, DS-10), and evaluators that change often (EVL-09). Hexagonal puts exactly those behind seams.
- The rules that must be *correct* are rendering, JSON comparison, guards, budgets, and context hashing. As pure domain code they're unit-testable in milliseconds without Vertex or Postgres. Cost and quota make provider calls in tests expensive, so this matters a lot here.
- Contract tests per adapter (recorded Vertex and Jev responses) and in-memory fakes for the core keep the test pyramid healthy.

**Cost:** more interfaces and mapping code (ORM ↔ domain). We accept this for providers, storage, and persistence. We **don't** add ports for things with no plausible second implementation, such as the diff algorithm.

**Satisfies:** EVL-01, EVL-09, DS-10, NFR-05 (testable correctness).

### PAT-02 Repository and Unit of Work

**What:** a repository gives collection-like access to aggregates (`runs.get(id)`, `versions.find_by_hash(...)`). A Unit of Work wraps one database transaction and gives use cases access to the repositories.

**Where:** `application/ports` (protocols) and `adapters/persistence` (SQLAlchemy). Each use case is one UoW ([LLD-19](03-low-level-design.md#lld-19-api-layer)). The case executor's final step is one UoW ([LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker)).

**Why:**
- Several invariants need **atomic multi-table writes**. For example, "insert the case result, its metrics, mark the task done, increment counters, and maybe enqueue finalize" (RUN-04), or "set the current version and insert the acceptance record" (CMP-06). The UoW makes the transaction boundary explicit and the same everywhere.
- Repositories keep SQL out of the use cases, so use cases can be tested with in-memory repositories.

**Cost:** some indirection. Complex read queries, like the per-case comparison, bypass repositories through dedicated *query services* (see [PAT-16](#pat-16-cqrs-lite-read-models)) rather than bending the repository API.

**Satisfies:** RUN-04, CMP-06, PRM-04.

### PAT-15 Dependency injection and a composition root

**What:** objects receive their collaborators instead of constructing them. All concrete wiring happens in one place per process, the *composition root*.

**Where:** `entrypoints/api/deps.py` (FastAPI `Depends`) and `entrypoints/worker/main.py`. The worker root is where the generation decorator chain is assembled ([LLD-06](03-low-level-design.md#lld-06-generation-client)).

**Why:**
- It makes the hexagonal seams real: tests inject fakes, and deployments inject real adapters.
- It puts **policy assembly** (decorator order, which evaluators are registered, limit maxima) in one reviewable file. That matters, because decorator order changes behavior (budget once per logical call vs. per attempt).

**Cost:** wiring code has to be maintained. We use plain constructor injection and no DI container framework.

**Satisfies:** NFR-01 (guaranteed budgeting of every call), EVL-01.

---

## Object-level (GoF) patterns

### PAT-03 Adapter

**What:** translates our port interface into a third-party API.

**Where:**
- `VertexGenerationAdapter` (google-genai `generate_content`)
- `OpenAiCompatibleAdapter` (Chat Completions, for Ollama, vLLM, llama.cpp, LM Studio, and hosted gateways)
- `ReplayAdapter` (recorded outputs, for tests and CI)
- `VertexEvalAdapter`, `JevAdapter` (typed questions)
- `LocalFsStorage`, `GcsStorage`, `BundleStorage`

**Why:**
- These adapters normalize provider-specific details into our vocabulary. That covers usage metadata, `finish_reason` codes (`SAFETY` vs `content_filter`, `MAX_TOKENS` vs `length`), model-version reporting, image encoding, and error codes (mapped to `ErrorClass`). The rest of the system can then treat "a blocked response" or "a 429" the same way regardless of the source (RUN-03, RUN-06).
- **This is what makes free and local models cheap to support** (PRV-01, PRV-03). One extra adapter reaches the whole OpenAI-compatible ecosystem, and nothing above the port changes: not budgets, runs, evaluation, nor optimization.
- `ReplayAdapter` is a fake that implements the real port. Developers and CI can then exercise the full pipeline with zero model calls (PRV-10).

**Satisfies:** RUN-03, RUN-06, EVL-09, DS-10, PRV-01, PRV-02, PRV-03, PRV-10.

### PAT-04 Decorator

**What:** wraps an object in another object with the **same interface** to add behavior, and can be stacked.

**Where:** the generation chain `Instrumented(Budgeted(Retrying(RateLimited(Vertex))))` ([LLD-06](03-low-level-design.md#lld-06-generation-client)). It's used for target, judge, and optimizer calls alike.

**Why:**
- **Cross-cutting concerns are the main safety mechanism here.** Budget enforcement (NFR-01), retry and backoff (RUN-03), quota protection (NFR-06), and redacted telemetry (NFR-09) must apply to *every* model call, with no exceptions. Decorators make them impossible to forget: a caller only ever receives the fully wrapped `GenerationPort`.
- Each concern stays small and testable alone (for example, the retry decorator is tested with a fake inner port that fails twice).
- The order is explicit and meaningful. Budget wraps retry, so one reservation covers the logical call. Rate limiting sits inside retry, so each attempt takes a concurrency slot.

**Alternative considered:** middleware or hooks inside the Vertex adapter. Rejected because it couples policy to one provider, and judge and optimizer calls could bypass it.

**Satisfies:** NFR-01, NFR-04, NFR-06, NFR-09, RUN-03.

### PAT-05 Strategy

**What:** a family of interchangeable algorithms behind one interface, selected by configuration.

**Where:**
- `Evaluator` implementations: JSON, exact, phrase, regex, length, rubric, Jev, Vertex eval ([LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem))
- `NormalizationRule`s in JSON comparison ([LLD-08](03-low-level-design.md#lld-08-json-comparison))
- `RankingPolicy` ([LLD-16](03-low-level-design.md#lld-16-ranking-and-selection))
- Dataset `ValidationRule`s ([LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation))
- `StoragePort` back-ends

**Why:**
- The requirements explicitly ask for evaluation methods chosen by output format and task (EVL-01, "not a single unqualified score"), for normalization rules that are configurable and visible (EVL-03), and for selection that weighs tradeoffs (CMP-05). All of these are "pick an algorithm per configuration".
- New evaluators or normalizers are added without touching the pipeline, the UI, or the data model. A `metric_result` row is the same shape whichever strategy produced it.

**Satisfies:** EVL-01 to EVL-06, EVL-09, CMP-05, DS-03.

### PAT-06 Composite

**What:** treats a group of objects the same way as one object.

**Where:** `CompositeEvaluator` (a group of evaluators is itself an `Evaluator`), and `AllOf` / `AnyOf` / `Not` in pass criteria ([LLD-09](03-low-level-design.md#lld-09-pass-criteria)).

**Why:**
- Users combine checks, for example "JSON valid AND score = 1.0" or "rubric ≥ 4 AND no forbidden phrases" (EVL-07). Composite lets the pipeline evaluate any combination through one call, and lets the spec be stored as a JSON tree.
- The pipeline groups evaluators into a *deterministic* composite and a *judgment* composite, so cheap checks run first and expensive judges can be skipped on hard failures. This saves budget without special-case code.

**Satisfies:** EVL-07, NFR-01 (fewer judge calls).

### PAT-07 Specification

**What:** a business rule packaged as an object with `is_satisfied_by(x)`. Specifications compose with `and`, `or`, and `not`, and can **explain** their result.

**Where:** pass criteria ([LLD-09](03-low-level-design.md#lld-09-pass-criteria)), candidate guards ([LLD-15](03-low-level-design.md#lld-15-candidate-guards)), dataset validation rules ([LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation)), and model policy rules: capability, context window, data policy, production model ([LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing)).

**Why:**
- Requirement F5 (trust in evidence) means every verdict needs a reason a human can read: "Failed: rubric.correctness = 3 (< 4)", "Rejected: removes required variable `{{customer_name}}`", "Row 9, `file_paths_json[1]`: outside the dataset root". Specifications produce the decision *and* the explanation from the same rule, so they can't drift apart.
- Guards and validation rules run **all** specifications rather than stopping at the first failure, so users get the full list of issues (DS-04).

**Satisfies:** EVL-07, OPT-02, OPT-06, OPT-07, DS-03, DS-04.

### PAT-08 Registry and Factory

**What:** a registry maps a configuration `kind` to a factory that builds the matching object.

**Where:**
- `EvaluatorRegistry.build_pipeline(EvaluationConfig)`
- `JobHandlerRegistry` in the worker
- The **model catalog plus `ProviderRouter`**: a catalog key resolves to a fully decorated `GenerationPort` for that model ([LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing))

**Why:**
- Evaluation configs are stored as data (`jsonb`, versioned) and must be turned back into objects at run time, including when old runs are re-scored. The registry is the single point where `"kind": "json"` becomes `JsonEvaluator(rules)`. Adding an evaluator means registering one factory. Unknown kinds fail at config creation, not mid-run.
- Models work the same way. Configs name a catalog key, never an SDK. Switching the judge from Gemini to a local Ollama model is a configuration change, not a code change. Because the router builds one chain per key, each model gets its own concurrency limit (PRV-04, PRV-05, NFR-06).

**Satisfies:** EVL-01, EVL-09, EVL-10, PRV-04, PRV-05.

### PAT-09 Explicit state machine

**What:** lifecycle states and allowed transitions are declared as data, and every status change goes through one guarded `transition()`.

**Where:** `RunStatus` for evaluation runs and optimization jobs, `case_task.status`, `dataset_version.status`, `CandidateStatus` ([LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle)). In the database, transitions are guarded updates (`WHERE status = ANY(:allowed_from)`, [DB-12](02-data-model.md#db-12-integrity-rules)).

**Why:**
- Cancellation, limits, crashes, and finalization can happen concurrently from different workers. A transition table with compare-and-set updates makes races safe. For example, a cancel racing a finalize ends in exactly one terminal state.
- `limit_reached` and `cancelled` must be distinct, visible states with reasons (NFR-02), not variants of "failed".
- Terminal states have no outgoing edges. That's how "never automatically continue" is enforced structurally (NFR-02, OPT-11).

**Alternative considered:** the GoF *State* pattern, with a class per state. That's more ceremony than this needs, since the states have almost no state-specific behavior. A transition table is simpler and easy to mirror in SQL.

**Satisfies:** EXP-03, NFR-02, NFR-04, OPT-11.

---

## Distributed and reliability patterns

### PAT-10 Competing consumers on a transactional queue

**What:** many workers pull from one queue, and each item is processed by exactly one worker at a time. The queue lives in the same Postgres database as the data, using `FOR UPDATE SKIP LOCKED` plus leases.

**Where:** the `job` and `case_task` tables ([DB-08](02-data-model.md#db-08-work-queues), [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker)).

**Why:**
- **Transactional enqueue.** "Create the run and enqueue `start_run`" and "complete the last task and enqueue `finalize_run`" commit atomically with the data. An external broker would need an outbox to give the same guarantee.
- **Fine-grained work units** (one case sample) give natural parallelism, progress reporting (RUN-02), partial results (RUN-04), and cheap resume (RUN-09).
- **Fewer moving parts.** No Redis or RabbitMQ in v1 (A2, internal Docker deployment). The plan says to add a queue service "only if required". It isn't required.

**Cost and limits:** Postgres handles thousands of claims per second, far more than Vertex quota allows, so it won't be the bottleneck. If it ever becomes one, the `JobQueue` port lets us switch to Cloud Tasks or Pub/Sub.

**Satisfies:** RUN-02, RUN-04, RUN-09, NFR-06, NFR-07.

### PAT-14 Idempotent consumer with retry and backoff

**What:** processing the same message twice has the same effect as processing it once. Transient failures are retried with exponential backoff and jitter.

**Where:**
- `UNIQUE (run_id, case_id, sample_index)` with `ON CONFLICT DO NOTHING` for case results
- `dedupe_key` for jobs such as `finalize_run`
- `Idempotency-Key` on POST endpoints
- Idempotent state transitions (a transition to the state you're already in is a no-op)
- `RetryingGeneration` and case-task `retry_wait`

**Why:**
- Leases mean a crashed or slow worker's task may run again, so **at-least-once** delivery is inherent. Idempotency turns that into **effectively-once** results without distributed locks.
- Provider errors (429, 5xx) are expected at volume. Backoff with full jitter avoids synchronized retry storms across workers. Separating `error` from `fail` keeps infrastructure noise out of quality metrics (RUN-03).
- The circuit breaker (N consecutive non-retryable errors fails the run) stops a misconfigured run, such as one with a wrong model or missing permission, from burning the budget one case at a time.

**Satisfies:** RUN-03, RUN-04, RUN-09, NFR-07.

### PAT-11 Process manager with a checkpointed workflow

**What:** a long-running coordinator holds the state of a multi-step business process. It reacts to events (here, "child runs finished") and decides the next step. Its state is checkpointed, so it survives restarts.

**Where:** the optimization job, implemented as a LangGraph graph with `PostgresSaver`. It uses `interrupt()` while waiting and `Command(resume)` to continue ([HLD-06](01-high-level-design.md#hld-06-optimization-orchestration), [LLD-14](03-low-level-design.md#lld-14-optimization-workflow)).

**Why:**
- The optimization loop has real control flow: iterate, branch on guard results, stop on several conditions, run the holdout phase. It spans minutes to hours. A checkpointed graph makes that flow explicit, inspectable, and resumable after a crash.
- **Orchestration over choreography.** One component owns the loop's decisions, which is easier to reason about and audit than handlers reacting to each other's events. That matters for "never continue automatically" (NFR-02).
- **Delegation instead of duplication.** Candidate evaluation is just a normal evaluation run, so retries, budgets, results, comparison, and export are reused unchanged (OPT-09).
- **Waiting doesn't hold a worker.** `interrupt()` frees the worker. The last child run's finalizer wakes the job.

**Why LangGraph and not a hand-written loop:** LangGraph's built-in checkpointing, interrupt and resume, and graph visualization save real work for this loop, and the requirements already name it. We limit it to **orchestration**. Nodes call our use cases, and graph state holds only IDs. That keeps the dependency replaceable by a plain state machine if it causes friction (decision D3 in the requirements doc).

**Satisfies:** OPT-01 to OPT-13, NFR-02, NFR-07.

### PAT-13 Reservation (escrow) budgets

**What:** before consuming a limited resource, reserve the *worst-case* amount atomically. After use, settle to the actual amount and release the rest. Reservations are recorded in a ledger.

**Where:** `PgBudgetGuard` and the `budget` / `budget_ledger` tables, hierarchical from run to job ([HLD-07](01-high-level-design.md#hld-07-budgets-and-limits), [LLD-10](03-low-level-design.md#lld-10-budget-guard), [DB-09](02-data-model.md#db-09-budgets)).

**Why:**
- NFR-01 requires *hard* limits, and NFR-04 allows only in-flight calls to finish. Counting usage *after* calls can't guarantee that: 50 concurrent calls could all start under the limit and overshoot it together. Reserving first makes the limit hold even under concurrency, and the overshoot is bounded by what was already reserved.
- A hierarchical chain (child run → job) lets candidate runs reuse the normal run machinery while the job-level cap still binds.
- The ledger gives an audit trail of spend per call kind (generation, judge, optimizer), which NFR-03 needs for displaying usage.

**Cost:** one extra short transaction per model call (row locks in a fixed order), plus a reaper for orphaned reservations. That's negligible next to a model call's latency.

**Satisfies:** NFR-01, NFR-02, NFR-03, NFR-04, OPT-10.

---

## Data patterns

### PAT-12 Immutable snapshots and content addressing

**What:** anything a result depends on is stored as an immutable value, identified by a hash of its content. Changes create new values. Equality of hashes means equality of conditions.

**Where:**
- `prompt_version`, `dataset_version` (CSV plus file hashes), `generation_config`, `evaluation_config`, and `comparison_context` (hash of hashes)
- `config_snapshot` on runs
- Database triggers that forbid updates ([DB-12](02-data-model.md#db-12-integrity-rules), [LLD-18](03-low-level-design.md#lld-18-context-hashing))

**Why:**
- F1 (comparability) is the product's core promise. If configs could change in place, any historical comparison could silently become meaningless. Immutability makes "these two runs used the same conditions" a *checkable fact* (`context_hash` equality), and lets the UI explain mismatches field by field (CMP-03).
- Deduplication falls out for free: identical drafts reuse one version (PRM-04), and identical (version, context) pairs allow run reuse (RUN-07, saving cost).
- Lineage (`parent_id`) plus immutability gives a Git-like history, which the diff features build on (CMP-01).

**Cost:** more rows, and "edit" becomes "create a new version". Both are cheap at this scale and match how users think about versions.

**Satisfies:** PRM-04, DS-07, RUN-05, RUN-06, RUN-07, CMP-03, OPT-08, OPT-09, NFR-05.

### PAT-16 CQRS-lite read models

**What:** keep the transactional write model normalized, and maintain **denormalized read models** for screens that need fast aggregates. Writes and reads use different code paths. This is "lite" because there is one database and no separate event store.

**Where:**
- `evaluation_run` counters and `aggregates` (updated with each case result and recomputed at finalize)
- `candidate.scores` (the tradeoff snapshot)
- `comparison_context.components`
- Dedicated query services for the results table and run comparison ([DB-13](02-data-model.md#db-13-indexes-and-key-queries))

**Why:**
- The UI polls progress every few seconds (RUN-02) and shows aggregate cards and tradeoff tables (RES-01, CMP-05). Recomputing those from `metric_result` (potentially millions of rows) on every poll would be wasteful.
- Query services can use SQL designed for the screen (window functions, joins across runs) without bending the domain repositories.

**Cost:** read models can be briefly stale (bounded by finalize) and must be recomputable. Every aggregate can be rebuilt from the source tables with an admin command.

**Satisfies:** RUN-02, RES-01, RES-02, CMP-02, CMP-05, NFR-08.

---

## Frontend pattern

### PAT-17 Server-state cache with polling (frontend)

**What:** treat the server as the source of truth. The client caches server responses (TanStack Query), invalidates them on mutations, and polls resources that are still changing. No global client-side store duplicates server data.

**Where:** all feature modules ([HLD-12](01-high-level-design.md#hld-12-frontend-architecture), [LLD-21](03-low-level-design.md#lld-21-frontend)).

**Why:**
- Almost all state is long-lived server state that other workers change (run progress, job iterations). A client store would just be a stale copy that needs synchronizing.
- Polling fits the requirements' "status polling first, SSE later". The polling hook is the single place to switch to SSE later without changing components.
- A typed client generated from OpenAPI keeps the frontend and backend contracts consistent.

**Satisfies:** RUN-02, NFR-03, NFR-08.

---

## Patterns we deliberately don't use

| Pattern | Why not (for v1) | Revisit when |
|---|---|---|
| **Microservices** | Cross-module transactions (result, counters, finalize) would become distributed sagas. Too much operational overhead for an internal tool. | Worker scaling needs independent deployment, e.g. Cloud Run Jobs |
| **Event sourcing** | Immutable snapshots plus an audit table already give reproducibility and history. Rebuilding state from events adds complexity with no requirement behind it. | Auditors need full replay of every state change |
| **External message broker** (Celery, Redis, RabbitMQ) | Loses transactional enqueue, adds a service. Postgres throughput is far beyond Vertex quota. | Multi-region workers or a very high task rate |
| **Choreography** (handlers react to each other's events) | Spreads the optimization loop's decisions across handlers, so it's hard to audit "no automatic continuation". | — |
| **Full CQRS** with separate read database | One Postgres instance meets NFR-08 at the expected scale | Analytics across many experiments |
| **Generic DI container** | Constructor injection plus two composition roots is clearer | Wiring grows unmanageable |
| **GoF State pattern** (class per state) | States carry no behavior. A transition table is simpler and mirrors SQL guards. | States gain substantial behavior |
| **Plugin loading at runtime** (entry points) | Evaluators are first-party. The registry is enough. | Teams want to ship their own evaluators |
