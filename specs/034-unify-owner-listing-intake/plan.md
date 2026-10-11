# SPEC-034 Plan

Status: BUILDING_READY package; Human Contract Freeze is still required before implementation.

## Baseline and authorization

- User request: implement optimization item 1 only, with a pre-change Git baseline, SPEC confirmation, tests, change record and local commits; no push, merge, deployment or subsequent item.
- Baseline SHA: `61944e8e4c4f7a3459bc6e8f4d2c427819f4de5a` (clean `main`).
- Annotated baseline tag: `codex/baseline-owner-intake-20261011`.
- Working branch: `feature/SPEC-034-unify-owner-listing-intake`.
- The branch was initially created as `codex/unify-owner-listing-intake`, then renamed before file edits to satisfy the existing tasks schema's `feature/SPEC-NNN-` requirement. No framework files changed.
- Applicable contracts: SPEC-001/002/003/012; preserve SPEC-015 acquisition publication boundaries; ADR-0001 assigns application migrations exclusively to Alembic.
- Active framework configuration is `.ai/config.yaml` 0.3.13. README mentions 0.3.14; this unrelated discrepancy is recorded, not repaired here.
- Only planning files may change before approval. `state.json.contract_freeze` remains null until the user approves this exact spec/plan/tasks package.

## Existing implementation and reuse

`routes/owner_listing.py:finalize_listing` currently creates all core entities directly,
generates a random external ID for every call, marks normalized evidence itself,
and selects unattached media before it has any durable replay mechanism.
`services/normalization.py:normalize_single_listing` already validates source provenance,
normalizes fields, selects identities and appends an Observation without committing.
The new application service wraps that reusable function; it does not create a second normalizer.

## Implementation design

1. Add `domain/owner_listing.py` for bounded draft, publish request/response, structured field issues,
   deterministic canonical serialization and application errors. Partial owner-chat drafts may contain
   unknown optional values. Publishing requires address, positive monthly rent and rental mode;
   media requirements are enforced against server records. Keep existing JSON field names.
   Reject nonfinite values and values outside existing numeric precision before persistence.
2. Add `services/owner_listings.py` for readiness validation and publication orchestration.
   Route code delegates after existing intake authorization and owns one transaction.
   Server readiness is based on valid required facts; unsupported or invalid supplied facts cannot be silently dropped.
   Do not redesign the full owner conversation or trust model `ready` as a persistence authorization.
3. Add `OwnerListingSubmission` in existing persistence models plus one dedicated repository.
   Proposed table `owner_listing_submissions` contains UUID identity, owner text, upload-session UUID,
   configured source reference, request hash, content fingerprint/version, result (`created` / `duplicate`),
   Listing/Observation references, bounded original response and creation timestamp.
   The row represents a committed receipt; failed operations leave no row.
   Unique `(owner_user_id, upload_session_id)` enforces operation identity.
   A partial unique index on `(owner_user_id, source_id, fingerprint_version, content_fingerprint)`
   for `outcome='created'` provides a race-safe canonical receipt; duplicate receipts refer to that result.
   Foreign keys use restrictive deletion behavior to preserve history. Follow existing migrations'
   backend-only table privileges; do not introduce a new Supabase policy model.
4. Coordinate operations with PostgreSQL transaction-scoped advisory locks in fixed order:
   owner/session key, then (after media inspection) owner/source/content fingerprint.
   Lock media rows in UUID order with `FOR UPDATE`, recheck ownership/session/unattached status,
   and associate them in the original request order. Unique indexes remain the integrity backstop.
   A replay lookup happens before rejecting already-attached media. A different request hash at the
   same key is a conflict. Parallel requests wait for the winner and read its committed receipt.
5. Validate configured manual/user_import source and all supplied values before any core write.
   Pass typed `RawListingFields` into `NormalizeListingRequest` with `user_provided` provenance.
   Use a stable opaque external identity derived from the submission UUID, not a fresh random value on retry.
   Pass validated `status=active` and lease information through the existing internal observation seam
   where supported; minimally extend the shared service only if needed, with compatibility tests.
   Set rental mode and explicit publication actor/time in the application service within the same transaction.
   Preserve normalization metadata instead of handcrafting `owner-chat-v1` metadata.
