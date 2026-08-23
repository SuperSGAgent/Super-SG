# SPEC-002 Plan

Status: `PLANNING`

Current gate: `CONTRACT_FREEZE_REQUIRED`

## Delivery shape

Implement one backend normalization use case over the existing SPEC-001 domain and persistence foundation, followed by one independent Qwen review. Grok is escalation-only.

## Material decisions proposed for freeze

- Add a dedicated normalization domain module with deterministic field rules, stable issue codes, field statuses, and an explicit rule-set version.
- Add a single-listing application service that selects or creates canonical identities only under the frozen Product Contract rules.
- Extend Observation persistence only as necessary to retain approved normalization status/provenance metadata; Alembic remains the sole application-schema migration authority.
- Do not persist the complete raw payload as part of SPEC-002.
- Reuse SPEC-001 transaction, append-only Observation, source-scoped Listing identity, and latest-cache ordering contracts.
- Keep API/UI exposure out of scope; tests exercise the domain/service/persistence boundary directly.

## BUILDING DAG

1. `BUILD-001` — Codex implements scoped backend normalization, migration if required, and deterministic tests.
2. `REVIEW-001` — Qwen independently reviews the exact integrated HEAD against the frozen INV/SCN manifest and test evidence.

## Deterministic validation

- `uv run ruff check .`
- `uv run pytest`
- Alembic migration contract tests
- PostgreSQL integration/history tests with zero core skips
- Framework validation and Lean qualification
- GitHub framework/backend/frontend/security required checks for the exact review HEAD

## Repair and escalation

- A Qwen `REQUEST_CHANGES` result returns the lifecycle to BUILDING for bounded repair.
- Grok is invoked only for an architecture conflict, configured high-risk escalation, repair-limit failure, or explicit Human request.
- Any material Product Contract change returns to PLANNING and requires a new Human Contract Freeze.
