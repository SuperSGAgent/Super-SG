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

No implementation task DAG is generated until Human Contract Freeze.
