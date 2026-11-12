# Agentic Prompt Optimizer — Requirements & High-Level Design

| | |
|---|---|
| **Status** | Draft v2.1 (for iteration) |
| **Date** | 2026-11-11 (v2) · 2026-11-12 (v2.1: model providers and free/local models, Q3 decided) |
| **Supersedes** | `agentic-prompt-optimizer-implementation-plan.md` (v1) |
| **Scope of this doc** | Product requirements and high-level design. Detailed design (schemas, prompts, UI specs) comes later. |
| **Design docs** | [design/](design/README.md): HLD, data model, LLD (UML), design patterns, and the [traceability matrix](design/README.md#traceability-matrix) |

### What changed from v1

1. **Added a glossary and a clear object model** (Experiment → Run Context → Evaluation Run / Optimization Job → Candidate). v1 used "experiment", "run", and "status" loosely (e.g. FR-004 mixed experiment and run status).
2. **Added overfitting controls**: an optional holdout split the optimizer never sees, and a check that stops expected outputs from leaking into prompts. v1 had nothing to stop the optimizer from overfitting the golden set.
3. **Added handling for non-determinism**: optional repeated samples per case, and a noise threshold before a change counts as a regression or improvement.
4. **Defined a per-case verdict (pass/fail)** next to metric scores, so "regressions" and "improvements" mean something concrete.
5. **Specified the optimization loop**: steps, selection rule, stop conditions, guards, and what the optimizer is allowed to see.
6. **Introduced the "comparison context"**, a hash of everything that must match before two results can be compared. It turns FR-027/050/052 into one mechanism you can enforce.
7. **Requirements get area prefixes and MoSCoW priority** so they can be traced and cut.
8. **The HLD is separate from the requirements**: components, key flows, state machines, data model, and design decisions with alternatives (ADR-lite).
9. **Added a risk register and an open-decisions table with proposed defaults**, so kickoff can confirm or change each one quickly.
10. **Implementation detail moves to phase notes**: v1 put LangGraph, FastAPI, and similar in requirements. These are now design decisions that can be revisited.

### What changed in v2.1

11. **Model providers ([§5.9](#59-model-providers-prv)).** Vertex AI is still the primary provider. A provider-neutral interface and one **OpenAI-compatible adapter** now let the tool run on **free or local models** (Ollama, vLLM, llama.cpp, LM Studio) or on free hosted tiers. The target, judge, and optimizer models are chosen separately. New risks, open decisions (Q15–Q17), SEC-07, and a [local setup guide](guides/local-free-models.md) cover this.
12. **Q3 decided:** files go at the end of the prompt.

---

## 1. Overview

### 1.1 Problem

Prompt changes are usually tested by hand on a few examples. That hides regressions, makes improvements anecdotal, and leaves no audit trail. We want a tool that measures a prompt against a golden dataset, proposes revisions, and shows the evidence for each one. The human makes the final decision.

### 1.2 Goals

- **G1:** Measure a prompt's quality against a golden dataset, with transparent and inspectable per-case evidence.
- **G2:** Generate prompt revisions that are bounded and explained, and evaluate them under identical conditions.
- **G3:** Make tradeoffs visible (quality, regressions, latency, cost) and make version history and diffs easy to review.
- **G4:** Keep a human in control: no silent replacement, no unbounded spend, no automatic continuation.

### 1.3 Non-goals (v1)

- Per-row or per-group prompt variants.
- Provider-specific adapters beyond **Vertex AI** and **OpenAI-compatible endpoints** (§5.9). For example, there are no native Anthropic or Azure adapters in v1. Those endpoints can still be used through an OpenAI-compatible gateway.
- Hosting or serving models from inside the application. Local models run in a separate model server, such as Ollama or vLLM.
- Deploying accepted prompts to production automatically.
- Unbounded or fully autonomous optimization.
- Fine-tuning or changing model weights.
- Multi-turn or tool-calling conversations as evaluation cases (each case is a single request).

### 1.4 Success measures (internal pilot)

- A first-time user can go from CSV to baseline results without help in **≤ 15 minutes**.
- A reviewer can trace **100%** of a candidate's claimed improvement to per-case evidence.
- **Zero** runs go over their configured budget by more than the in-flight call allowance.
- At least one pilot team adopts an optimizer-proposed prompt that holds up on the holdout set.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **Project** | Grouping and ownership boundary for experiments (a team or use case). |
| **Experiment** | One prompt-improvement effort. Holds the prompt versions, dataset versions, configs, and runs. |
| **Prompt layer** | Either **system instructions** or the **user-prompt template**. |
| **Draft** | The experiment's editable working copy of both layers. Never used directly by a run. |
| **Prompt version** | An immutable snapshot of both layers, with lineage (parent, source, rationale). |
| **Current version** | The version the experiment marks as accepted. Changes only on explicit user acceptance. |
| **Dataset version** | An immutable, content-hashed snapshot of the CSV plus the referenced files. |
| **Case** | One CSV row: files, variables, expected output. Has a stable internal ID. |
| **Split** | A partition of cases: **optimization** (visible to the optimizer) and **holdout** (never visible to the optimizer). |
| **Generation config** | A model catalog entry (provider plus pinned model version) and generation settings (temperature, max tokens, response format, etc.). |
| **Model catalog** | Admin-maintained list of usable models. Each entry has a provider, a pinned model, capabilities, price (which may be 0), and a data-policy label. |
| **Model roles** | **Target** (produces task outputs), **judge** (scores outputs), **optimizer** (proposes prompts). Each role is configured separately. |
| **Production model** | The model the prompt will be deployed on. Optimizing against a different target model is allowed but flagged. |
| **Evaluation config** | A versioned set of evaluators, rules, rubric, judge model, and pass criteria. |
| **Comparison context** | A hash of (dataset version, split, generation config, evaluation config, repeats). Two results are directly comparable only if their contexts match. |
| **Evaluation run** | One prompt version evaluated on all cases of a split under one comparison context. |
| **Optimization job** | A bounded loop of iterations that produces and evaluates candidates from a starting version. |
| **Candidate** | A prompt version produced by the optimizer inside a job. |
| **Case verdict** | Pass/fail per case, derived from the evaluation config's pass criteria. |
| **Budget** | Hard limits on calls, tokens, estimated cost, wall-clock time, iterations, and candidates. |

---

## 3. Users and primary workflow

**Primary user:** an internal engineer, PM, or domain expert who owns an LLM-backed task and has, or can build, a golden dataset.

**Secondary user:** a reviewer who inspects evidence before a prompt is adopted.

```mermaid
flowchart LR
  A[Create experiment] --> B[Author draft<br/>system + user template]
  B --> C[Upload CSV + files<br/>validate & preview]
  C --> D[Configure model,<br/>evaluation, split]
  D --> E[Run baseline]
  E --> F[Review results<br/>fix evaluator / data]
  F -->|iterate manually| B
  F --> G[Start optimization job<br/>choose target + budget]
  G --> H[Compare candidates<br/>diffs + per-case deltas]
  H --> I[Confirm on holdout]
  I --> J{Accept?}
  J -->|yes| K[Set as current version<br/>export]
  J -->|no / continue| G
```

Note: the step after the baseline, "review results and fix the evaluator or data", matters. An optimizer that runs against a broken evaluator optimizes for the wrong thing.

---

## 4. Assumptions and constraints

- **A1:** Vertex AI is the primary provider, and deployments that use it have a project with quota. Deployments without Vertex access, or that want zero model spend, can use a local model server or a free OpenAI-compatible tier (§5.9). All credentials stay server-side.
- **A2:** v1 deploys with Docker Compose on an internal host. Dataset files come from a mounted directory.
- **A3:** Datasets are small to medium (tens to low thousands of rows). Exact limits are in §12.
- **A4:** Each case is one request/response with the target model, optionally with attached files.
- **A5:** Model-based judgments (LLM judge, Jev) are noisy. The design treats them as evidence, not ground truth.
- **A6:** Target-model outputs are non-deterministic even at temperature 0.

---

## 5. Functional requirements

Priority: **M** = must (v1), **S** = should (v1 if feasible), **C** = could (later).

Each requirement traces to design elements in the [traceability matrix](design/README.md#traceability-matrix).

### 5.1 Projects and experiments (EXP)

| ID | Pri | Requirement |
|---|---|---|
| EXP-01 | M | Create, view, rename, and archive projects and experiments. Archived items are read-only and hidden by default. |
| EXP-02 | M | An experiment holds: the draft, prompt versions, the current-version pointer, dataset versions, generation and evaluation configs, evaluation runs, and optimization jobs. |
| EXP-03 | M | Experiment lifecycle status is separate from run/job status. Experiment: `active`, `archived`. Runs/jobs: see §9.4. |
| EXP-04 | S | The experiment overview shows the current version, the latest baseline, active jobs, and a timeline of versions and runs. |

### 5.2 Prompt authoring and versioning (PRM)

| ID | Pri | Requirement |
|---|---|---|
| PRM-01 | M | One shared system-instructions field and one shared user-prompt template, both stored byte-exact (whitespace and line breaks preserved). |
| PRM-02 | M | Template variables use one documented syntax (proposed: `{{name}}`, with an escape for literal braces). Rendering is deterministic and strict: an unresolved variable is an error, never an empty string. |
| PRM-03 | M | Validation reports variables that are **missing** (used in the template, absent in a row) and **unused** (present in rows, not used in the template). |
| PRM-04 | M | Starting a run snapshots the draft into an immutable prompt version, or reuses an identical existing version (deduplicated by content hash). |
| PRM-05 | M | Each version has: ID, created_at, author/source (`user`, `optimizer`, `import`), parent version, optimization target, rationale, and content hash. |
| PRM-06 | M | Users can load any version back into the draft for manual editing, which creates a new lineage branch. |
| PRM-07 | S | Variables may also appear in system instructions (proposed: allowed, with the same rules). To be confirmed in §12. |

### 5.3 Datasets and files (DS)

| ID | Pri | Requirement |
|---|---|---|
| DS-01 | M | CSV contract has exactly three columns: `file_paths_json` (optional JSON array of relative paths), `variables_json` (optional JSON object), `expected_output` (required; text or JSON text). Unknown columns are a blocking error. |
| DS-02 | M | Each row is a case. The case ID is derived from the dataset version and row number. Users don't supply IDs. |
| DS-03 | M | Validation covers: encoding (UTF-8, with or without BOM), header contract, row limits, JSON syntax and types in the JSON columns, a non-empty expected output, variable resolution against the current template, and existence, readability, type, and size of each referenced file. |
| DS-04 | M | Each error names the **row, column, and a fix hint**. Blocking errors prevent runs. Warnings (e.g. unused variables) don't. |
| DS-05 | M | Allowed file types: PDF, PNG, JPEG, WEBP, TXT. The type is checked by content sniffing, not only by extension. |
| DS-06 | M | Paths resolve relative to the configured dataset root. Absolute paths, `..` traversal, and symlinks that escape the root are rejected. |
| DS-07 | M | A dataset version is immutable and content-hashed (CSV plus file bytes). If a referenced file changes on disk, the version can't be reused, and the user must create a new dataset version. |
| DS-08 | M | The preview shows parsed columns, the rendered user prompt for a sample row, attached files per case, and a summary of the output format (share of rows whose expected output parses as JSON). |
| DS-09 | S | **Splits:** the user can create a stable optimization/holdout split, assigned deterministically from the case ID. Proposed default: 70/30 when there are ≥ 30 cases, otherwise no holdout, with a warning. |
| DS-10 | C | Upload a zip bundle (CSV plus files) instead of using the mounted directory. Same relative-path contract. |
| DS-11 | C | Per-case tags, from an optional column, to slice results. *(Would extend the three-column contract; see §12.)* |

### 5.4 Execution (RUN)

| ID | Pri | Requirement |
|---|---|---|
| RUN-01 | M | An evaluation run executes the target model once per case (or *R* times when repeats are configured), using the version's system instructions, the rendered user prompt, the attached files, and the generation config. |
| RUN-02 | M | Runs are asynchronous. Starting one returns a run ID right away. Progress shows completed, failed, and total cases, plus accumulated usage and cost. |
| RUN-03 | M | Transient provider errors (rate limit, timeout, 5xx) are retried with backoff up to a configured limit. Cases that exhaust retries are marked `error` and are not counted as `fail`. |
| RUN-04 | M | Results persist case by case. Cancelling, failing, or hitting a limit never loses completed cases. |
| RUN-05 | M | Every run stores an immutable snapshot of its prompt version, dataset version, split, generation config, evaluation config, budget, and comparison-context hash. |
| RUN-06 | M | Model IDs are pinned to explicit versions. Floating aliases are rejected or resolved and recorded at run start. |
| RUN-07 | M | A run whose (prompt version, comparison context) already completed can be **reused** instead of re-executed, with the user's consent (saves cost). |
| RUN-08 | S | Optional repeats *R* (default 1, max 5). Per-case results show the mean, the spread, and verdict agreement. |
| RUN-09 | S | Resume after a worker restart without re-calling the model for cases that already completed. |

### 5.5 Evaluation (EVL)

| ID | Pri | Requirement |
|---|---|---|
| EVL-01 | M | Evaluators implement one interface: input (case, rendered inputs, output, config) → typed metric results (value, pass/fail where applicable, explanation, evaluator name and version). The UI is not coupled to specific evaluators. |
| EVL-02 | M | **JSON evaluator:** strict validity (raw output parses), lenient validity (after stripping markdown code fences), root type match, missing, extra, and mismatched fields by JSON path, a field-level match ratio, and an aggregate structured score. |
| EVL-03 | M | JSON normalization rules are explicit and visible. Defaults: key order ignored. Array order, string case and whitespace, and numeric tolerance are **not** normalized unless the user enables them. The user chooses an extra-fields policy (`penalize` / `ignore`) before the first run. |
| EVL-04 | S | JSON options: per-field weights, a list of ignored paths, and unordered-array paths. |
| EVL-05 | M | **Text evaluators (deterministic):** exact match, normalized match, required and forbidden phrases, regex, and length bounds. |
| EVL-06 | M | **Rubric evaluator (model-based):** the user reviews or edits criteria before a run. A pinned judge model, separate from the target model by default, scores each criterion with an explanation. The rubric is versioned with the evaluation config. |
| EVL-07 | M | **Pass criteria:** the evaluation config defines the case verdict (e.g. "JSON structured score = 1.0", or "rubric correctness ≥ 4 AND no forbidden phrases"). Aggregates report the pass rate and per-metric means. |
| EVL-08 | M | Model-based results are labelled as judgments in the UI, and their explanations are always inspectable next to the input, expected output, and generated output. |
| EVL-09 | S | Vertex Gen AI evaluation and Jev are pluggable adapters. Jev is used only for typed judgments (score, yes/no criterion, failure category), never for generating task output. |
| EVL-10 | S | **Re-score without re-generating:** apply a new evaluation config to existing outputs. This creates a new evaluation config version and new scores, and costs only judge calls. |
| EVL-11 | C | Judge calibration: users mark disagreements with the judge. The system reports judge–human agreement. |

### 5.6 Optimization (OPT)

| ID | Pri | Requirement |
|---|---|---|
| OPT-01 | M | An optimization job starts only on an explicit user action, from a version that has a completed evaluation run in the chosen comparison context. |
| OPT-02 | M | Target selection per job: `system`, `user`, or `both`. A locked layer stays byte-identical in every candidate (this is enforced, not just requested). |
| OPT-03 | M | The optimizer sees: the current layer(s), user constraints (free text), the evaluation criteria, and failure summaries from the **optimization split only**. It never sees holdout cases. |
| OPT-04 | M | Dataset content and model outputs go into the optimizer prompt as delimited, untrusted data. They can't change optimizer instructions. |
| OPT-05 | M | Each candidate comes with a rationale linked to the failure clusters or criteria it targets. For `both`, it records which layers changed. |
| OPT-06 | M | **Variable contract guard:** a candidate that drops a required variable, or adds a variable the dataset doesn't provide, is rejected before evaluation. Renames are reported. |
| OPT-07 | M | **Leakage guard:** a candidate that copies expected outputs verbatim, or nearly so (above a similarity threshold), is flagged and excluded from ranking by default. |
| OPT-08 | M | The optimizer never changes the dataset, generation config, or evaluation config. |
| OPT-09 | M | Every candidate is evaluated in the same comparison context as its starting version. |
| OPT-10 | M | Hard limits per job: iterations, candidates per iteration, total model calls and tokens, estimated cost, and wall-clock time. All have conservative defaults and hard maximums. None can be unlimited. |
| OPT-11 | M | Stop conditions: a limit is reached, the user cancels, all cases pass, or there is no improvement for *P* consecutive iterations (patience). The job never starts another job. |
| OPT-12 | M | All candidates and their results are kept, including rejected and unaccepted ones. |
| OPT-13 | S | After the loop, the top-*N* candidates (default 2) and the starting version are evaluated on the **holdout split**, and the results are shown side by side. |
| OPT-14 | S | The optimizer model and its settings are configurable separately from the target model and recorded on the job. |

### 5.7 Comparison and acceptance (CMP)

| ID | Pri | Requirement |
|---|---|---|
| CMP-01 | M | Select any two prompt versions and view Git-style line diffs, with **separate panes for system and user prompt**, intra-line highlighting, and a toggle that makes whitespace visible. |
| CMP-02 | M | Results comparison for two evaluation runs: aggregate deltas, per-case verdict transitions (pass→fail = regression, fail→pass = improvement), per-metric deltas, and latency and cost deltas. |
| CMP-03 | M | If the comparison contexts differ, the UI lists exactly which fields differ and labels the comparison **uncontrolled**. It shows no "improvement" or "regression" badges. |
| CMP-04 | S | With repeats, a case counts as a regression or improvement only when the change exceeds the configured noise threshold. Otherwise it's labelled "unstable". |
| CMP-05 | M | The candidate view for a job shows a tradeoff table (pass rate, regressions, mean metrics, latency, cost, prompt length), sortable, with no single forced "winner". |
| CMP-06 | M | Accepting a version sets it as the experiment's current version (recording who and when) and shows it in the timeline. Nothing else changes the current version. |
| CMP-07 | M | A new optimization job can start from any version, not only the current one. |

### 5.8 Results and export (RES)

| ID | Pri | Requirement |
|---|---|---|
| RES-01 | M | Run overview: pass rate, per-metric aggregates, error count, usage and cost, latency percentiles, and the config snapshot. |
| RES-02 | M | Per-case table, filterable by verdict, metric range, error state, and has-file, with a regression filter when comparing. |
| RES-03 | M | Case detail: variables, attached files (with preview), rendered system and user prompt, expected output, generated output (with a JSON diff view for JSON outputs), metric results with explanations, and errors and retries. |
| RES-04 | M | Export run results and prompt-version metadata as CSV or JSON, including the config snapshot. |
| RES-05 | S | Failure clusters: group failing cases by category (deterministic signals plus an optional judge or Jev categorization). This is shown to users and also feeds the optimizer. |

### 5.9 Model providers (PRV)

| ID | Pri | Requirement |
|---|---|---|
| PRV-01 | M | Every model call (target, judge, optimizer) goes through one provider-neutral interface. Generation and evaluation configs refer to a **model catalog entry**, never to a provider SDK directly. |
| PRV-02 | M | **Vertex AI adapter**, the primary provider. |
| PRV-03 | S | **OpenAI-compatible adapter** (Chat Completions API with a configurable `base_url`). It covers local servers (Ollama, vLLM, llama.cpp server, LM Studio) and hosted endpoints that speak the same API. |
| PRV-04 | M | **Model catalog** maintained by admins in deployment config. Each entry has: key, provider, model name, a **pinned version** (version ID, or local tag plus digest), endpoint, credential reference, **capabilities** (images, PDF, JSON-schema output, system role, seed), context window, max concurrency, price per 1M tokens (may be 0), **data policy** (`enterprise`, `local`, `external_free_tier`), and enabled flag. |
| PRV-05 | M | **Independent roles:** an experiment chooses its target model, and its evaluation config and optimization job choose the judge and optimizer models. Any enabled catalog entry with the needed capabilities can fill any role. |
| PRV-06 | M | **Capability check before a run:** if cases attach images or PDFs that the target model can't accept, or the evaluation needs JSON-schema output the judge can't produce, the run is blocked. The error lists the affected cases and the missing capability. |
| PRV-07 | S | **Production model:** the experiment records the model the prompt will be deployed on. If the target model is different, results, comparisons, and the accept dialog show a warning. |
| PRV-08 | M | **Zero-price models are still bounded:** call, token, and wall-clock limits apply as usual. For zero-price models the cost limit is reported as "n/a", but it is never the only guard. |
| PRV-09 | M | **Data-policy guard:** `external_free_tier` models are disabled by default. They need admin enablement, and the UI shows their data-policy label wherever a model is chosen. Experiments marked sensitive can use only `enterprise` or `local` models. |
| PRV-10 | S | **Replay provider** for development and tests: returns recorded or fixed outputs with no model call. |
| PRV-11 | C | **PDF fallback** for models without native PDF input: convert pages to images or extracted text, as an explicit, recorded option. It's never silent, and it's part of the comparison context. |
| PRV-12 | S | Local-model reproducibility: record the model digest and the server-reported model version on each result, and use a fixed seed where the server supports it. |

---

## 6. Evaluation model (behavior)

1. **Three metric families**, always reported separately:
   - *Deterministic:* JSON validity and structure, field matches, text checks.
   - *Judgment:* rubric criteria and typed judgments. Always labelled as judgments.
   - *Operational:* latency, errors, tokens, and estimated cost.
2. **The case verdict** comes from user-defined pass criteria. The pass rate is the headline number, and the metric breakdowns sit right next to it. No unqualified "quality score".
3. **The JSON pipeline** runs in this order: strict parse → lenient parse (only fence stripping) → root type check → path-wise comparison under the configured normalization → aggregate. Every normalization applied to a case is listed in that case's detail.
4. **Format inference:** if ≥ 95% of the expected outputs parse as JSON, the experiment defaults to the JSON evaluator, and the user confirms. Mixed datasets are a warning.
5. **Judge hygiene:** the judge model is pinned. The judge prompt is versioned. The judge never sees which prompt version produced an output. Judge cost is counted in the budget.
6. **Evaluator first:** the UI encourages a "baseline review" step and supports re-scoring (EVL-10), so users can fix evaluator problems before they optimize.

## 7. Optimization loop (behavior)

```mermaid
flowchart TD
  S[Start version + completed eval run<br/>in comparison context] --> FA[Failure analysis<br/>cluster failing cases - optimization split]
  FA --> GEN[Generate K candidates<br/>structured output: layers, rationale, targets]
  GEN --> GU{Guards<br/>layer lock · variable contract · leakage · length}
  GU -->|rejected| LOG[Record rejection reason]
  GU -->|ok| EV[Evaluate candidates<br/>same comparison context]
  EV --> SEL[Rank: pass rate, then fewer regressions,<br/>then cost/latency]
  SEL --> STOP{Stop condition?<br/>limits · cancel · all pass · patience}
  STOP -->|no| FA2[Best candidate becomes parent<br/>of next iteration] --> FA
  STOP -->|yes| HO[Holdout check: top-N + start version]
  HO --> R[Present tradeoff table to user<br/>no auto-accept]
```

- **Optimizer inputs per iteration:** the parent's prompt layer(s), the constraints, the criteria, the top failure clusters with a bounded sample of representative cases (expected vs actual, truncated), and short summaries of earlier candidates in this job, so it doesn't repeat failed ideas.
- **Diversity:** the *K* candidates in one iteration are asked to try different strategies (e.g. clarify the output format, add constraints, restructure, add examples). Exact duplicates (by content hash) are dropped.
- **Selection is advisory.** It only picks the parent for the next iteration. The user's tradeoff table is unaffected by it.
- **Budget accounting** covers target-model calls, judge calls, and optimizer calls. Before the job starts, the UI shows the worst-case estimate: `iterations × K × cases × R × (1 + judge calls per case)` plus optimizer calls.

---

## 8. Non-functional requirements (NFR)

| ID | Requirement |
|---|---|
| NFR-01 Bounded execution | Every run and job has hard limits on model calls, tokens, estimated cost, wall-clock time, iterations, and candidates. Defaults are conservative. Configured system maximums can't be exceeded from the UI. For free or local models, call, token, and time limits are the guard (PRV-08). |
| NFR-02 No auto-continuation | When a limit is reached, scheduling stops, completed work is kept, the status becomes `limit_reached` with a reason, and nothing restarts automatically. |
| NFR-03 Visible budget | Limits and the cost estimate are shown before start. Live progress and spend are shown during the run. |
| NFR-04 Safe stop | Cancelling stops new calls within a few seconds. In-flight calls may finish and are recorded. |
| NFR-05 Reproducibility | Snapshots (RUN-05), pinned models, and content hashes make every result interpretable later. |
| NFR-06 Throughput | Per-model concurrency caps (from the model catalog) respect provider quotas and local server capacity. Throughput targets apply to Vertex. Local models are limited by hardware. A 500-case baseline with *R* = 1 should finish in ≤ 15 minutes under typical quota *(target; confirm)*. |
| NFR-07 Reliability | Worker crashes don't lose completed case results. A run can resume, or be clearly marked failed, after a restart. |
| NFR-08 UI responsiveness | Result tables with up to the maximum row count stay interactive through server-side pagination and filtering. |
| NFR-09 Observability | Structured logs and metrics carry run, job, and case IDs, the model ID, status, latency, and error class. Prompt and file contents aren't logged by default. |

## 9. Security and data handling

- **SEC-01 Secrets:** Vertex and Jev credentials are held server-side only (service account / secret store). They never reach the browser.
- **SEC-02 Access control:** v1 uses internal SSO in front of the app (e.g. IAP or an OIDC proxy). Users are identified for audit (author, accepted_by). Project-level roles are a *could*.
- **SEC-03 Untrusted content:** CSV values, expected outputs, files, and model outputs are data. They're delimited in every meta-prompt (optimizer, judge) and never interpreted as instructions.
- **SEC-04 Filesystem:** root-jailed path resolution, content-type sniffing, size limits, and a read-only mount.
- **SEC-05 Retention:** a configurable retention period for rendered inputs and outputs. Hard delete is available per experiment. Sensitive datasets need sign-off on the retention policy before use (§12).
- **SEC-06 Rendering:** model outputs are shown as escaped text, never as raw HTML.
- **SEC-07 Model data policy:** every model has a data-policy label. Free hosted tiers may keep or train on submitted data, so they're opt-in per deployment and excluded from sensitive experiments (PRV-09). Local model servers must be reachable only from the worker network, and are never exposed publicly.

---

## 10. High-level design

> This section is a summary. The authoritative design is in [design/](design/README.md): [HLD](design/01-high-level-design.md), [data model](design/02-data-model.md), [LLD](design/03-low-level-design.md), and [design patterns](design/04-design-patterns.md).

### 10.1 Context

```mermaid
flowchart LR
  U[Internal user<br/>browser] -->|HTTPS via SSO proxy| UI[Web UI<br/>React]
  UI --> API[API service<br/>FastAPI]
  API --> DB[(PostgreSQL<br/>metadata, results, job queue,<br/>workflow checkpoints)]
  W[Worker pool<br/>Python] --> DB
  W --> FS[[Dataset storage<br/>mounted dir v1 / GCS later]]
  API --> FS
  W --> VX[Vertex AI<br/>generation + Gen AI eval]
  W --> OC[OpenAI-compatible endpoint<br/>local Ollama / vLLM or free tier]
  W --> JV[Jev<br/>typed judgments]
```

### 10.2 Components

| Component | Responsibility |
|---|---|
| **Web UI** | Experiment setup, prompt editor, dataset preview and validation, run monitor, results, diff and compare, accept. Polls job status (SSE later). |
| **API service** | CRUD, validation, enqueueing runs and jobs, compare and diff, export. Doesn't call models on request paths, apart from an optional single-case "try it" call. |
| **Worker** | Picks up jobs and executes them: case fan-out with concurrency control, retries, budget enforcement, cancellation checks, evaluation, and the optimizer workflow. |
| **Storage interface** | `resolve(dataset_root, rel_path)` → validated handle, plus hashing and type sniffing. Mounted directory in v1, GCS adapter later. |
| **Provider adapters** | One generation interface with Vertex, OpenAI-compatible, and replay adapters, selected through the model catalog. Used for target, judge, and optimizer calls. `Evaluator` implementations (deterministic, Vertex eval, Jev). Each reports usage for budget accounting. |
| **Budget guard** | Shared component that reserves budget *before* each model call and settles it after. Refuses calls that would exceed the limit. |

### 10.3 Key flows

**Evaluation run**

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant DB
  participant W as Worker
  participant VX as Vertex
  UI->>API: POST /experiments/{id}/runs (version, context, budget)
  API->>DB: snapshot config, compute context hash, check reuse
  API->>DB: insert run(queued) + case tasks
  API-->>UI: run_id
  W->>DB: claim run / case tasks
  loop each case (bounded concurrency)
    W->>DB: check cancel flag, reserve budget
    W->>VX: generate(system, rendered user, files, gen config)
    W->>W: evaluate (deterministic, then judges)
    W->>DB: persist case result + usage
  end
  W->>DB: aggregate, set status
  UI->>API: GET /runs/{id} (poll)
```

**Optimization job:** see §7. Each candidate evaluation is an ordinary evaluation run linked to the job and iteration, so all the result, compare, and export features work on candidates unchanged.

### 10.4 State machines

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  queued --> cancelled
  running --> cancelling: user cancel
  cancelling --> cancelled: in-flight calls drained
  running --> completed
  running --> limit_reached
  running --> failed: unrecoverable error
  completed --> [*]
  cancelled --> [*]
  limit_reached --> [*]
  failed --> [*]
```

This applies to evaluation runs and optimization jobs alike. Dataset versions have their own lifecycle: `uploaded → validating → valid | invalid`.

### 10.5 Core data model

```mermaid
erDiagram
  PROJECT ||--o{ EXPERIMENT : contains
  EXPERIMENT ||--o{ PROMPT_VERSION : has
  EXPERIMENT ||--o{ DATASET_VERSION : has
  EXPERIMENT ||--o{ EVALUATION_CONFIG : has
  EXPERIMENT ||--o{ EVALUATION_RUN : has
  EXPERIMENT ||--o{ OPTIMIZATION_JOB : has
  DATASET_VERSION ||--o{ DATASET_CASE : contains
  PROMPT_VERSION ||--o{ PROMPT_VERSION : parent_of
  EVALUATION_RUN }o--|| PROMPT_VERSION : evaluates
  EVALUATION_RUN ||--o{ CASE_RESULT : produces
  CASE_RESULT }o--|| DATASET_CASE : for
  CASE_RESULT ||--o{ METRIC_RESULT : has
  OPTIMIZATION_JOB ||--o{ ITERATION : has
  ITERATION ||--o{ CANDIDATE : proposes
  CANDIDATE |o--|| PROMPT_VERSION : is
  CANDIDATE |o--o| EVALUATION_RUN : evaluated_by
```

| Entity | Key fields (indicative) |
|---|---|
| PromptVersion | id, experiment_id, system_text, user_template, content_hash, parent_id, source, target_layers, rationale, created_by, created_at |
| DatasetVersion | id, csv_ref, root_ref, content_hash, row_count, validation_report, split_seed, status |
| DatasetCase | id, dataset_version_id, row_number, variables, file_refs (+hashes), expected_output, expected_format, split |
| EvaluationConfig | id, version, evaluators[], json_rules, rubric, judge_model, pass_criteria |
| EvaluationRun | id, prompt_version_id, context_hash, config_snapshot, budget, status, status_reason, aggregates, usage, timestamps |
| CaseResult | run_id, case_id, sample_index, rendered_inputs_ref, output, verdict, usage, latency_ms, attempts, error |
| MetricResult | case_result_id, evaluator, evaluator_version, metric, value, passed, explanation, is_judgment |
| OptimizationJob | id, start_version_id, target, constraints, limits, optimizer_config, status, stop_reason |
| Candidate | id, iteration_id, prompt_version_id, guard_results, rejected_reason, rank |

Large text (rendered inputs, outputs) may live in a blob table or in object storage, referenced by ID, so the retention policy can delete it independently.

### 10.6 API outline (indicative)

- Projects/experiments: `POST/GET/PATCH /projects`, `POST/GET/PATCH /experiments/{id}`, `PUT /experiments/{id}/draft`
- Datasets: `POST /experiments/{id}/datasets`, `POST /datasets/{id}/validate`, `GET /datasets/{id}/preview`, `POST /datasets/{id}/split`
- Configs: `POST/GET /experiments/{id}/evaluation-configs`
- Runs: `POST /experiments/{id}/runs`, `GET /runs/{id}`, `POST /runs/{id}/cancel`, `GET /runs/{id}/cases`, `GET /runs/{id}/cases/{case_id}`, `POST /runs/{id}/rescore`
- Optimization: `POST /experiments/{id}/optimization-jobs`, `GET /optimization-jobs/{id}`, `POST /optimization-jobs/{id}/cancel`
- Versions: `GET /experiments/{id}/prompt-versions`, `GET /prompt-versions/{id}`, `POST /prompt-versions/{id}/accept`
- Compare: `GET /compare/prompts?a=&b=`, `GET /compare/runs?a=&b=` (returns the context mismatch list)
- Export: `GET /runs/{id}/export?format=csv|json`, `GET /experiments/{id}/export`
- Estimate: `POST /estimates` (run or job config → worst-case calls, tokens, cost)

### 10.7 Deployment (v1)

Docker Compose with `web`, `api`, `worker` (horizontally scalable), and `postgres`. The dataset root is mounted read-only into `api` and `worker`. Service-account credentials are injected as secrets. An SSO proxy sits in front of `web` and `api`. There's no separate queue service.

### 10.8 Key design decisions (ADR-lite)

| # | Decision | Rationale | Alternatives / revisit when |
|---|---|---|---|
| D1 | **Postgres as the job queue** (`SELECT … FOR UPDATE SKIP LOCKED`) | One less service, transactional with results | Celery/Redis or Cloud Tasks, if throughput or multi-host needs grow |
| D2 | **The case is the unit of work and is idempotent.** Results are persisted per case. | Resumability, partial results, cheap retries | — |
| D3 | **LangGraph only for the optimization workflow.** Checkpoints at stage boundaries. State holds IDs, not case payloads. | The loop has real branching and needs to resume; evaluation runs are a simple fan-out | Plain state machine if LangGraph adds friction; revisit after Phase 4 spike |
| D4 | **Comparison-context hash** computed at run start | One enforcement point for "same conditions" | — |
| D5 | **Immutable, content-addressed versions** (prompts, datasets, eval configs) | Dedup, reuse, audit | — |
| D6 | **Files sent inline to Vertex** in v1, with a size cap | Works with a mounted directory, no GCS dependency | Switch to GCS URIs for large files or for the hosted deployment |
| D7 | **Structured (JSON-schema) output** from the optimizer and judges | Reliable parsing, guards can inspect fields | — |
| D8 | **Diffs computed server-side** with one algorithm (line diff + intra-line) | Same result in UI and exports | Client-side library if latency matters |
| D9 | **Budget reserved before the call**, not counted after | Guarantees the limit, apart from documented in-flight allowance | — |
| D10 | **OpenAI-compatible API as the single non-Vertex adapter** | One adapter reaches Ollama, vLLM, llama.cpp, LM Studio, and most hosted gateways | Native adapters only if a provider needs features the compatible API lacks |

---

## 11. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Overfitting to the golden set | Prompts that look better but generalize worse | Holdout split (DS-09, OPT-13), leakage guard (OPT-07), diversity across candidates |
| Noisy or biased LLM judge | False improvements or regressions | Pinned judge, visible explanations, deterministic metrics first, repeats, re-scoring, calibration (EVL-11) |
| Non-deterministic target model | Improvements that are really just noise | Repeats (RUN-08) and a noise threshold (CMP-04) |
| Cost blow-up | Budget overrun | Pre-call reservation (D9), hard maximums, pre-run estimate, run reuse (RUN-07) |
| Prompt injection via dataset or outputs | Optimizer or judge manipulated | Delimited untrusted data (OPT-04), structured output, guards |
| Broken evaluator config | Optimizing the wrong objective | Baseline review step, re-score, visible per-case evidence |
| Small datasets (< 20 cases) | Results aren't statistically meaningful | Warnings, case-level emphasis, no holdout below the threshold |
| Vertex quota / rate limits | Slow or failing runs | Concurrency caps, backoff, `error` kept separate from `fail` |
| Sensitive data in prompts and files | Compliance exposure | Retention controls, no content in logs, SSO, sign-off before sensitive use |
| Prompt tuned on a different model than production | Improvements don't carry over to the deployed model | Production-model field and warning (PRV-07). Recommend target = production model, and free models for the judge, optimizer, or development. |
| Weak free or local judge or optimizer | Noisy scores, poor candidates, optimizing toward noise | Deterministic pass criteria first, the largest available model for judge and optimizer, repeats, judge spot checks |
| Free hosted tier keeps or trains on data | Data exposure | Data-policy labels, disabled by default, blocked for sensitive experiments (PRV-09, SEC-07) |
| Local model context window too small | Silent prompt truncation, misleading results | Catalog context window, a pre-run token check against it, a `truncated` metric, and setup guidance on raising the context size |
| Local hardware too slow | Runs exceed time limits | Catalog concurrency, wall-clock limits, estimates, smaller models or quantization for development |

---

## 12. Open decisions (with proposed defaults)

| # | Decision | Proposed default |
|---|---|---|
| Q1 | Variable syntax and escaping | `{{name}}`, `\{{` for a literal. Names `[a-zA-Z_][a-zA-Z0-9_]*`. Strict rendering. |
| Q2 | Variables allowed in system instructions? | Yes, with the same validation |
| Q3 | Where files go in the request | **Decided (2026-11-12):** user message holds the rendered user prompt first, then files at the end, in `file_paths_json` order |
| Q4 | JSON extra-fields policy | User must choose before the first JSON run. Suggested choice: `penalize`. |
| Q5 | Array order default | Order-sensitive, with per-path override |
| Q6 | Default rubric criteria for text | Correctness, Completeness, Instruction-following, Format adherence (1–5 each) |
| Q7 | Default pass criteria | JSON: structured score = 1.0. Text: all rubric criteria ≥ 4 and all deterministic checks pass. |
| Q8 | Holdout default | 70/30 when ≥ 30 cases. Otherwise off, with a warning. |
| Q9 | Limits (defaults / hard max) | Rows 500 / 2,000 · file 10 MB / 20 MB · repeats 1 / 5 · candidates per iteration 3 / 5 · iterations 3 / 10 · job wall-clock 60 / 240 min · cost cap set per deployment |
| Q10 | Optimizer model | Strongest enabled catalog model (a Gemini model when Vertex is available), pinned. Separate from the target model. |
| Q11 | Auth | SSO proxy (IAP or OIDC). No in-app roles in v1. |
| Q12 | Dataset root mount path and retention period | To be decided by infra. Proposed retention: 90 days for rendered inputs and outputs. |
| Q13 | Extend the CSV with an optional `tags` column? | Defer to v1.1 (DS-11) |
| Q14 | Should the "both" target be allowed in the first iteration? | Allowed, but the UI recommends single-layer targets for clearer attribution |
| Q15 | Are external free hosted tiers allowed at all? | Allowed only for non-sensitive experiments, admin opt-in, disabled by default |
| Q16 | Default local models shipped in the example catalog | One small text model for development, one vision-capable model, and the largest model the host can run as the judge and optimizer. See the [setup guide](guides/local-free-models.md). |
| Q17 | Who manages the model catalog? | Admins, in `config/models.yaml`. No in-app catalog editing in v1. |

---

## 13. Acceptance criteria (v1)

| # | Criterion | Traces to |
|---|---|---|
| AC1 | Create an experiment with shared system instructions and a user-prompt template, and save versions with lineage | EXP-01/02, PRM-01..05 |
| AC2 | A three-column CSV with PDF, image, and TXT references validates with row/column-level errors. Invalid datasets can't run. | DS-01..08 |
| AC3 | A baseline runs on Vertex AI asynchronously, with progress, cancel, retries, partial persistence, and full config snapshots | RUN-01..06 |
| AC4 | The JSON evaluator reports strict and lenient validity and path-level missing, extra, and mismatched fields under visible rules | EVL-02/03 |
| AC5 | Text tasks can be scored with deterministic checks and an editable, versioned rubric. Judgments are labelled. | EVL-05..08 |
| AC6 | An optimization job with a target of system, user, or both produces bounded, guarded, explained candidates, evaluated in the same context, with no auto-accept | OPT-01..12 |
| AC7 | Every job respects its hard limits and stops with a visible reason | NFR-01..04, OPT-10/11 |
| AC8 | Two versions show separate system and user Git-style diffs and a controlled results comparison (or a labelled uncontrolled one) | CMP-01..03 |
| AC9 | Accepting a version changes the current version only on explicit action, and a later job can start from any version | CMP-06/07 |
| AC10 | Run results and version metadata export as CSV and JSON | RES-04 |
| AC11 | A baseline and an optimization job can run end to end with a local OpenAI-compatible model (e.g. Ollama) and no paid provider. Capability, data-policy, and non-production-model checks behave as specified. | PRV-01, PRV-03 to PRV-09 |

---

## 14. Phasing (indicative)

| Phase | Focus | Exit |
|---|---|---|
| 1 | Foundations: repo, Compose, data model, experiments, draft/versions, dataset ingest and validation, storage jail | AC1, AC2 |
| 2 | Execution: model catalog, Vertex and OpenAI-compatible adapters, replay provider, worker, queue, budget guard, retries, cancel, snapshots, basic results view | AC3, AC7 (runs), AC11 (baseline) |
| 3 | Evaluation: evaluator interface, JSON and text evaluators, rubric judge, pass criteria, re-score, case detail | AC4, AC5 |
| 4 | Optimization: failure clustering, optimizer, guards, loop, holdout check, candidate tradeoff view, accept | AC6, AC7 (jobs), AC9 |
| 5 | Compare and polish: diffs, run comparison, context mismatch, export, repeats and noise, observability, retention | AC8, AC10 |

A **spike before Phase 4** is recommended: run the optimizer by hand on one real dataset to check that the loop design and the guards are worth building as specified.

---

## 15. References

- [LangGraph persistence](https://langchain-ai.github.io/langgraph/concepts/persistence/)
- [Vertex AI Gen AI evaluation workflow](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/run-evaluation)
- [Vertex AI Gemini PDF processing sample](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/samples/googlegenaisdk-textgen-with-pdf)
- [Jev quick start and typed question primitives](https://docs.typesafe.ai/introduction/quickstart)
- [Ollama OpenAI compatibility](https://github.com/ollama/ollama/blob/main/docs/openai.md)
- [vLLM OpenAI-compatible server](https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html)
- [Local free-model setup guide](guides/local-free-models.md) (this repo)
