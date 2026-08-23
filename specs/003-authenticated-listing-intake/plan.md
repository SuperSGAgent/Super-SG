# SPEC-003 Plan

Status: PLANNING — Human Contract Freeze required.

## Existing-solution preflight

Use the existing FastAPI application, its dependency-injection/security primitives, the current SQLAlchemy transaction layer, and the merged SPEC-002 service. Use a maintained JOSE/JWT verification library compatible with the configured Supabase-compatible issuer instead of implementing cryptography. No new gateway, auth server, queue, ingestion platform, or paid service is warranted.

## Proposed architecture

1. Add environment-driven trusted token verification settings with fail-closed validation.
2. Add a narrow authentication dependency that verifies bearer JWT claims and a separate authorization dependency for intake permission.
3. Add a versioned one-listing intake route with typed request/response models that delegate directly to `normalize_single_listing`.
4. Own commit/rollback at the endpoint/application boundary and map bounded errors without exposing internals.
5. Add deterministic unit/API tests for missing/invalid token, denied permission, malformed/batch input, `RECORDED`, `REJECTED`, rollback, sensitive-data exclusion, and exact SPEC-002 result preservation.
6. Use PostgreSQL integration tests for canonical identity, append-only Observation, source authorization, concurrency-relevant constraints, and rollback behavior.

## Executable build plan

### BUILD-001 — Authenticated intake boundary

- Add a maintained JOSE/JWT dependency and environment settings for trusted issuer, audience, algorithm, and verification key material.
- Implement bearer-token verification and explicit intake-permission authorization as separate FastAPI dependencies.
- Add a versioned, single-object intake route which delegates to `normalize_single_listing` and owns commit/rollback.
- Map authentication, authorization, structural validation, deterministic `REJECTED`, and unexpected failures to bounded HTTP behavior.
- Add focused unit/API tests and PostgreSQL integration coverage for all frozen scenarios, including no-call-before-auth, no side effects, exact result preservation, concurrency constraints, and sensitive-data exclusion.

### REVIEW-001 — Exact-candidate independent review

- Qwen performs one read-only review of the immutable final candidate after all tracked artifacts are committed.
- Review scope is derived from the frozen 14 invariants and 14 scenarios.
- CI and independent review must PASS on the same frozen candidate SHA before Human Review.

## Validation commands

```bash
cd apps/api && uv run ruff check src tests
cd apps/api && uv run pytest
npm run framework:test
npm run framework:qualify
```

PostgreSQL-backed tests use the repository's existing explicit test environment and migration ownership contract.
