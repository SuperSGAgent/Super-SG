# SPEC-005 Plan

Status: PLANNING — executable Contract re-freeze required.

## Delivery boundary

Add one versioned FastAPI endpoint over the existing SPEC-004 `screen_single_listing` service. Reuse SPEC-003 bearer verification, add a distinct screening authorization dependency, accept only the frozen SPEC-004 request shape, and return its result without reinterpretation.

The route remains read-only and selects the exact persisted Observation named by the caller. No persistence, migration, normalization, ranking, comparison, recommendation, profile, history, or asynchronous behavior is authorized.

## Existing-solution preflight

- Reuse FastAPI dependency injection and strict Pydantic request/response models already present in the backend.
- Reuse the maintained JWT verification path and authenticated-principal model delivered by SPEC-003; do not add cryptography or a second auth scheme.
- Reuse SPEC-004 domain/service boundaries and SQLAlchemy read session; do not implement screening logic in the route.
- No new external service, paid platform, queue, cache, or library is required.

## Risk

Risk is `R2`: authorization ordering, exact Observation selection, and response fidelity protect canonical data confidentiality and screening correctness. The endpoint is read-only, single-listing, non-autonomous, and adds no new external side effect or persistence, so `R3` escalation is not proposed.

## Executable DAG

1. `BUILD-001` — Codex implements screening permission/config, authenticated versioned route, strict request/error boundary, and deterministic API/read-only tests within frozen scope.
2. `REVIEW-001` — Qwen independently verifies all frozen invariants and scenarios against the immutable final candidate.
3. A blocking defect or required-test gap returns to BUILDING for bounded Codex repair, a new candidate, and Qwen re-verification. Grok remains escalation-only.

## Validation commands

```bash
cd apps/api && uv run ruff check src tests
cd apps/api && uv run pytest
npm run framework:test
npm run framework:qualify
```

PostgreSQL-backed read-only verification uses the existing explicit test environment. No schema migration is authorized.
