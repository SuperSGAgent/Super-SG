# SPEC-012 Plan

Status: BUILDING_READY — bounded conversational intake using the existing normalization/intake pipeline.

Execution DAG: `BUILD-001 -> BUILD-002 -> QA-001 -> REVIEW-001`.

`BUILD-001` owns the backend conversation service, provider abstraction/configuration, schema/state merge, endpoint, and focused backend tests. `BUILD-002` owns the Rentals chat UI, API client, and UI contract tests. `QA-001` runs the complete backend, frontend, integration, Framework, security, and scope validation. `REVIEW-001` independently verifies the exact immutable candidate against this contract and the QA evidence in verification-only mode.

The existing Framework and provider routing are not modified by this SPEC. Provider configuration is runtime-only; tests inject a fake provider and never require or record credentials.

Required validation includes backend Ruff/pytest with supported PostgreSQL, frontend lint/TypeScript/build, focused conversation tests, existing SPEC regression tests, Framework validation/tests/qualification, `git diff --check`, and security scans.
