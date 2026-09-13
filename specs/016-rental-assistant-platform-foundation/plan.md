# SPEC-016 Implementation Plan

## M00 Deliverables

1. Reconcile the handbook with current repository paths and execution authorization semantics.
2. Record the modular-monolith and model-governance architecture in ADR-0002.
3. Record current runtime, schema, reusable components, known gaps, and evaluation limitations in `baseline.md`.
4. Add redacted, machine-readable golden scenarios.
5. Add an offline contract test that rejects incomplete scenarios or accidental PII/secrets.
6. Run focused validation, full backend CI contract, framework checks, and frontend build as required by the delivery workflow.
7. Deliver through a protected pull request; do not bypass required checks.

## M00 Non-Mutations

- No database migration.
- No database reset or backfill.
- No production or local runtime configuration change.
- No live LLM, geocoder, POI, or route-provider call.
- No application behavior change.

## Dependencies for M01

M01 may start after M00 is merged and must treat the following as fixed:

- provenance and source-region boundaries are more important than a numeric confidence alone;
- raw evidence, normalized facts, and search projections are separate layers;
- approved observations and administrator overrides are not silently overwritten;
- any historical repair begins with a dry-run and an auditable Review path.

## Verification

```bash
cd apps/api
uv run pytest tests/test_rental_assistant_foundation_contract.py
uv run ruff check .
uv run pytest

cd ../..
npm ci
npm run framework:validate
npm run framework:test
npm run framework:qualify
./devctl run SPEC-001 --dry-run

cd apps/web
npm ci
npm run lint
npm run build
```

The test suite must not call a live model or external provider.
