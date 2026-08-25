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

The repository uses Lean Framework V0.3. Its primary lifecycle is `PLANNING → BUILDING → REVIEW → DONE`, with two Human gates: Contract Freeze and GitHub PR Review + Merge. The complete spec/plan/tasks/DAG package is frozen once before implementation. After BUILD, deterministic checks run in parallel; CI and the risk-appropriate independent review bind to one immutable candidate SHA. Human approval, merge readiness, provider accounting, and closure evidence remain non-HEAD-mutating. Normal SPECs route BUILD to Grok with Codex as the bounded fallback, use Codex for normal independent review, and use Qwen for elevated-risk review. Grok BUILD remains subject to provider runtime qualification; OpenClaw never merges `main`.

```bash
npm ci
./devctl validate
npm run framework:qualify
./devctl doctor
./devctl worktree-check
./devctl lean-init SPEC-NNN feature-slug
./devctl contract-validate SPEC-NNN
```

Future SPECs persist only `spec.md`, `plan.md`, `tasks.yaml`, `state.json`, and `review.md`. SPEC-001 remains immutable V0.1.1 legacy evidence and is not migrated. Provider credentials remain local; deterministic qualification makes no billable provider calls. See `docs/ai-development-framework.md` for the active workflow and safety boundaries.
