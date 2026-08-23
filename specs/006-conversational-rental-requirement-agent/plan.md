# SPEC-006 Plan

Status: PLANNING — complete package prepared; Human Contract Review and Product Owner decisions required. No freeze or BUILD has started.

## Delivery boundary

Implement a pure, versioned requirement-agent domain boundary that accepts one prior `RequirementState`, one user turn, and a validated LLM proposal envelope; returns a deterministic next state, readiness explanation, and at most one next clarification question or validated `SearchIntent`. Transport, persistence, search, and external actions remain outside this SPEC.

## Architecture boundary

- LLM adapter is an untrusted proposal source only.
- Deterministic domain code owns typed schemas, supported criteria, merge/revision rules, contradiction handling, readiness, question priority, provenance, and SearchIntent validation.
- State serialization must be replayable without requiring a live LLM call.
- No SPEC-001–005 implementation changes, database migration, listing search, or API route are authorized by this plan.

## Proposed executable DAG

1. `BUILD-001` — Qwen implements the typed RequirementState/SearchIntent domain boundary, deterministic merge/readiness/question logic, LLM-envelope validation, and required unit/property/replay tests within the frozen scope.
2. `REVIEW-001` — Qwen is not eligible as independent reviewer for the same candidate under the current V0.3 role-independence rules; the configured independent reviewer is Grok for this elevated-risk R3 contract. Review is read-only and exact-candidate bound.
3. A blocking review finding returns to bounded repair with structured context, deterministic checks, a new candidate, and independent re-review. No silent acceptance of invalid LLM output or no-change repair.

## Validation commands

```bash
npm run framework:validate
npm run framework:test
npm run framework:qualify
cd apps/api && uv run ruff check src tests && uv run pytest
```

Contract-level traceability, state-machine, schema, replay, and no-side-effect tests are required before candidate freeze.

## Risk

`R3`: LLM-mediated intent interpretation, hard/soft classification, contradiction handling, privacy, and downstream search handoff are high semantic-risk boundaries. Grok/architecture escalation is proposed; no provider is called during Contract Review.
