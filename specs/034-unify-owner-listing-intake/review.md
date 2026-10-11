# SPEC-034 Local Implementation Review

## Retained acceptance environment — 2026-10-11

At the user's request, a separate Supabase/Auth/Storage/API/web environment now covers SPEC-034/035.
See [acceptance runbook](../../docs/runbooks/acceptance-spec-034-035.md) for accounts, fixtures, steps,
restart/stop and rollback. The original product source remains at `008554a`; changes in this acceptance
branch add only tooling and evidence. Real HTTP replay, changed-session-content conflict, exact duplicate,
invalid rent, cross-owner media denial and archived replay passed; connected browser publication passed.
Related regressions: 115 passed. Business data/configuration were not modified. No change to frozen
SPEC/plan/tasks, no new product item, push, merge or deployment; lifecycle remains REVIEW.

Status: LOCAL ACCEPTANCE PASS. Item 1 only; no remote CI, independent candidate review,
PR, merge or deployment. Lifecycle ends at REVIEW with no remote approval gate, not DONE.
The spec/plan/tasks are frozen proposal artifacts; their original status text is preserved.
Current approval and delivery evidence live in state.json and this record.

## Approval and Git traceability

- Human approval: “确认 SPEC-034，按方案实施第1项。” on 2026-10-11.
- Baseline SHA: `61944e8e4c4f7a3459bc6e8f4d2c427819f4de5a`.
- Annotated tag created before edits: `codex/baseline-owner-intake-20261011`.
- Branch: `feature/SPEC-034-unify-owner-listing-intake` (framework naming requirement).
- Planning commit: `f0151fc`; approval/freeze commit: `c854582`.
- Implementation commit: `881c260094e9d82a5b7701b0c8d0405282edf0a9` — `fix(owner-intake): unify normalized publication and durable replay`.
- Frozen digest: `15f4f020aa934a66f4ceecefe37dee0d937114ac1de802a7b905b8301a2062fc`.
- `main` and baseline tag remain at the original SHA. No push, remote PR, merge or deployment.

## Implemented changes

- Added bounded owner Pydantic inputs, partial drafts, field issues and publication results.
  Required facts: address, positive SGD monthly rent and rental mode; publication also requires
  an image owned by the caller in the same upload session. Unknown optional facts remain null.
  Invalid optional facts, unsupported enums, precision overflow and duplicate media IDs fail.
  Model readiness cannot override server validation. Missing title uses confirmed address.
- Removed direct core-entity creation from the owner route. The new owner service reuses
  `normalize_single_listing` unchanged, including its normalization metadata and provenance.
  Rental mode, lease evidence and explicit active/published actor/time share one transaction.
  The route handles authorization, transaction lifetime and bounded errors.
- Added `owner_listing_submissions`, ORM model and repository. Same owner/session and payload
  replays the stored receipt before checking already-attached media; changed payload returns 409.
  PostgreSQL transaction advisory locks, ordered media row locks and unique indexes coordinate
  independent connections. Core rows, observation, media links and receipt commit atomically.
- A new session with the same owner/source, all canonical facts and server media hash set returns
  the existing listing. It adds only a receipt, never another observation or media set. Different
  owners/sources, unit-identifying text, facts or media remain distinct. Archived listings are
  not republished. Replays, including duplicate replays, are explicitly historical results.
- Owner UI preserves upload identity for retries, shows field/conflict/duplicate/replay feedback,
  and disables mutation of completed tasks. Existing request fields remain compatible. Response
  media counts can describe existing inventory exceeding the per-request upload limit.
- Migration `20261011_0036` extends `20260915_0035`, adding only receipt storage, restrictive
  references, indexes and backend-only privileges. No historical rewrite or backfill.

## Validation evidence — 2026-10-11

Used installed Python 3.13 and existing Node dependencies. Product tests used local PostgreSQL 17.6
in disposable database `spec034_test_558a9a0bf8a2`. Owner tests additionally created a unique
`spec034_test_<uuid>` schema, ran the actual Alembic chain and dropped only that schema afterward.
They require explicit TEST_DATABASE_URL and never fall back to the application's database URL.

| Check | Final result |
| --- | --- |
| API `.venv/bin/ruff check .` | PASS, no errors |
| Ruff format check of 7 new/rewritten owner Python files | PASS |
| API `.venv/bin/pytest -q` with isolated DATABASE_URL/TEST_DATABASE_URL, APP_ENV=test | **460 passed**, 0 failed/skipped; includes 63 owner domain/PostgreSQL cases |
| Web `npm run lint` | PASS, 0 errors; 4 existing no-img-element warnings |
| Web `node --test src/lib/*.test.mjs` | **96 passed**, 0 failed; includes 13 executable owner client cases |
| Web `npm run build` | PASS, TypeScript and 14 static pages |
| `./devctl contract-validate SPEC-034` | PASS; 12 invariants / 16 scenarios; frozen digest unchanged |
| Task schema/DAG, state schema, changed-path scope | PASS using existing framework validators |
| `./devctl validate` / `npm run framework:qualify` | PASS; **42 qualification tests**, simulated providers only |
| `git diff --check` | PASS |
| Explicit Alembic upgrade to `20261011_0036` on disposable DB | PASS |
| Actual migration downgrade/upgrade with existing test core data | PASS; listings and observations preserved |
| Browser fixture using real owner component/client | PASS; boundary below |

