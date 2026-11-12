# Agentic Prompt Optimizer

An internal tool that improves prompts against a golden dataset. It measures a baseline, proposes bounded prompt revisions, evaluates them under identical conditions, and shows diffs and per-case evidence so a human can accept a version.

**Status:** design phase. Start with the [requirements](docs/requirements-and-design.md) and the [design docs](docs/design/README.md).

## Prerequisites

| Tool | Version | Why | Install (Windows) |
|---|---|---|---|
| Git | 2.4x+ | Version control | [git-scm.com](https://git-scm.com) |
| uv | latest | Python toolchain. Installs Python 3.12 for the project automatically. | `winget install -e --id astral-sh.uv` |
| Node.js | 20+ LTS | Frontend | [nodejs.org](https://nodejs.org) |
| WSL 2 | — | Required by Docker Desktop on Windows | `wsl --install` in an **admin** terminal, then reboot |
| Docker Desktop | latest | Postgres, optional Ollama, later the whole stack | [docker.com](https://www.docker.com/products/docker-desktop/) or `winget install -e --id Docker.DockerDesktop`. Check that its license fits your organization. |
| GitHub CLI *(optional)* | latest | PRs and issues from the terminal | `winget install -e --id GitHub.cli` |
| Ollama *(optional)* | latest | Free local models | See [local models guide](docs/guides/local-free-models.md) |

## First-time setup

```bash
cp .env.example .env
```

```bash
cp config/models.example.yaml config/models.yaml
```

```bash
cp config/limits.example.yaml config/limits.yaml
```

Then set `POSTGRES_PASSWORD` in `.env`, and start the database:

```bash
docker compose up -d postgres
```

Optional local model server:

```bash
docker compose --profile local-llm up -d
```

## Repository layout

```text
docs/                     requirements, design (HLD, data model, LLD, patterns), guides
config/*.example.yaml     model catalog and limits templates (real files are git-ignored)
docker-compose.yml        postgres + optional model server (app services added with code)
CLAUDE.md                 project guidance for Claude Code
.claude/skills/           project-specific Claude Code skills (shared via git)
```
