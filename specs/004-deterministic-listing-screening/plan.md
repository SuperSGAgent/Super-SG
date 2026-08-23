# SPEC-004 Plan

Status: PLANNING — Human Contract Freeze required.

## Existing-solution preflight

The first-version rule surface is six fixed, typed comparisons with conservative unknown handling. Reuse Pydantic value models and the existing domain/service boundaries; a general-purpose rules engine or DSL would add dynamic behavior and audit complexity without solving a current requirement. No new database, queue, vector store, external rules service, or paid platform is warranted.

## Proposed architecture

- Add pure typed screening models and rule functions in the backend domain layer.
- Add a read-only application service which loads the explicitly selected canonical Listing/Observation snapshot and maps SPEC-002 field status/provenance into screening evidence.
- Keep criteria evaluation as a closed registry of stable rule IDs and exact typed operators.
- Return one ordered decision per criterion plus conservative hard aggregation and soft counts; do not persist results.
- Add deterministic domain tests and PostgreSQL-backed read-only integration tests for all frozen scenarios.

## Risk classification

Proposed risk is `R2`: screening can incorrectly exclude a renter option if hard/unknown aggregation is wrong, so deterministic rule coverage and independent review are required. The feature is read-only, non-autonomous, single-listing, and has no external side effects, so `R3` escalation is not proposed.

## Proposed DAG after Human Contract Freeze

1. `BUILD-001` — Codex implements typed screening domain/service behavior and deterministic/read-only tests within frozen scope.
2. `REVIEW-001` — Qwen independently verifies all frozen invariants/scenarios against the immutable final candidate.
3. If Qwen returns a blocking defect or required-test gap, route a bounded repair task to Codex, then re-run Qwen against the new final candidate. Grok remains escalation-only.

This is a proposed DAG only. `tasks.yaml` remains non-executable until Contract Review and Human Contract Freeze permit DAG generation.
