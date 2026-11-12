# Data Model (DB Design)

| | |
|---|---|
| **Status** | Draft v1 |
| **Date** | 2026-11-12 |
| **Database** | PostgreSQL 16 |
| **Related** | [Index & traceability](README.md) · [HLD](01-high-level-design.md) · [LLD](03-low-level-design.md) · [Design patterns](04-design-patterns.md) |

Each section begins with a **Satisfies** line that links to the [requirements](../requirements-and-design.md).

---

## DB-01 Conventions

**Satisfies:** [NFR-05](../requirements-and-design.md#8-non-functional-requirements-nfr) · [PRM-01](../requirements-and-design.md#52-prompt-authoring-and-versioning-prm)

| Topic | Convention | Why |
|---|---|---|
| Primary keys | `uuid`, generated as **UUIDv7** by the application | Time-ordered, so inserts stay index-friendly. IDs are safe to expose and can be generated before insert, which lets a single unit of work build a whole object graph. |
| Deterministic IDs | `dataset_case.id = uuid5(dataset_version_id, row_number)` | Stable case IDs (DS-02). Split assignment can then be computed. |
| Timestamps | `timestamptz`, always UTC, `created_at DEFAULT now()` | — |
| Enumerations | `text` plus a `CHECK (col IN (...))` constraint | Easier to migrate than native `ENUM`. Values are mirrored as Python `StrEnum`s. |
| Flexible specs | `jsonb` with a `"schema_version"` key, validated by Pydantic models | Evaluator specs and limits change faster than the schema. Validation happens at the boundary. |
| Text fidelity | Prompt text is stored as `text`, never trimmed or normalized | Byte-exact diffs (PRM-01, CMP-01). |
| Immutability | Triggers reject `UPDATE` of content columns on snapshot tables ([DB-12](#db-12-integrity-rules)) | Reproducibility is enforced in the database, not left to convention. |
| Naming | `snake_case`, singular table names, `<table>_id` foreign keys | — |
| Users | `created_by` / `accepted_by` are `uuid` foreign keys to `app_user` | Audit (SEC-02). |

---

## DB-02 Overview

**Satisfies:** [EXP-02](../requirements-and-design.md#51-projects-and-experiments-exp) · [Glossary](../requirements-and-design.md#2-glossary)

```mermaid
erDiagram
  PROJECT ||--o{ EXPERIMENT : groups
  EXPERIMENT ||--o{ PROMPT_VERSION : has
  EXPERIMENT ||--o{ VERSION_ACCEPTANCE : records
  EXPERIMENT ||--o{ DATASET_VERSION : has
  EXPERIMENT ||--o{ GENERATION_CONFIG : has
  EXPERIMENT ||--o{ EVALUATION_CONFIG : has
  EXPERIMENT ||--o{ EVALUATION_RUN : has
  EXPERIMENT ||--o{ OPTIMIZATION_JOB : has
  DATASET_VERSION ||--o{ DATASET_CASE : contains
  DATASET_CASE ||--o{ CASE_FILE : attaches
  DATASET_VERSION ||--o{ SPLIT_SCHEME : splits
  SPLIT_SCHEME ||--o{ CASE_SPLIT : assigns
  COMPARISON_CONTEXT }o--|| DATASET_VERSION : uses
  COMPARISON_CONTEXT }o--o| SPLIT_SCHEME : uses
  COMPARISON_CONTEXT }o--|| GENERATION_CONFIG : uses
  COMPARISON_CONTEXT }o--|| EVALUATION_CONFIG : uses
  EVALUATION_RUN }o--|| PROMPT_VERSION : evaluates
  EVALUATION_RUN }o--|| COMPARISON_CONTEXT : "runs under"
  EVALUATION_RUN ||--o{ CASE_TASK : schedules
  EVALUATION_RUN ||--o{ CASE_RESULT : produces
  EVALUATION_RUN ||--o{ RUN_FAILURE_CLUSTER : summarizes
  CASE_RESULT ||--o{ METRIC_RESULT : scores
  CASE_RESULT }o--|| DATASET_CASE : for
  OPTIMIZATION_JOB ||--o{ OPTIMIZATION_ITERATION : loops
  OPTIMIZATION_ITERATION ||--o{ CANDIDATE : proposes
  CANDIDATE |o--o| PROMPT_VERSION : becomes
  CANDIDATE |o--o| EVALUATION_RUN : "evaluated by"
  BUDGET ||--o{ BUDGET_LEDGER : records
  BUDGET |o--o{ BUDGET : "parent of"
  EVALUATION_RUN ||--|| BUDGET : "limited by"
  OPTIMIZATION_JOB ||--|| BUDGET : "limited by"
  CASE_RESULT }o--o| BLOB : "rendered input, output"
```

Supporting tables not shown: `job` (work queue), `app_user`, `audit_event`, `judge_feedback` (reserved), and the LangGraph checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, managed by `langgraph-checkpoint-postgres`).

---

## DB-03 Experiments and prompt versions

**Satisfies:** [EXP-01, EXP-02, EXP-03](../requirements-and-design.md#51-projects-and-experiments-exp) · [PRM-01, PRM-04, PRM-05, PRM-06](../requirements-and-design.md#52-prompt-authoring-and-versioning-prm) · [CMP-06](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [PRV-07, PRV-09](../requirements-and-design.md#59-model-providers-prv)

```mermaid
erDiagram
  PROJECT ||--o{ EXPERIMENT : groups
  EXPERIMENT ||--o{ PROMPT_VERSION : versions
  PROMPT_VERSION |o--o{ PROMPT_VERSION : "parent of"
  EXPERIMENT |o--o| PROMPT_VERSION : "current version"
  EXPERIMENT ||--o{ VERSION_ACCEPTANCE : history
  VERSION_ACCEPTANCE }o--|| PROMPT_VERSION : accepts
  PROJECT {
    uuid id PK
    text name "unique among active projects"
    text description
    uuid created_by FK
    timestamptz created_at
    timestamptz archived_at "null means active"
  }
  EXPERIMENT {
    uuid id PK
    uuid project_id FK
    text name
    text description
    text status "active, archived"
    text draft_system_text "mutable working copy"
    text draft_user_template "mutable working copy"
    int draft_revision "optimistic lock, If-Match"
    uuid current_version_id FK "composite FK keeps same experiment"
    text production_model_key "catalog key of the deployment model, PRV-07"
    bool is_sensitive "restricts models to enterprise or local, PRV-09"
    uuid default_generation_config_id FK
    uuid default_evaluation_config_id FK
    uuid created_by FK
    timestamptz created_at
    timestamptz archived_at
  }
  PROMPT_VERSION {
    uuid id PK
    uuid experiment_id FK
    text system_text "immutable, byte exact"
    text user_template "immutable, byte exact"
    text content_hash "sha256, unique per experiment"
    jsonb variables "sorted names used in both layers"
    uuid parent_id FK "lineage"
    text source "user, optimizer, import"
    text target_layers "system, user, both, none"
    text rationale
    uuid created_by FK
    timestamptz created_at
  }
  VERSION_ACCEPTANCE {
    uuid id PK
    uuid experiment_id FK
    uuid prompt_version_id FK
    uuid previous_version_id FK
    uuid accepted_by FK
    text note
    timestamptz accepted_at
  }
```

Notes

- `UNIQUE (experiment_id, content_hash)` deduplicates snapshots (PRM-04). When a draft is snapshotted and its content equals an existing version, that version is reused, along with its original lineage.
- `UNIQUE (id, experiment_id)` on `prompt_version` lets a **composite foreign key** `experiment(current_version_id, id) → prompt_version(id, experiment_id)` guarantee that the current version belongs to the same experiment.
- `experiment.current_version_id` changes only through the `AcceptVersion` use case, which also inserts into `version_acceptance` in the same transaction (CMP-06). The acceptance table is the audit history. The pointer is a read convenience.
- `source = 'optimizer'` versions are created only for candidates that **pass the guards** ([DB-07](#db-07-optimization)). Rejected proposals keep their text on `candidate`, so the version list isn't cluttered.

---

## DB-04 Datasets

**Satisfies:** [DS-01 to DS-09, DS-11](../requirements-and-design.md#53-datasets-and-files-ds) · [RUN-08](../requirements-and-design.md#54-execution-run)

```mermaid
erDiagram
  DATASET_VERSION ||--o{ DATASET_CASE : contains
  DATASET_CASE ||--o{ CASE_FILE : attaches
  DATASET_VERSION ||--o{ SPLIT_SCHEME : "split by"
  SPLIT_SCHEME ||--o{ CASE_SPLIT : assigns
  CASE_SPLIT }o--|| DATASET_CASE : for
  DATASET_VERSION {
    uuid id PK
    uuid experiment_id FK
    text label "user-facing name"
    text source_type "mounted_dir, bundle"
    text root_ref "dataset root id or bundle id"
    text csv_rel_path
    uuid csv_blob_id FK "frozen copy of CSV bytes"
    text content_hash "sha256 of CSV + sorted file hashes, set when valid"
    int row_count
    text status "uploaded, validating, valid, invalid"
    jsonb validation_report "issues with row, column, code, hint"
    jsonb format_summary "share of JSON expected outputs, var names"
    uuid created_by FK
    timestamptz created_at
    timestamptz validated_at
  }
  DATASET_CASE {
    uuid id PK "uuid5 of dataset_version_id and row_number"
    uuid dataset_version_id FK
    int row_number "1-based, excluding header"
    jsonb variables "parsed variables_json"
    text expected_output "raw, byte exact"
    text expected_format "json, text"
    jsonb expected_json "parsed when format is json"
    jsonb tags "reserved for DS-11"
  }
  CASE_FILE {
    uuid id PK
    uuid case_id FK
    int ordinal "order from file_paths_json"
    text rel_path
    text mime_type "sniffed"
    bigint size_bytes
    text sha256 "verified again at execution"
    int page_count "PDF only, for token estimate"
  }
  SPLIT_SCHEME {
    uuid id PK
    uuid dataset_version_id FK
    text seed
    int holdout_pct "0 to 50"
    int optimization_count
    int holdout_count
    timestamptz created_at
  }
  CASE_SPLIT {
    uuid split_scheme_id PK
    uuid case_id PK
    text partition "optimization, holdout"
  }
```

Notes

- A dataset version is **mutable only while `status IN ('uploaded','validating')`**. Once it is `valid` or `invalid`, a trigger freezes its content columns and its cases and files. A corrected CSV becomes a new dataset version (DS-07).
- `csv_blob_id` keeps a copy of the CSV as it was validated, so later edits on the mount can't change the version.
- Files aren't copied in v1 (they can be large). Their `sha256` is checked again before each model call ([LLD-05](03-low-level-design.md#lld-05-file-storage)).
- `CASE_SPLIT` is materialized even though the split could be computed. Computing it would make "show holdout cases" queries and `JOIN`s awkward. The table is fully determined by `(seed, holdout_pct)`.

---

## DB-05 Configurations and comparison contexts

**Satisfies:** [RUN-05, RUN-06](../requirements-and-design.md#54-execution-run) · [EVL-03, EVL-06, EVL-07](../requirements-and-design.md#55-evaluation-evl) · [CMP-03](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [OPT-08](../requirements-and-design.md#56-optimization-opt) · [PRV-04, PRV-05, PRV-12](../requirements-and-design.md#59-model-providers-prv)

```mermaid
erDiagram
  GENERATION_CONFIG ||--o{ COMPARISON_CONTEXT : "used by"
  EVALUATION_CONFIG ||--o{ COMPARISON_CONTEXT : "used by"
  DATASET_VERSION ||--o{ COMPARISON_CONTEXT : "used by"
  SPLIT_SCHEME |o--o{ COMPARISON_CONTEXT : "used by"
  GENERATION_CONFIG {
    uuid id PK
    uuid experiment_id FK
    text model_key "model catalog key, e.g. vertex-gemini-pro or local-qwen-7b"
    text provider "vertex, openai_compatible, replay"
    text model_name "provider model id or local tag"
    text model_pin "version id or local digest, PRV-12"
    jsonb model_snapshot "catalog entry at creation: capabilities, context window, price, data policy"
    jsonb params "temperature, top_p, max_output_tokens, response_mime_type, response_schema, seed"
    text content_hash "sha256 canonical JSON, unique per experiment"
    timestamptz created_at
  }
  EVALUATION_CONFIG {
    uuid id PK
    uuid experiment_id FK
    int version "1, 2, 3 per experiment"
    jsonb spec "evaluators, json_rules, rubric, pass_criteria"
    text judge_model_key "catalog key, nullable if no judge"
    jsonb judge_model_snapshot "catalog entry incl. pin"
    text content_hash "sha256 canonical spec"
    uuid created_by FK
    timestamptz created_at
  }
  COMPARISON_CONTEXT {
    uuid id PK
    text context_hash "unique, sha256"
    uuid dataset_version_id FK
    uuid split_scheme_id FK "null when partition is all"
    text partition "all, optimization, holdout"
    uuid generation_config_id FK
    uuid evaluation_config_id FK
    int repeats "1 to 5"
    jsonb components "denormalized hashes for mismatch listing"
    timestamptz created_at
  }
```

Notes

- All three tables are **insert-only**. "Editing" a rubric creates `evaluation_config.version = n+1` (EVL-06).
- **Models come from the catalog** (`config/models.yaml`, [LLD-23](03-low-level-design.md#lld-23-model-catalog-and-provider-routing)), which isn't stored in the database. The catalog entry is **snapshotted** into `model_snapshot` / `judge_model_snapshot` when the config is created. Later catalog edits therefore can't change history, and the pin (Vertex version ID or Ollama digest) is part of `content_hash`, so it is part of the comparison context (PRV-12).
- `comparison_context` is created with get-or-create keyed on `context_hash` ([LLD-18](03-low-level-design.md#lld-18-context-hashing)).
- `components` stores the hashes that went into the context, for example `{"dataset": "...", "generation": "...", "evaluation": "...", "split": "...", "partition": "holdout", "repeats": 1}`. Mismatch reports can then be produced without loading every config (CMP-03).

---

## DB-06 Runs and results

**Satisfies:** [RUN-01 to RUN-08](../requirements-and-design.md#54-execution-run) · [EVL-07, EVL-08, EVL-10, EVL-11](../requirements-and-design.md#55-evaluation-evl) · [RES-01 to RES-03, RES-05](../requirements-and-design.md#58-results-and-export-res)

```mermaid
erDiagram
  EVALUATION_RUN ||--o{ CASE_TASK : schedules
  EVALUATION_RUN ||--o{ CASE_RESULT : produces
  EVALUATION_RUN ||--o{ RUN_FAILURE_CLUSTER : summarizes
  EVALUATION_RUN |o--o{ EVALUATION_RUN : "outputs reused by rescore"
  CASE_RESULT ||--o{ METRIC_RESULT : has
  METRIC_RESULT ||--o{ JUDGE_FEEDBACK : "reviewed by"
  EVALUATION_RUN {
    uuid id PK
    uuid experiment_id FK
    uuid prompt_version_id FK
    uuid comparison_context_id FK
    text purpose "user, candidate, holdout, rescore"
    uuid optimization_job_id FK "null unless candidate or holdout"
    uuid candidate_id FK
    uuid output_source_run_id FK "rescore only, outputs reused"
    uuid budget_id FK
    int priority
    text status "queued, running, cancelling, cancelled, completed, limit_reached, failed"
    text stop_reason "limit_calls, limit_tokens, limit_cost, limit_time, user_cancel, error"
    text status_detail
    timestamptz cancel_requested_at
    jsonb config_snapshot "full resolved prompt, configs, limits"
    int cases_total "cases x repeats"
    int cases_done
    int cases_error
    int cases_skipped
    int passed_count
    jsonb aggregates "read model, pass rate, metric means, latency percentiles"
    bigint usage_calls
    bigint usage_input_tokens
    bigint usage_output_tokens
    numeric usage_cost_usd "estimated"
    text idempotency_key "unique per creator"
    uuid created_by FK
    timestamptz created_at
    timestamptz started_at
    timestamptz finished_at
  }
  CASE_RESULT {
    uuid id PK
    uuid run_id FK
    uuid case_id FK
    int sample_index "0 to repeats-1"
    uuid rendered_input_blob_id FK "retention class: content"
    uuid output_blob_id FK "retention class: content"
    text verdict "pass, fail, error"
    text finish_reason "STOP, MAX_TOKENS, SAFETY ..."
    text model_version "reported by provider or local server"
    int input_tokens
    int output_tokens
    numeric cost_usd
    int latency_ms
    int attempts
    jsonb error "class, message, retryable"
    timestamptz created_at
  }
  METRIC_RESULT {
    uuid id PK
    uuid case_result_id FK
    text evaluator "json, exact, regex, rubric, jev, vertex_eval"
    text evaluator_version
    text metric "e.g. json.field_match_ratio"
    double value
    bool passed "null when not a threshold metric"
    bool is_judgment "true for model-based metrics"
    text explanation
    jsonb details "e.g. field diffs by JSON path"
  }
  RUN_FAILURE_CLUSTER {
    uuid id PK
    uuid run_id FK
    text key "e.g. json.missing:/customer/id"
    text label
    text source "deterministic, judge, jev"
    int case_count
    jsonb case_ids
  }
  JUDGE_FEEDBACK {
    uuid id PK
    uuid metric_result_id FK
    uuid user_id FK
    bool agrees
    text comment
    timestamptz created_at
  }
  CASE_TASK {
    uuid id PK
    uuid run_id FK
    uuid case_id FK
    int sample_index
    text status "see DB-08"
  }
```

Notes

- `UNIQUE (run_id, case_id, sample_index)` on `case_result` is the **idempotency key** for case work ([PAT-14](04-design-patterns.md#pat-14-idempotent-consumer-with-retry-and-backoff)).
- `aggregates`, the counters, and the usage columns form a **read model** maintained by the worker ([PAT-16](04-design-patterns.md#pat-16-cqrs-lite-read-models)). The counters change in the same transaction as each case result. `aggregates` is recomputed in `finalize_run` and, for progress, every N completions.
- **Rescore** (EVL-10) creates a new run with `purpose='rescore'`, a new comparison context (only the evaluation config differs), and `output_source_run_id`. Its `case_result` rows point to the **same output blobs**, and new `metric_result` rows are written. No generation calls are made.
- `is_judgment` makes it easy to label model-based scores in the UI and to filter them out of analyses (EVL-08).
- `JUDGE_FEEDBACK` is reserved for EVL-11 (could-have). The table exists, but no UI is built for it in v1.

---

## DB-07 Optimization

**Satisfies:** [OPT-01 to OPT-14](../requirements-and-design.md#56-optimization-opt) · [CMP-05, CMP-07](../requirements-and-design.md#57-comparison-and-acceptance-cmp)

```mermaid
erDiagram
  OPTIMIZATION_JOB ||--o{ OPTIMIZATION_ITERATION : has
  OPTIMIZATION_ITERATION ||--o{ CANDIDATE : proposes
  OPTIMIZATION_JOB }o--|| PROMPT_VERSION : "starts from"
  OPTIMIZATION_JOB }o--|| EVALUATION_RUN : "start run"
  CANDIDATE |o--o| PROMPT_VERSION : "becomes if guards pass"
  CANDIDATE |o--o| EVALUATION_RUN : "optimization split run"
  CANDIDATE |o--o| EVALUATION_RUN : "holdout run"
  OPTIMIZATION_JOB {
    uuid id PK
    uuid experiment_id FK
    uuid start_version_id FK
    uuid start_run_id FK "completed run in the chosen context"
    uuid comparison_context_id FK "optimization partition"
    uuid holdout_context_id FK "null when no holdout"
    text target "system, user, both"
    text constraints "user free text"
    jsonb limits "iterations, candidates_per_iteration, patience, top_n_holdout"
    jsonb optimizer_config "model_key, catalog snapshot incl. pin, temperature, meta-prompt version"
    uuid budget_id FK
    text status "same state machine as runs"
    text phase "analyzing, generating, evaluating, holdout, finalizing"
    text stop_reason "max_iterations, patience, all_pass, limit_*, user_cancel, error"
    timestamptz cancel_requested_at
    text workflow_thread_id "LangGraph thread id"
    uuid best_candidate_id FK
    text idempotency_key
    uuid created_by FK
    timestamptz created_at
    timestamptz started_at
    timestamptz finished_at
  }
  OPTIMIZATION_ITERATION {
    uuid id PK
    uuid job_id FK
    int iteration_index "0-based"
    uuid parent_version_id FK
    uuid parent_run_id FK
    jsonb failure_analysis "clusters, sampled case ids"
    text status "running, completed, cancelled, failed"
    uuid best_candidate_id FK
    bool improved "beat parent beyond noise threshold"
    timestamptz started_at
    timestamptz finished_at
  }
  CANDIDATE {
    uuid id PK
    uuid iteration_id FK
    int ordinal
    text strategy "e.g. clarify_format, add_constraints"
    text rationale
    jsonb targeted_clusters
    jsonb changed_layers "system, user"
    text proposed_system_text
    text proposed_user_template
    jsonb variable_changes "added, removed, renamed"
    jsonb guard_results "per guard: passed, severity, detail"
    text status "proposed, rejected, evaluating, evaluated, incomplete, eval_failed"
    bool leakage_flag
    uuid prompt_version_id FK
    uuid evaluation_run_id FK
    uuid holdout_run_id FK
    int rank "within iteration"
    jsonb scores "snapshot of key metrics for tradeoff table"
    timestamptz created_at
  }
```

Notes

- Every proposal is stored, including rejected ones (OPT-12). `proposed_*` columns are immutable after insert.
- `incomplete` means the candidate's evaluation run ended in `limit_reached` or `cancelled`. These candidates are shown but **excluded from ranking**, because a partial run isn't comparable.
- `optimizer_config.prompt_version` records the version of the optimizer meta-prompt, so later optimizer improvements stay auditable (OPT-14).

---

## DB-08 Work queues

**Satisfies:** [RUN-02, RUN-03, RUN-04, RUN-09](../requirements-and-design.md#54-execution-run) · [NFR-04, NFR-07](../requirements-and-design.md#8-non-functional-requirements-nfr)

```mermaid
erDiagram
  JOB {
    uuid id PK
    text kind "validate_dataset, start_run, finalize_run, optimization_step, rescore_run, export, purge_retention"
    jsonb payload "ids only, never content"
    text dedupe_key "unique while not done, e.g. finalize_run:run_id"
    text status "queued, leased, done, failed, dead"
    int priority
    int attempts
    int max_attempts
    timestamptz run_after
    text lease_owner
    timestamptz lease_expires_at
    jsonb last_error
    timestamptz created_at
    timestamptz updated_at
  }
  CASE_TASK {
    uuid id PK
    uuid run_id FK
    uuid case_id FK
    int sample_index
    text status "pending, leased, retry_wait, done, error, skipped"
    int attempts "lease attempts, crash recovery"
    int max_attempts
    timestamptz next_attempt_at
    text lease_owner "worker id"
    timestamptz lease_expires_at
    jsonb last_error
    timestamptz updated_at
  }
```

**Claim query (case tasks).** This lets competing consumers claim work without blocking each other ([PAT-10](04-design-patterns.md#pat-10-competing-consumers-on-a-transactional-queue)):

```sql
WITH picked AS (
  SELECT t.id
  FROM case_task t
  JOIN evaluation_run r ON r.id = t.run_id
  WHERE t.status IN ('pending', 'retry_wait')
    AND t.next_attempt_at <= now()
    AND r.status = 'running'
    AND r.cancel_requested_at IS NULL
    AND r.stop_reason IS NULL
  ORDER BY r.priority DESC, t.next_attempt_at, t.id
  LIMIT :n
  FOR UPDATE OF t SKIP LOCKED
)
UPDATE case_task t
SET status           = 'leased',
    lease_owner      = :worker_id,
    lease_expires_at = now() + make_interval(secs => :lease_seconds),
    attempts         = t.attempts + 1,
    updated_at       = now()
FROM picked
WHERE t.id = picked.id
RETURNING t.*;
```

**Reaper** (a periodic job, run by the worker that holds a `pg_try_advisory_lock`): tasks with `status='leased' AND lease_expires_at < now()` go back to `pending`, or to `error` if `attempts >= max_attempts`. Orphaned budget reservations are released at the same time ([DB-09](#db-09-budgets)).

`job` uses the same claim pattern. `dedupe_key` has a partial unique index `WHERE status IN ('queued','leased')`, so "enqueue finalize once" is a plain `INSERT ... ON CONFLICT DO NOTHING`.

---

## DB-09 Budgets

**Satisfies:** [NFR-01, NFR-02, NFR-03](../requirements-and-design.md#8-non-functional-requirements-nfr) · [OPT-10](../requirements-and-design.md#56-optimization-opt)

```mermaid
erDiagram
  BUDGET |o--o{ BUDGET : "parent of"
  BUDGET ||--o{ BUDGET_LEDGER : entries
  BUDGET {
    uuid id PK
    uuid parent_budget_id FK "child run budget points to job budget"
    text owner_type "evaluation_run, optimization_job"
    uuid owner_id
    bigint max_calls "NOT NULL, greater than 0"
    bigint max_tokens "NOT NULL, greater than 0"
    numeric max_cost_usd "NOT NULL, greater than 0"
    timestamptz deadline_at "NOT NULL"
    bigint used_calls
    bigint used_tokens
    numeric used_cost_usd
    bigint reserved_calls
    bigint reserved_tokens
    numeric reserved_cost_usd
    text exhausted_reason
    timestamptz created_at
  }
  BUDGET_LEDGER {
    uuid id PK
    uuid budget_id FK
    uuid reservation_id "groups reserve, settle, release"
    text entry_type "reserve, settle, release"
    text call_kind "generation, judge, optimizer, jev, vertex_eval"
    bigint calls
    bigint tokens
    numeric cost_usd
    text ref_type "case_task, candidate, iteration"
    uuid ref_id
    text holder "worker id, for orphan reconciliation"
    timestamptz created_at
  }
```

**Reservation transaction** (sketch, [LLD-10](03-low-level-design.md#lld-10-budget-guard)). Rows are locked in a fixed order (by `id`) so the parent and child budgets can't deadlock:

```sql
BEGIN;
SELECT * FROM budget WHERE id = ANY(:chain) ORDER BY id FOR UPDATE;
-- application checks, for every row in the chain:
--   used + reserved + request <= max  (calls, tokens, cost)  AND  now() < deadline_at
--   AND exhausted_reason IS NULL
-- if any check fails: set exhausted_reason on the failing row, COMMIT, raise BudgetExhausted
UPDATE budget SET reserved_calls = reserved_calls + :calls,
                  reserved_tokens = reserved_tokens + :tokens,
                  reserved_cost_usd = reserved_cost_usd + :cost
WHERE id = ANY(:chain);
INSERT INTO budget_ledger (...) VALUES (... 'reserve' ...);   -- one row per budget in chain
COMMIT;
```

The settle step moves the amount from `reserved_*` to `used_*` using the **actual** usage, which never exceeds the reservation for tokens because `max_output_tokens` is enforced. It writes `settle` ledger rows. If a reservation's holder died, the reaper releases it.

*Contention note:* all candidate runs in a job lock the job's budget row once per call. At v1 scale (tens of concurrent calls) this is negligible. If it ever matters, the job budget can hand each child run a pre-allocated slice instead.

---

## DB-10 Blobs and retention

**Satisfies:** [SEC-05](../requirements-and-design.md#9-security-and-data-handling) · [RUN-04](../requirements-and-design.md#54-execution-run) · [RES-03](../requirements-and-design.md#58-results-and-export-res) · [EVL-10](../requirements-and-design.md#55-evaluation-evl)

```mermaid
erDiagram
  BLOB {
    uuid id PK
    text sha256 "dedup key while not purged"
    bigint size_bytes
    text content_type
    bytea content "null after purge"
    text storage_uri "used instead of content for large blobs, GCS later"
    text retention_class "content, config, export"
    timestamptz expires_at
    timestamptz purged_at
    timestamptz created_at
  }
```

- Large text, such as rendered inputs, outputs, frozen CSVs, and exports, lives in `blob` so the retention policy can remove it **without touching scores or metadata**.
- `retention_class='content'` blobs get `expires_at = created_at + retention_days`, which defaults to 90 ([Q12](../requirements-and-design.md#12-open-decisions-with-proposed-defaults)). The daily `purge_retention` job sets `content = NULL, purged_at = now()`. After that the UI shows "content purged by retention policy".
- Blobs are deduplicated by `sha256`, which also lets rescore runs share outputs.
- A per-experiment **hard delete** cascades through runs to blobs, using an admin use case recorded in `audit_event`.

---

## DB-11 Users and audit

**Satisfies:** [SEC-02](../requirements-and-design.md#9-security-and-data-handling) · [CMP-06](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [PRM-05](../requirements-and-design.md#52-prompt-authoring-and-versioning-prm)

```mermaid
erDiagram
  APP_USER ||--o{ AUDIT_EVENT : performs
  APP_USER {
    uuid id PK
    text subject "unique, from SSO proxy"
    text email
    text display_name
    timestamptz first_seen_at
    timestamptz last_seen_at
  }
  AUDIT_EVENT {
    uuid id PK
    uuid actor_id FK
    text action "version.accepted, run.started, run.cancelled, job.started, experiment.deleted ..."
    text entity_type
    uuid entity_id
    jsonb data "ids and settings only, no content"
    timestamptz created_at
  }
```

Users are created on first sight, when the proxy identity is first seen. v1 has no passwords and no roles.

---

## DB-12 Integrity rules

**Satisfies:** [PRM-04](../requirements-and-design.md#52-prompt-authoring-and-versioning-prm) · [DS-07](../requirements-and-design.md#53-datasets-and-files-ds) · [RUN-05](../requirements-and-design.md#54-execution-run) · [OPT-08](../requirements-and-design.md#56-optimization-opt) · [NFR-05](../requirements-and-design.md#8-non-functional-requirements-nfr)

| Rule | Mechanism |
|---|---|
| Snapshots are immutable | `BEFORE UPDATE` trigger `forbid_content_update()` on `prompt_version`, `generation_config`, `evaluation_config`, `comparison_context`, `case_result`, and `metric_result`. Same trigger on `dataset_case`, `case_file`, and `dataset_version` content columns once status is `valid` or `invalid`. |
| Current version belongs to its experiment | Composite FK ([DB-03](#db-03-experiments-and-prompt-versions)) |
| Valid status transitions | Guarded updates: `UPDATE evaluation_run SET status=:to WHERE id=:id AND status = ANY(:allowed_from)`. Zero affected rows raises `IllegalTransition`. The allowed table lives in the domain ([LLD-12](03-low-level-design.md#lld-12-evaluation-run-lifecycle)). |
| No unlimited budgets | `NOT NULL` and `CHECK (max_* > 0)`, `deadline_at NOT NULL` |
| A run's version and context belong to one experiment | Composite FK `(prompt_version_id, experiment_id)` and a check in the use case for the context's dataset and configs |
| One result per case sample | `UNIQUE (run_id, case_id, sample_index)` on `case_result` and `case_task` |
| One finalizer | Partial unique index on `job(dedupe_key) WHERE status IN ('queued','leased')` |
| Only valid datasets can run | Use-case check plus `CHECK` via a trigger on `comparison_context` insert, which requires `dataset_version.status='valid'` |
| Repeats range | `CHECK (repeats BETWEEN 1 AND 5)`. The upper bound comes from configuration, and the DB guards the absolute maximum. |

---

## DB-13 Indexes and key queries

**Satisfies:** [RES-01, RES-02](../requirements-and-design.md#58-results-and-export-res) · [RUN-07](../requirements-and-design.md#54-execution-run) · [CMP-02](../requirements-and-design.md#57-comparison-and-acceptance-cmp) · [NFR-08](../requirements-and-design.md#8-non-functional-requirements-nfr)

| Index | Serves |
|---|---|
| `case_task (next_attempt_at) WHERE status IN ('pending','retry_wait')` | Claim |
| `case_task (lease_expires_at) WHERE status = 'leased'` | Reaper |
| `job (priority DESC, run_after) WHERE status = 'queued'` | Job claim |
| `evaluation_run (prompt_version_id, comparison_context_id) WHERE status = 'completed'` | Run reuse (RUN-07) |
| `evaluation_run (experiment_id, created_at DESC)` | Experiment timeline |
| `evaluation_run (optimization_job_id)` | Job → child runs |
| `case_result (run_id, verdict)` · `case_result (run_id, case_id)` | Results table filters, comparison join |
| `metric_result (case_result_id)` · `metric_result (metric, value)` | Case detail, metric-range filter |
| `prompt_version (experiment_id, created_at DESC)` · `UNIQUE (experiment_id, content_hash)` | Version list, dedup |
| `UNIQUE dataset_case (dataset_version_id, row_number)` | Case lookup |
| `blob (expires_at) WHERE purged_at IS NULL` | Retention purge |
| `audit_event (entity_type, entity_id, created_at)` | Audit view |

**Per-case comparison of two runs** (CMP-02), the heart of the compare view:

```sql
SELECT c.row_number,
       a.case_id,
       avg((a.verdict = 'pass')::int) AS pass_a,
       avg((b.verdict = 'pass')::int) AS pass_b,
       avg(a.latency_ms) AS latency_a,
       avg(b.latency_ms) AS latency_b
FROM case_result a
JOIN case_result b ON b.case_id = a.case_id AND b.run_id = :run_b
JOIN dataset_case c ON c.id = a.case_id
WHERE a.run_id = :run_a
GROUP BY c.row_number, a.case_id;
-- classified into improvement, regression, unstable, unchanged by ComparisonService (LLD-17)
```

---

## DB-14 Migrations and sizing

**Satisfies:** [NFR-05, NFR-07](../requirements-and-design.md#8-non-functional-requirements-nfr)

- **Migrations:** Alembic, one linear history, run by the `migrate` service. Schema changes follow **expand, migrate, contract** so that old and new workers can run side by side during a rollout.
- **jsonb specs** carry `schema_version`. Pydantic upcasters read old versions, so historical runs stay readable after spec changes.
- **Sizing (hard maximums from [Q9](../requirements-and-design.md#12-open-decisions-with-proposed-defaults)):**

| Quantity | Typical job | Worst case at hard max |
|---|---|---|
| Cases × repeats per run | 500 × 1 | 2,000 × 5 = 10,000 |
| Runs per job | 1 start + 3 × 3 candidates + 3 holdout = 13 | 1 + 10 × 5 + 3 = 54 |
| `case_result` rows per job | ~5,000 | ~540,000 |
| `metric_result` rows (~6 per result) | ~30,000 | ~3.2 M |

  This is comfortably within a single Postgres instance. At hard-max scale, partitioning `metric_result` by `run_id` hash is the first lever. It isn't needed in v1.
