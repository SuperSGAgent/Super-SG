# SPEC-014 Plan

Status: BUILDING_READY — Human Contract Freeze required before execution.

Execution DAG: `BUILD-001 -> BUILD-002 -> BUILD-003 -> QA-001 -> REPAIR-001 -> REPAIR-002 -> QA-002 -> REPAIR-003 -> QA-003 -> REVIEW-001`.

## Architecture

Keep the existing modular monolith and add an `api.acquisition` bounded module. The administrator FastAPI routes issue commands and queries only; acquisition and promotion rules live in services/domain code. A separate local Python process imports the same application package and claims PostgreSQL jobs with `FOR UPDATE SKIP LOCKED`, leases, heartbeats, checkpoints, bounded retry, and append-only job events.

The adapter contract owns source allowlisting, configuration validation, discovery, detail extraction, stable external identity, and parser version. Executor contracts own transport. The initial Shichengzufang adapter uses the HTTP executor because its listing/category content is server-rendered; a Playwright executor seam is defined and tested with fakes but production browser automation for another portal is deferred.

Acquisition tables form a staging boundary: sources, jobs, events, items, immutable revisions, media, contacts, and review decisions. Raw HTML and image bytes live in private Supabase Storage; PostgreSQL stores hashes, paths, metadata, parsed payloads, diffs, and state. A review approval command is the only promotion boundary and delegates to existing normalization/listing/media services without calling the HTTP route internally.

The administrator UI is a protected Next.js area with Sources, Jobs, and Review views. It polls bounded status/read APIs for the first version; no WebSocket or new realtime infrastructure is introduced. Existing public navigation and renter-facing components remain unchanged except for no required changes.

## Task ownership

- `BUILD-001` adds migrations, typed domain/persistence contracts, authorization, acquisition services, worker/executor/adapter implementation, and backend tests.
- `BUILD-002` adds the protected administrator acquisition UI and typed API client with focused frontend tests.
- `BUILD-003` integrates the approval boundary with existing normalization/intake/media services, completes end-to-end test fixtures, and repairs only integration defects within frozen scope.
- `QA-001` is executed through the Codex backend route and must add `apps/api/tests/test_acquisition_acceptance.py` as an executable acceptance matrix for the frozen invariants and scenarios, then run deterministic backend PostgreSQL tests, frontend lint/type/build/tests, migration checks, Framework checks, security/scope checks, and an offline fixture-driven Shichengzufang workflow. The matrix must cover staging/core isolation, split permissions, immutable bounded job configuration, idempotent revision behavior, media/contact isolation, item-level review outcomes, and fail-closed transport/adapter behavior. Live portal availability is not an acceptance dependency.
- `REPAIR-001` is the separately authorized response to the first substantive independent-review rejection. It must add failing regression coverage before repairing durable transaction boundaries/checkpoints, two-run disappearance review, evidence and duplicate projections, split read permissions, idempotent staged media identity, and atomic promotion into the existing core media model.
- `REPAIR-002` aligns the administrator client and Sources, Jobs, and Review views with the implemented protected API: immutable job snapshot/parameters, bounded job controls, job/event reads, and evidence-bearing review DTOs.
- `QA-002` must materialize and execute a candidate-bound regression matrix covering every blocking finding from the rejected `51dffb3` candidate, plus the original frozen acceptance matrix and deterministic backend/frontend/Framework/security checks.
- `REPAIR-003` is the separately authorized response to the `940649d` independent-review rejection. It must add a red regression proving bounded or partial discovery cannot increment disappearance counters, then require explicit complete-coverage evidence before recording a comparable omission; it must preserve the no-core-status-write guardrail.
- `QA-003` must execute candidate-bound regression coverage for the `940649d` finding together with the prior acceptance/regression suites and deterministic backend, Framework, and security checks.
- `REVIEW-001` independently reviews the exact immutable candidate through the repository's normal reviewer route. The implementation and QA tasks remain elevated-risk (`R3`) because they add external acquisition, sensitive contact storage, administrator authorization, media persistence, and background job concurrency.

## Material decisions

- First version is manual, administrator-initiated, and local-worker only.
- PostgreSQL is both source of truth and job coordination mechanism; no separate queue service is added.
- Source configuration is editable only within code-defined adapter schemas and domain allowlists; jobs retain immutable snapshots.
- New and materially changed listings require review. Technical-only changes do not create review noise.
- Images are downloaded during acquisition into private staging storage and promoted after approval.
- Contacts are separately stored and excluded from renter-visible contracts and model context.
- Deterministic extraction is authoritative. AI enrichment is optional, evidence-bearing, and non-authoritative.

## Validation strategy

Use saved HTML/image fixtures and fake executor/storage/AI boundaries for deterministic tests. Add real PostgreSQL migration, job-claim concurrency, idempotency, review authorization, item-level transaction, and promotion integration coverage. Validate that public search/chat/listing schemas cannot surface staging/contact records. Verify backend Ruff/pytest, frontend lint/TypeScript/build and focused tests, Alembic history, Framework validation/tests/qualification, `git diff --check`, credential scanning, domain allowlisting, and no forbidden infrastructure.
