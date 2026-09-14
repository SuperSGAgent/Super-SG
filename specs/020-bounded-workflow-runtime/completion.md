# SPEC-020 completion evidence

Date: 2026-09-14
Module: M04 — bounded workflow, tools, and runtime events

## Delivered

- Explicit, validated rental workflow phases with terminal-state protection.
- Durable PostgreSQL workflow runs, append-only events, and idempotent tool runs.
- Per-turn time and tool-call budgets plus strict tool schemas and permissions.
- Owner-scoped run/event APIs and replayable SSE using stored event sequence IDs.
- Lease-based async Worker execution, bounded retries, terminal failure records,
  cancellation, and preference-revision stale-result protection.
- Authoritative rental-chat integration for preference patching and deterministic
  candidate search, including exact response replay.
- Administrator workflow operations page for queue, failure, stale-result, and
  cancellation inspection.

## Local verification

- Backend: 305 tests passed; Ruff passed.
- Web: 61 tests passed; ESLint produced no errors and only four pre-existing
  dynamic-image warnings; Next.js production build passed.
- Framework: 89 tests passed; qualification: 42 tests passed.
- Migration round trip on the running UAT database:
  `20260914_0022 → 20260914_0023 → 20260914_0022 → 20260914_0023`.
- Two-turn live rental API flow completed with a persisted search tool run and
  zero candidates in the intentionally empty inventory.
- Retrying the same client message replayed the accepted response without a
  duplicate run, tool effect, or preference turn.
- SSE replay after sequence 2 returned only events 3 onward in strict order.
- The running Worker claimed and completed an async preference snapshot once.
- Every temporary UAT task and its cascaded workflow records was removed.

## Compatibility and rollback

- Legacy one-shot Browse filtering remains supported.
- Existing user tasks are not backfilled or silently bound to new workflow rows.
- Rollback: stop API/Worker, deploy the previous application, and downgrade the
  verified active database from `20260914_0023` to `20260914_0022`.
- M05 owns candidate-search quality and projection work; M06/M07 own external
  enrichment providers.