Final backend suite has two dependency/configuration warnings: Starlette httpx TestClient deprecation
and Alembic legacy path separator. Frontend tests also report the existing module-type warning for
listing-evaluation.ts. During development, Ruff style violations and an ESLint-reserved test variable
were fixed. The >20-existing-media test initially violated the fixture's position uniqueness; assigning
unique fixture positions fixed it, followed by the full 460-pass rerun. No final failures remain.

### Acceptance traceability

| Contract | Executed evidence |
| --- | --- |
| INV-001; SCN-011/013 | PostgreSQL foreign/missing/wrong-session/used/video-only media cases; existing test_user_auth authentication and guest intake rejection |
| INV-002/008/010; SCN-001/002 | created listing facts/publication/media/search test for both modes; optional unknown persistence test |
| INV-003; SCN-003/004 | domain invalid-field matrix/readiness tests; HTTP owner-chat invalid/missing model proposal test |
| INV-004/005; SCN-005/006 | replay after commit/archive; price/media-order conflict; HTTP create/replay/conflict |
| INV-006; SCN-008/010 | canonical cross-session duplicate; distinct unit/mode/price/description/lease/media; owner/source isolation; canonical digest tests |
| INV-007; SCN-007/009 | two-connection PostgreSQL races for same operation and cross-session content; DB uniqueness tests |
| INV-007; SCN-012 | injected failures after normalization, attachment, receipt and before commit; no residual core/link writes; successful retry |
| INV-008; SCN-013 | invalid/missing/non-manual source writes nothing; accepted source-isolated user_import |
| INV-009; SCN-011 | request media order preserved; ownership/session enforced; duplicate media not attached |
| INV-005/010; SCN-014 | archived listing stays archived on replay/duplicate; replay copy makes no current-availability claim |
| INV-011; SCN-015 | bounded 422/409/503; private SQL absent; executable production client tests and browser interactions |
| INV-012; SCN-016 | additive migration roundtrip; all existing regressions; frozen digest, scope and Git checks |

### Browser evidence and limits

Used real OwnerListingIntake and owner-api.ts, bundled with installed React/Next tooling in a temporary
local harness. Authentication, saved-task and network boundaries used deterministic fixtures; UI
wrappers had a minimal fixture layout. No project dependency or harness was added to the product.

Executed create success/disabled controls, archived duplicate, changed-request conflict, invalid rent,
and lost response -> browser refresh -> retry. The fixture recorded two identical request payloads
with the same upload session and ordered media. Screenshot (test fixture, not production design):

`/Users/rookie/.codex/visualizations/2026/10/11/01a12a2d-c5b2-7df0-96ef-60fef8dc9666/spec034-owner-retry.jpg`

This is not live Supabase-auth/LLM end-to-end evidence. Backend HTTP/database behavior was separately
tested on actual PostgreSQL. No real model-provider calls or production writes. The temporary server
was stopped and the dedicated test database removed after verification.

## Migration limitation and reproducibility

Two Alembic heads already existed: legacy `20260903_0008` and `20260915_0035`. The latter now extends
to `20261011_0036`. Unqualified `alembic upgrade head` failed with the existing ambiguous-head error
on the disposable database; the exact revision upgrade then passed. Migration history is unchanged.

For a newly created disposable database, set SPEC034_TEST_DATABASE_URL to its SQLAlchemy PostgreSQL
URL. Validated commands from apps/api:

```sh
APP_ENV=test DATABASE_URL="$SPEC034_TEST_DATABASE_URL" .venv/bin/alembic upgrade 20261011_0036
APP_ENV=test DATABASE_URL="$SPEC034_TEST_DATABASE_URL" TEST_DATABASE_URL="$SPEC034_TEST_DATABASE_URL" FRONTEND_ORIGIN=http://localhost:3000 .venv/bin/pytest -q
```

No migration was applied to the data-bearing application database. Enabling this code there later
requires a separately authorized migration/deployment, outside this local delivery.

## Rollback

- Prefer `git revert 881c260094e9d82a5b7701b0c8d0405282edf0a9` for the implementation commit bound in state.json.
  The later evidence-only commit can remain as history. Do not reset --hard or force-push.
- No application database rollback is needed now. If revision 0036 is applied later, old code can
  coexist with the additive receipt table. Code revert does not undo database writes and restores
  the old behavior without the new retry/dedup guarantees.
- Only if deliberately removing the table later: back up receipts, stop publishers, verify current
  revision and run `alembic downgrade 20260915_0035` with the intended connection before removing
  the migration file. This deletes receipt/audit/idempotency data, while preserving core listings,
  observations and media. It was not run on application data.
- Inspect baseline without altering the checkout: `git show codex/baseline-owner-intake-20261011`.

## Scope boundary

Only approved BUILD-001, BUILD-002 and QA-001 implemented locally. Shared normalization, framework,
historical SPECs and architecture unchanged. No media storage/privacy migration, historical cleanup,
cross-source entity resolution, new worker, matching change or next optimization item. Local
self-review/tests do not constitute independent candidate approval, remote CI or deployment approval.
