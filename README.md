# Super SG Agent

Local modular-monolith development environment for Super SG Agent.

## Current development entry points

- Unified-controller migration: [SPEC069](specs/069-unified-advisor/SPEC.md), with [retirement and acceptance evidence](specs/069-unified-advisor/completion.md).
- [GPT-only local owner configuration (SPEC070)](specs/070-gpt-only-local/SPEC.md)
- Active adviser architecture: [model-led consultation ADR](docs/adr/0003-model-led-consultation.md).
- Delivered continuity changes and limitations: [SPEC-067 evidence](specs/067-advisor-continuity/completion.md).
- Adviser consistency implementation and acceptance: [SPEC-068](specs/068-advisor-presentation-evidence/SPEC.md), with scope and release status in its [completion record](specs/068-advisor-presentation-evidence/completion.md).
- Current framework authority: [framework guide](docs/ai-development-framework.md),
  `.ai/config.yaml` and `.ai/framework-freeze.json` (V0.3.13).
- Local operator environment and recoverable archive: `~/projects/SUPER-SG-CURRENT.md`.
  The preserved operator Web/API run on3300/8300; the3000/8000 commands below are
  generic fresh-checkout examples, not instructions to replace the preserved environment.

Keep historical SPECs and versioned runtime evidence as audit/reference material;
read current configuration and the relevant completion/admission record before reuse.
An archived local worktree or old test passing does not authorize a new release.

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

The suite covers student, professional, family, WFH room-rental, corrected-budget,
and explicit-photo-request journeys. It checks structured understanding, candidate
fitness, media requirements, and conversational question load. The latest local
report is written to `apps/api/reports/rental-agent-eval-latest.json` and the
command exits non-zero below the quality gate (85 average or any failed scenario).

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
