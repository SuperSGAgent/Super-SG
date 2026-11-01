# Super SG Agent

Local modular-monolith development environment for Super SG Agent.

## Documentation

Start with the [documentation index](docs/README.md) and the
[rental Agent development guide](docs/rental-assistant-development-handbook.md).
[Current SPEC navigation](specs/README.md) links contracts to acceptance evidence;
[current deployment](docs/CURRENT.md) and [history recovery](docs/HISTORY.md) distinguish live state from archived reports.

The preserved local operator Web/API use **3300/8300**. Inspect the actual runtime
and local operator entry `~/projects/SUPER-SG-CURRENT.md` before changing services.
The 3000/8000 commands below are fresh-checkout examples, not replacement instructions.
Local deployment is not production acceptance; SPEC093 retains failed timeout gates.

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

## Rental Agent Evaluation Loop

Run the bounded realistic multi-turn suite against the live local API:

```bash
cd apps/api
uv run python scripts/evaluate_rental_agent.py
```

This existing harness covers student, professional, family, WFH room-rental, corrected-budget,
and explicit-photo-request journeys. It checks structured understanding, candidate
fitness, media requirements, and conversational question load. The latest local
report is written to `apps/api/reports/rental-agent-eval-latest.json` and the
command exits non-zero below its configured quality gate (85 average or any failed scenario).
This legacy harness score does not replace current first-submit journeys, raw-source
restriction checks, saved-state checks, or selected-ID commute verification.

## AI Development Framework

The active repository configuration is Lean Framework V0.3.13. Its primary lifecycle is `PLANNING → BUILDING → REVIEW → DONE`, with contract-freeze and human-review gates. Read `.ai/config.yaml`, `.ai/models.yaml`, `.ai/providers.yaml` and the matching framework guide for actual routing and limits; do not infer active behavior from a newer unmerged framework branch or a historical runtime report. Immutable candidate checks, review evidence and protected merge requirements remain in force. The configured `main_merge: human_only` gate remains unchanged. This documentation cleanup does not change provider routing, merge authority or runtime policy.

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
