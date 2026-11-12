# Design Documentation — Agentic Prompt Optimizer

| | |
|---|---|
| **Status** | Draft v1 (for iteration) |
| **Date** | 2026-11-12 |
| **Requirements baseline** | [Requirements & HLD, Draft v2.1](../requirements-and-design.md) |
| **Guides** | [Free and local models setup](../guides/local-free-models.md) |

## Document map

| # | Document | Contents | Diagram types |
|---|---|---|---|
| 1 | [High-level design](01-high-level-design.md) | Architecture style, system context, containers, layering, modules, execution model, optimization orchestration, budgets, reproducibility, security, deployment, observability, frontend, API conventions, failure scenarios, model providers | C4-style context and container views, component and deployment views, flowcharts |
| 2 | [Data model](02-data-model.md) | Conventions, full ERD, every table with columns, integrity rules, queue and budget SQL, indexes, key queries, sizing | UML / ER diagrams, SQL |
| 3 | [Low-level design](03-low-level-design.md) | Package structure, domain model, each subsystem's classes, algorithms, sequences, and state machines, API endpoint map, frontend components, error taxonomy, model catalog and provider routing | UML class, sequence, state, and activity diagrams |
| 4 | [Design patterns](04-design-patterns.md) | Each pattern used: what it is, where, **why**, cost. Patterns deliberately not used. | Force → pattern map |

## Conventions

