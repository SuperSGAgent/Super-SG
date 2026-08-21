# Super SG Agent

Local modular-monolith development environment for Super SG Agent.

## Prerequisites

- Node.js 24 LTS and npm
- Python 3.13 and uv
- Docker Desktop

Supabase CLI is installed as a project-local npm development dependency.

## Setup

Copy `.env.example` to the appropriate local environment files and keep secrets uncommitted. AI API keys may remain empty during this phase.

```bash
npm install
cd apps/web && npm install
cd ../api && uv sync
```

## Run locally

```bash
# From the repository root
npx supabase start
npx supabase status

# Frontend (http://localhost:3000)
cd apps/web
npm run dev

# Backend (http://localhost:8000)
cd apps/api
uv run uvicorn api.main:app --reload --port 8000
```

## Verify

```bash
cd apps/web && npm run lint && npm run build
cd apps/api && uv run ruff check . && uv run pytest
curl http://localhost:8000/health
npx supabase status
```

## AI Development Framework

The repository includes the Super AI Development Framework V0.1.1 Three-Model Pipeline. It routes architecture/review to Grok, implementation to Codex CLI, and QA/eval to Qwen Code headless mode.

```bash
npm ci
./devctl validate
./devctl doctor
./devctl worktree-check
./devctl run SPEC-001 --dry-run
```

Provider credentials remain local and are never required for dry-run. See `docs/ai-development-framework.md` for setup and safety boundaries.
