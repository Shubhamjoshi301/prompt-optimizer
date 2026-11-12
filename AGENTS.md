# AGENTS.md — Agentic Prompt Optimizer

Internal tool that improves prompts against a golden CSV dataset. It runs a baseline, proposes bounded prompt candidates, evaluates them under identical conditions, and lets a human compare diffs and evidence before accepting a version.

**Status:** design phase. No application code yet.

## Source of truth

| What | Where |
|---|---|
| Requirements (IDs like `DS-03`, `OPT-07`, `PRV-04`, open decisions `Q1`–`Q17`) | [docs/requirements-and-design.md](docs/requirements-and-design.md) |
| Design: HLD, data model, LLD (UML), patterns, traceability matrix | [docs/design/README.md](docs/design/README.md) |
| Free and local models (Ollama / vLLM) setup | [docs/guides/local-free-models.md](docs/guides/local-free-models.md) |

When code changes behavior, update the matching requirement or design section, and the traceability matrix if IDs change. Design sections start with a `**Satisfies:**` line. Keep that convention.

## Decided so far

- Q3: in each request, **the rendered user prompt comes first and the files go at the end**, in `file_paths_json` order.
- Vertex AI is the primary provider. Free and local models go through one OpenAI-compatible adapter (PRV-03). Target, judge, and optimizer models are chosen separately.
- Every other open decision assumes the proposed default listed in requirements §12.

## Planned stack

Python 3.12 (`.python-version`, managed with **uv**), FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, PostgreSQL 16, LangGraph + Postgres checkpointer, `google-genai`, `httpx`. Frontend: React + TypeScript + Vite + TanStack Query. Deployment: Docker Compose.

## Architecture rules (enforce in code review)

- **Hexagonal layering:** `domain` (pure, no I/O) ← `application` (use cases + ports) ← `adapters` / `entrypoints`. The domain never imports adapters or frameworks. See design LLD-01.
- **Every model call** (target, judge, optimizer, on any provider) goes through the decorated `GenerationPort` chain: budget → retry → rate limit → adapter. Never call an SDK directly.
- **Snapshots are immutable:** prompt versions, dataset versions, generation and evaluation configs, and comparison contexts are insert-only. "Edit" creates a new version.
- **Budgets reserve before the call.** No unlimited limits. Nothing automatically starts a new optimization job.
- **Dataset content and model outputs are untrusted data.** Wrap them in delimiters in meta-prompts, and never log prompt text, file contents, or outputs.
- One use case is one Unit of Work (one DB transaction).

## Conventions

- Line endings LF (see `.gitattributes`). Python indent is 4 spaces, everything else 2.
- Secrets never go in git: `.env`, `config/models.yaml`, and service-account JSON are ignored. Commit `*.example*` templates instead.
- Diagrams are Mermaid inside Markdown. Keep them parseable.

## Local services

- `docker compose up -d postgres` starts the database (needs Docker, see README).
- `docker compose --profile local-llm up -d` also starts an Ollama model server (optional).