- **Design element IDs:** `HLD-nn`, `DB-nn`, `LLD-nn`, `PAT-nn`. Each is a heading, so it can be linked (e.g. `03-low-level-design.md#lld-10-budget-guard`).
- **Forward traceability:** each design section starts with **Satisfies:**, linking to the requirement IDs it realizes.
- **Backward traceability:** the [matrix below](#traceability-matrix) lists every requirement and the design elements that realize it.
- **Diagrams** are Mermaid, so they render on GitHub, GitLab, and VS Code and can be diffed in review. UML class, sequence, state, activity, and ER notation are used. C4-style views are drawn as flowcharts.
- **Assumed stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, PostgreSQL 16, LangGraph + `langgraph-checkpoint-postgres`, `google-genai` (Vertex AI), `httpx` for OpenAI-compatible endpoints (optional Ollama or vLLM model server), React + TypeScript + TanStack Query.
- **Open decisions:** where the design depends on an [open decision](../requirements-and-design.md#12-open-decisions-with-proposed-defaults), it assumes the proposed default and names the Q-number. See [Open decisions in the design](#open-decisions-in-the-design).

## Architecture in one paragraph

A **modular monolith** with **hexagonal** layering, deployed as a stateless `api` and a pool of `worker`s over one PostgreSQL database. The API only validates, snapshots, and enqueues. Workers claim fine-grained **case tasks** (one model call plus its evaluation) from a **transactional Postgres queue**, so runs are parallel, resumable, and keep partial results. Everything a result depends on is an **immutable, content-addressed snapshot**, and a **comparison-context hash** decides whether two results are comparable. Models come from an admin **model catalog**. Vertex AI is primary, and one OpenAI-compatible adapter reaches **free or local models** (Ollama, vLLM), with target, judge, and optimizer chosen separately. Every model call, on any provider, goes through a **decorator chain** that enforces a **reserve-before-call budget**, retries, rate limits, and redacted telemetry. The optimization loop is a **checkpointed LangGraph process manager**. It runs candidates as ordinary evaluation runs, sleeps while they run, and stops for good when a limit or stop condition is hit. Evaluation is a **Strategy / Composite / Specification** pipeline that always explains its verdicts.

---

## Traceability matrix

Requirement IDs link to the [requirements document](../requirements-and-design.md). Design elements link to their sections.

### Projects and experiments (EXP)

| Req | Summary | Design elements |
|---|---|---|
| EXP-01 | Create, view, rename, archive | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [LLD-19](03-low-level-design.md#lld-19-api-layer) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| EXP-02 | Experiment aggregates its versions, data, configs, runs | [HLD-04](01-high-level-design.md#hld-04-modules) · [DB-02](02-data-model.md#db-02-overview) · [LLD-02](03-low-level-design.md#lld-02-domain-model) |
| EXP-03 | Separate experiment vs run status | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) · [PAT-09](04-design-patterns.md#pat-09-explicit-state-machine) |
| EXP-04 | Overview and timeline | [HLD-12](01-high-level-design.md#hld-12-frontend-architecture) · [LLD-21](03-low-level-design.md#lld-21-frontend) · [DB-13](02-data-model.md#db-13-indexes-and-key-queries) |

### Prompt authoring and versioning (PRM)

| Req | Summary | Design elements |
|---|---|---|
| PRM-01 | Byte-exact storage | [DB-01](02-data-model.md#db-01-conventions) · [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [LLD-03](03-low-level-design.md#lld-03-prompt-templating) |
| PRM-02 | Variable syntax, strict rendering | [LLD-03](03-low-level-design.md#lld-03-prompt-templating) |
| PRM-03 | Missing and unused variables | [LLD-03](03-low-level-design.md#lld-03-prompt-templating) · [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) |
| PRM-04 | Snapshot on run, dedup | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [DB-12](02-data-model.md#db-12-integrity-rules) · [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) · [PAT-12](04-design-patterns.md#pat-12-immutable-snapshots-and-content-addressing) |
| PRM-05 | Version metadata and lineage | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [DB-11](02-data-model.md#db-11-users-and-audit) · [LLD-02](03-low-level-design.md#lld-02-domain-model) |
| PRM-06 | Load version into draft | [LLD-19](03-low-level-design.md#lld-19-api-layer) |
| PRM-07 | Variables in system instructions | [LLD-03](03-low-level-design.md#lld-03-prompt-templating) |

### Datasets and files (DS)

| Req | Summary | Design elements |
|---|---|---|
| DS-01 | Three-column CSV contract | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) |
| DS-02 | Stable internal case IDs | [DB-01](02-data-model.md#db-01-conventions) · [DB-04](02-data-model.md#db-04-datasets) |
| DS-03 | Validation coverage | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) · [LLD-05](03-low-level-design.md#lld-05-file-storage) · [PAT-07](04-design-patterns.md#pat-07-specification) |
| DS-04 | Row/column errors with hints | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) · [LLD-22](03-low-level-design.md#lld-22-error-handling) · [HLD-13](01-high-level-design.md#hld-13-api-conventions) |
| DS-05 | Allowed types, content sniffing | [LLD-05](03-low-level-design.md#lld-05-file-storage) |
| DS-06 | Root jail, no traversal | [LLD-05](03-low-level-design.md#lld-05-file-storage) · [HLD-09](01-high-level-design.md#hld-09-security-architecture) |
| DS-07 | Immutable, content-hashed versions | [DB-04](02-data-model.md#db-04-datasets) · [DB-12](02-data-model.md#db-12-integrity-rules) · [LLD-05](03-low-level-design.md#lld-05-file-storage) |
| DS-08 | Preview | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) · [LLD-19](03-low-level-design.md#lld-19-api-layer) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| DS-09 | Optimization/holdout split | [DB-04](02-data-model.md#db-04-datasets) · [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) |
| DS-10 *(C)* | Zip bundle upload | [LLD-05](03-low-level-design.md#lld-05-file-storage) (`BundleStorage` extension point) · [HLD-03](01-high-level-design.md#hld-03-backend-layering) |
| DS-11 *(C)* | Per-case tags | [DB-04](02-data-model.md#db-04-datasets) (reserved `tags` column) |

### Execution (RUN)

| Req | Summary | Design elements |
|---|---|---|
| RUN-01 | One call per case × R | [HLD-05](01-high-level-design.md#hld-05-execution-model) · [LLD-06](03-low-level-design.md#lld-06-generation-client) · [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) |
| RUN-02 | Async with progress | [HLD-05](01-high-level-design.md#hld-05-execution-model) · [HLD-13](01-high-level-design.md#hld-13-api-conventions) · [DB-06](02-data-model.md#db-06-runs-and-results) · [PAT-16](04-design-patterns.md#pat-16-cqrs-lite-read-models) |
| RUN-03 | Retries for transient errors | [LLD-06](03-low-level-design.md#lld-06-generation-client) · [LLD-22](03-low-level-design.md#lld-22-error-handling) · [PAT-14](04-design-patterns.md#pat-14-idempotent-consumer-with-retry-and-backoff) |
| RUN-04 | Per-case persistence | [HLD-05](01-high-level-design.md#hld-05-execution-model) · [DB-06](02-data-model.md#db-06-runs-and-results) · [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) · [PAT-02](04-design-patterns.md#pat-02-repository-and-unit-of-work) |
| RUN-05 | Immutable run snapshot | [HLD-08](01-high-level-design.md#hld-08-reproducibility-and-comparability) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) · [DB-06](02-data-model.md#db-06-runs-and-results) · [LLD-18](03-low-level-design.md#lld-18-context-hashing) |
| RUN-06 | Pinned model IDs | [LLD-06](03-low-level-design.md#lld-06-generation-client) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) |
| RUN-07 | Run reuse | [HLD-08](01-high-level-design.md#hld-08-reproducibility-and-comparability) · [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) · [DB-13](02-data-model.md#db-13-indexes-and-key-queries) |
| RUN-08 | Repeats | [DB-06](02-data-model.md#db-06-runs-and-results) · [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) · [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) |
| RUN-09 | Resume after restart | [HLD-05](01-high-level-design.md#hld-05-execution-model) · [DB-08](02-data-model.md#db-08-work-queues) · [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) · [HLD-14](01-high-level-design.md#hld-14-failure-scenarios) |

### Evaluation (EVL)

| Req | Summary | Design elements |
|---|---|---|
| EVL-01 | Evaluator interface | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) · [PAT-05](04-design-patterns.md#pat-05-strategy) · [PAT-08](04-design-patterns.md#pat-08-registry-and-factory) |
| EVL-02 | JSON evaluator metrics | [LLD-08](03-low-level-design.md#lld-08-json-comparison) |
| EVL-03 | Explicit normalization defaults | [LLD-08](03-low-level-design.md#lld-08-json-comparison) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) |
| EVL-04 *(S)* | Weights, ignored paths, unordered arrays | [LLD-08](03-low-level-design.md#lld-08-json-comparison) |
| EVL-05 | Deterministic text checks | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) |
| EVL-06 | Editable, versioned rubric judge | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) |
| EVL-07 | Pass criteria and verdict | [LLD-09](03-low-level-design.md#lld-09-pass-criteria) · [PAT-06](04-design-patterns.md#pat-06-composite) · [PAT-07](04-design-patterns.md#pat-07-specification) |
| EVL-08 | Judgments labelled | [DB-06](02-data-model.md#db-06-runs-and-results) (`is_judgment`) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| EVL-09 *(S)* | Vertex eval and Jev adapters | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) · [PAT-03](04-design-patterns.md#pat-03-adapter) · [HLD-01](01-high-level-design.md#hld-01-system-context) |
| EVL-10 *(S)* | Re-score without regenerating | [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) · [DB-06](02-data-model.md#db-06-runs-and-results) · [DB-10](02-data-model.md#db-10-blobs-and-retention) |
| EVL-11 *(C)* | Judge calibration | [DB-06](02-data-model.md#db-06-runs-and-results) (reserved `judge_feedback`) |

### Optimization (OPT)

| Req | Summary | Design elements |
|---|---|---|
| OPT-01 | Explicit start, baseline required | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) (`load_job`) · [LLD-19](03-low-level-design.md#lld-19-api-layer) |
| OPT-02 | Target selection, layer lock | [LLD-15](03-low-level-design.md#lld-15-candidate-guards) (`LayerLockGuard`) |
| OPT-03 | Optimizer inputs, optimization split only | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |
| OPT-04 | Dataset content is untrusted data | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) · [HLD-09](01-high-level-design.md#hld-09-security-architecture) |
| OPT-05 | Rationale and changed layers | [DB-07](02-data-model.md#db-07-optimization) · [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |
| OPT-06 | Variable contract guard | [LLD-15](03-low-level-design.md#lld-15-candidate-guards) |
| OPT-07 | Leakage guard | [LLD-15](03-low-level-design.md#lld-15-candidate-guards) |
| OPT-08 | Optimizer can't change data or configs | [HLD-08](01-high-level-design.md#hld-08-reproducibility-and-comparability) · [DB-12](02-data-model.md#db-12-integrity-rules) · [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |
| OPT-09 | Same comparison context | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) · [LLD-18](03-low-level-design.md#lld-18-context-hashing) |
| OPT-10 | Hard job limits | [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits) · [LLD-10](03-low-level-design.md#lld-10-budget-guard) · [DB-09](02-data-model.md#db-09-budgets) |
| OPT-11 | Stop conditions, no new jobs | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) (`check_stop`) · [LLD-13](03-low-level-design.md#lld-13-cancellation-and-limits) · [LLD-16](03-low-level-design.md#lld-16-ranking-and-selection) |
| OPT-12 | Retain all candidates | [DB-07](02-data-model.md#db-07-optimization) |
| OPT-13 *(S)* | Holdout confirmation | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) (`launch_holdout`) · [DB-04](02-data-model.md#db-04-datasets) |
| OPT-14 *(S)* | Separate optimizer config | [DB-07](02-data-model.md#db-07-optimization) · [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |

### Comparison and acceptance (CMP)

| Req | Summary | Design elements |
|---|---|---|
| CMP-01 | Git-style split diffs | [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| CMP-02 | Result comparison, transitions | [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) · [DB-13](02-data-model.md#db-13-indexes-and-key-queries) |
| CMP-03 | Uncontrolled comparison labelled | [HLD-08](01-high-level-design.md#hld-08-reproducibility-and-comparability) · [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) · [LLD-18](03-low-level-design.md#lld-18-context-hashing) |
| CMP-04 *(S)* | Noise threshold with repeats | [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) · [LLD-16](03-low-level-design.md#lld-16-ranking-and-selection) |
| CMP-05 | Tradeoff table, no forced winner | [LLD-16](03-low-level-design.md#lld-16-ranking-and-selection) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| CMP-06 | Explicit accept | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [LLD-19](03-low-level-design.md#lld-19-api-layer) · [DB-11](02-data-model.md#db-11-users-and-audit) |
| CMP-07 | Start job from any version | [LLD-19](03-low-level-design.md#lld-19-api-layer) · [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |

### Results and export (RES)

| Req | Summary | Design elements |
|---|---|---|
| RES-01 | Run overview | [DB-06](02-data-model.md#db-06-runs-and-results) (`aggregates`) · [PAT-16](04-design-patterns.md#pat-16-cqrs-lite-read-models) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| RES-02 | Filterable case table | [DB-13](02-data-model.md#db-13-indexes-and-key-queries) · [LLD-19](03-low-level-design.md#lld-19-api-layer) · [HLD-13](01-high-level-design.md#hld-13-api-conventions) |
| RES-03 | Case detail | [LLD-21](03-low-level-design.md#lld-21-frontend) · [DB-10](02-data-model.md#db-10-blobs-and-retention) |
| RES-04 | CSV/JSON export | [LLD-20](03-low-level-design.md#lld-20-export) |
| RES-05 *(S)* | Failure clusters | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) (`analyze_failures`) · [DB-06](02-data-model.md#db-06-runs-and-results) |

### Model providers (PRV)

| Req | Summary | Design elements |
|---|---|---|
| PRV-01 | Provider-neutral interface for all model calls | [HLD-15](01-high-level-design.md#hld-15-model-providers) · [LLD-06](03-low-level-design.md#lld-06-generation-client) · [PAT-03](04-design-patterns.md#pat-03-adapter) |
| PRV-02 | Vertex AI adapter | [LLD-06](03-low-level-design.md#lld-06-generation-client) |
| PRV-03 *(S)* | OpenAI-compatible adapter | [LLD-06](03-low-level-design.md#lld-06-generation-client) · [HLD-02](01-high-level-design.md#hld-02-containers) · [Setup guide](../guides/local-free-models.md) |
| PRV-04 | Model catalog | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) · [PAT-08](04-design-patterns.md#pat-08-registry-and-factory) |
| PRV-05 | Independent target, judge, optimizer | [HLD-15](01-high-level-design.md#hld-15-model-providers) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) · [DB-07](02-data-model.md#db-07-optimization) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| PRV-06 | Capability check before a run | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) (`CapabilityRule`, `ContextWindowRule`) |
| PRV-07 *(S)* | Production-model warning | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) · [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| PRV-08 | Zero-price models still bounded | [LLD-10](03-low-level-design.md#lld-10-budget-guard) · [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits) |
| PRV-09 | Data-policy guard | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) (`DataPolicyRule`) · [HLD-09](01-high-level-design.md#hld-09-security-architecture) · [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions) |
| PRV-10 *(S)* | Replay provider | [LLD-06](03-low-level-design.md#lld-06-generation-client) · [PAT-03](04-design-patterns.md#pat-03-adapter) |
| PRV-11 *(C)* | PDF fallback conversion | [LLD-06](03-low-level-design.md#lld-06-generation-client) (blocked by default, option reserved) |
| PRV-12 *(S)* | Local-model pinning and reproducibility | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) (`PinVerifier`) · [LLD-18](03-low-level-design.md#lld-18-context-hashing) · [DB-05](02-data-model.md#db-05-configurations-and-comparison-contexts) |

### Non-functional (NFR)

| Req | Summary | Design elements |
|---|---|---|
| NFR-01 | Bounded execution | [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits) · [LLD-10](03-low-level-design.md#lld-10-budget-guard) · [DB-09](02-data-model.md#db-09-budgets) · [PAT-13](04-design-patterns.md#pat-13-reservation-escrow-budgets) · [PAT-04](04-design-patterns.md#pat-04-decorator) |
| NFR-02 | No automatic continuation | [HLD-06](01-high-level-design.md#hld-06-optimization-orchestration) · [LLD-13](03-low-level-design.md#lld-13-cancellation-and-limits) · [PAT-09](04-design-patterns.md#pat-09-explicit-state-machine) |
| NFR-03 | Visible budget and estimate | [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits) · [LLD-10](03-low-level-design.md#lld-10-budget-guard) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| NFR-04 | Safe stop | [LLD-13](03-low-level-design.md#lld-13-cancellation-and-limits) · [HLD-14](01-high-level-design.md#hld-14-failure-scenarios) |
| NFR-05 | Reproducibility | [HLD-08](01-high-level-design.md#hld-08-reproducibility-and-comparability) · [LLD-18](03-low-level-design.md#lld-18-context-hashing) · [DB-12](02-data-model.md#db-12-integrity-rules) · [PAT-12](04-design-patterns.md#pat-12-immutable-snapshots-and-content-addressing) |
| NFR-06 | Throughput within quota | [HLD-05](01-high-level-design.md#hld-05-execution-model) · [LLD-06](03-low-level-design.md#lld-06-generation-client) · [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) |
| NFR-07 | Reliability | [HLD-14](01-high-level-design.md#hld-14-failure-scenarios) · [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker) · [PAT-10](04-design-patterns.md#pat-10-competing-consumers-on-a-transactional-queue) · [PAT-14](04-design-patterns.md#pat-14-idempotent-consumer-with-retry-and-backoff) |
| NFR-08 | UI responsiveness | [DB-13](02-data-model.md#db-13-indexes-and-key-queries) · [HLD-13](01-high-level-design.md#hld-13-api-conventions) · [LLD-21](03-low-level-design.md#lld-21-frontend) |
| NFR-09 | Observability, no content in logs | [HLD-11](01-high-level-design.md#hld-11-observability) · [LLD-06](03-low-level-design.md#lld-06-generation-client) · [LLD-22](03-low-level-design.md#lld-22-error-handling) |

### Security and data handling (SEC)

| Req | Summary | Design elements |
|---|---|---|
| SEC-01 | Server-side secrets | [HLD-09](01-high-level-design.md#hld-09-security-architecture) · [HLD-10](01-high-level-design.md#hld-10-deployment) |
| SEC-02 | Access control, audit | [HLD-09](01-high-level-design.md#hld-09-security-architecture) · [DB-11](02-data-model.md#db-11-users-and-audit) |
| SEC-03 | Untrusted content | [HLD-09](01-high-level-design.md#hld-09-security-architecture) · [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem) · [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |
| SEC-04 | Filesystem restrictions | [LLD-05](03-low-level-design.md#lld-05-file-storage) |
| SEC-05 | Retention | [DB-10](02-data-model.md#db-10-blobs-and-retention) |
| SEC-06 | Safe rendering | [LLD-21](03-low-level-design.md#lld-21-frontend) · [HLD-09](01-high-level-design.md#hld-09-security-architecture) |
| SEC-07 | Model data policy | [HLD-15](01-high-level-design.md#hld-15-model-providers) · [HLD-09](01-high-level-design.md#hld-09-security-architecture) · [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) |

### Acceptance criteria → design

| AC | Main design elements |
|---|---|
| AC1 | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions), [LLD-03](03-low-level-design.md#lld-03-prompt-templating) |
| AC2 | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation), [LLD-05](03-low-level-design.md#lld-05-file-storage) |
| AC3 | [HLD-05](01-high-level-design.md#hld-05-execution-model), [LLD-11](03-low-level-design.md#lld-11-work-queue-and-worker), [LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle) |
| AC4 | [LLD-08](03-low-level-design.md#lld-08-json-comparison) |
| AC5 | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem), [LLD-09](03-low-level-design.md#lld-09-pass-criteria) |
| AC6 | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow), [LLD-15](03-low-level-design.md#lld-15-candidate-guards), [LLD-16](03-low-level-design.md#lld-16-ranking-and-selection) |
| AC7 | [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits), [LLD-10](03-low-level-design.md#lld-10-budget-guard), [LLD-13](03-low-level-design.md#lld-13-cancellation-and-limits) |
| AC8 | [LLD-17](03-low-level-design.md#lld-17-comparison-and-diff) |
| AC9 | [DB-03](02-data-model.md#db-03-experiments-and-prompt-versions), [LLD-19](03-low-level-design.md#lld-19-api-layer) |
| AC10 | [LLD-20](03-low-level-design.md#lld-20-export) |
| AC11 | [HLD-15](01-high-level-design.md#hld-15-model-providers), [LLD-06](03-low-level-design.md#lld-06-generation-client), [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing), [setup guide](../guides/local-free-models.md) |

---

## Open decisions in the design

Where the design depends on an [open decision](../requirements-and-design.md#12-open-decisions-with-proposed-defaults), it assumes the proposed default. Changing one of these affects only the elements listed:

| Q | Assumed | Change affects |
|---|---|---|
| Q1 Variable syntax | `{{name}}`, `\{{` escape | [LLD-03](03-low-level-design.md#lld-03-prompt-templating) |
| Q2 Variables in system | Allowed | [LLD-03](03-low-level-design.md#lld-03-prompt-templating), [LLD-15](03-low-level-design.md#lld-15-candidate-guards) |
| Q3 File placement | **Decided:** user text first, then files at the end (in `file_paths_json` order), in one user turn | [LLD-06](03-low-level-design.md#lld-06-generation-client) |
| Q4, Q5 JSON policies | User picks the extra-fields policy. Arrays are ordered. | [LLD-08](03-low-level-design.md#lld-08-json-comparison) |
| Q6, Q7 Rubric and pass defaults | 4 criteria, ≥ 4 | [LLD-07](03-low-level-design.md#lld-07-evaluation-subsystem), [LLD-09](03-low-level-design.md#lld-09-pass-criteria) |
| Q8 Holdout | 70/30 when there are at least 30 cases | [LLD-04](03-low-level-design.md#lld-04-dataset-ingestion-and-validation) |
| Q9 Limits | Defaults and maximums in `config/limits.yaml` | [HLD-07](01-high-level-design.md#hld-07-budgets-and-limits), [DB-14](02-data-model.md#db-14-migrations-and-sizing) |
| Q10 Optimizer model | Separate, pinned | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow) |
| Q11 Auth | SSO proxy | [HLD-09](01-high-level-design.md#hld-09-security-architecture), [DB-11](02-data-model.md#db-11-users-and-audit) |
| Q12 Mount and retention | `/data/datasets`, 90 days | [HLD-10](01-high-level-design.md#hld-10-deployment), [DB-10](02-data-model.md#db-10-blobs-and-retention) |
| Q13 Tags column | Deferred (column reserved) | [DB-04](02-data-model.md#db-04-datasets) |
| Q14 "both" target | Allowed | [LLD-14](03-low-level-design.md#lld-14-optimization-workflow), [LLD-15](03-low-level-design.md#lld-15-candidate-guards) |
| Q15 Free hosted tiers | Admin opt-in, non-sensitive only | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing) |
| Q16 Example local models | Small text, vision, largest-for-judge | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing), [setup guide](../guides/local-free-models.md) |
| Q17 Catalog management | Admin YAML, no in-app editing | [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing), [HLD-10](01-high-level-design.md#hld-10-deployment) |

## Not yet designed (deliberately)

- **EVL-11** judge calibration UI. Only the table is reserved.
- **DS-10** bundle upload flow. Only the storage adapter seam exists.
- **Server-sent events** for live progress. Polling is used in v1, and the polling hook is the seam for switching.
- **Optimizer meta-prompt wording.** Only its structure and rules are fixed here. The wording will be tuned in the Phase 4 spike.