6. Compute the duplicate fingerprint from canonical normalized values (including every supported owner
   field, rental mode and lease) and media content hashes read from the database, never client hashes.
   Preserve unit-identifying text and semantic differences. A different source or owner cannot share a match.
   Existing pre-SPEC-034 data has no receipt/fingerprint and is deliberately not backfilled or auto-merged.
   Same-session retries return the historical receipt. Cross-session exact duplicates return the existing
   identity with `outcome=duplicate`, its current status/publication status and no modifications;
   this result is itself stored for consistent retry. Missing canonical targets fail closed.
7. Keep the publish response compatible and add explicit outcome/replay/publication fields.
   Return 422 for invalid fields/media, 409 for reused operation identity, 503 for invalid source configuration,
   and bounded persistence failures; preserve existing 401/403 behavior. Do not expose request bodies or DB details.
8. Update only `owner-api.ts` and `owner-listing-intake.tsx` as needed to show field issues, duplicate
   and replay success accurately, preserve retry identity, and tolerate null optional fields.
   Read `apps/web/AGENTS.md` and applicable installed Next.js guides before editing frontend code.

## Migration and rollback

- Add a single migration after `20260915_0035`, tentatively `20261011_0036_owner_listing_submissions.py`.
  Recheck the actual head immediately before implementation if other tools have changed the repository.
- Migration only adds receipt storage, constraints and indexes; it does not rewrite existing listings or media.
- Never apply migrations to a shared data-bearing database just to test. Use a dedicated disposable test database
  or uniquely isolated test schema and prove tests cannot target the live application schema.
- Verify upgrade/downgrade/upgrade on that isolated target. Downgrade drops only new receipt storage and leaves
  core listings/observations/media unchanged, but loses retry/dedup audit protection; export receipts before any
  real downgrade. No downgrade is performed against user data in this task.
- Preferred code rollback after implementation is a reviewed revert of scoped implementation commits, keeping
  the additive table in place when compatible. Preserve receipts until a separate decision to remove them.
- To inspect the exact pre-change code without changing the working checkout:
  `git show codex/baseline-owner-intake-20261011` or create a separate worktree from that tag.
  Git rollback does not undo database writes. Do not run `reset --hard`, force-push or delete user data.

## Executable DAG and local delivery boundary

`BUILD-001 (domain/service/migration) -> BUILD-002 (owner UI) -> QA-001 (acceptance/local verification)`.
The detailed allowed and forbidden paths are in `tasks.yaml`. Normal repository review requirements remain;
no provider is dispatched while awaiting Contract Freeze and no local result is presented as remote CI or
independent-review approval. This task ends with locally committed implementation and honest evidence;
remote PR/merge lifecycle remains pending under the user's explicit boundary.

## Validation plan

- Add behavior tests for all INV/SCN identifiers, including invalid values, source failure, ownership, field mapping,
  exact replay, changed-payload conflict, publication metadata and media ordering.
- Real PostgreSQL tests must use two separate connections for identical-operation and cross-session-duplicate
  races; inject failures after normalization/media linking and verify zero partial writes.
- Test that old listing intake, conversation, acquisition promotion/publication and search contracts remain valid.
- Test the added migration from its declared parent and preserve seeded historical data through rollback.
- Frontend verification includes actual request/error mapping behavior and owner UI success/error/duplicate flow;
  do not count source-string assertions alone as user-flow validation. Prefer existing tools without new dependencies.
- Backend: `cd apps/api && uv run ruff check . && uv run pytest` with an explicitly isolated `TEST_DATABASE_URL`.
- Frontend: `cd apps/web && npm run lint && node --test src/lib/*.test.mjs && npm run build`.
- Framework: `./devctl contract-validate SPEC-034`, task schema/DAG validation, `./devctl validate` and
  `npm run framework:qualify`; these are deterministic and need no external model calls.
- Repository: `git diff --check`, scoped diff review and credential-free artifacts. Record failures and unverified
  checks explicitly; do not claim success if isolated PostgreSQL or browser verification is unavailable.

## Change and verification record

- 2026-10-11 (Asia/Singapore): baseline tag created before edits; independent branch created; existing code,
  contracts and framework read; this five-file proposal prepared. Business code and database unchanged.
- Contract Freeze: pending user approval of spec/plan/tasks hashes.
- Implementation, migration execution, product tests and local acceptance: not started.
- Populate final commands/results, implementation SHAs, risks and concrete rollback commands in `review.md`
  before the final implementation commit; never mark remote CI/merge as complete for this local-only request.
