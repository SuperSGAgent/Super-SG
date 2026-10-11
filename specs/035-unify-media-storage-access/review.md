# SPEC-035 local implementation and verification

## Approved visual-analysis repair — 2026-10-11

The user explicitly approved the diagnosed repair: only the isolated acceptance runtime selects
`qwen3-vl-plus`; add bounded error feedback/logs and correct video FPS placement. This narrow
post-acceptance repair supersedes the original plan's “retain current media analysis” restriction
only for those behaviors. The frozen spec/plan/tasks and their digest remain historical evidence;
this approval does not authorize the next optimization item or a new release/merge gate.

- Baseline: `5e34e0f`, annotated tag `codex/baseline-vision-analysis-20261011`.
- Independent branch: `codex/fix-vision-analysis`; initial working tree clean.
- Read root/web AGENTS.md, SPEC-012/034/035 and ADR-0001; installed Next client-component guide.
- Service owns visual provider calls and bounded Pydantic results; route retains auth/upload transaction.
- Add optional `analysis_error_code`; keep existing four analysis statuses and uploaded file on analysis failure.
- UI retains per-file status in new task snapshots; old tasks stay readable without inventing a result.
- Logs include safe model/type, HTTP status, allowlisted provider code, local error category and duration;
  no secrets, full URLs, raw provider bodies, media or exception text.
- Correct `fps` to the sibling of `video_url` per
  [official provider documentation](https://www.alibabacloud.com/help/en/model-studio/vision).
- Acceptance-only configuration and source snapshot backup/rollback; global model default unchanged.
- No schema changes, historical description backfill, business data/bucket/config changes, workers,
  push, merge, deployment or next item. Lifecycle stays REVIEW. Validation evidence follows below.

Validation completed on the repair candidate:

| Check | Result |
| --- | --- |
| Media analysis/access/PostgreSQL + owner domain/publication regressions | 151 passed, 0 failed/skipped; 2 existing dependency warnings |
| Acceptance apply/rollback/isolation guard tests | 4 passed |
| All web regression tests | 118 passed |
| API/tools Ruff, web ESLint, Next production build / TypeScript | PASS; build uses separate acceptance-only directory |
| Retained real Auth/API/Storage permission checks | 77 passed |
| Real browser synthetic PNG / MP4 upload | Both completed with nonempty Chinese descriptions, private previews, video decoded, reload preserved results |
| Real model_not_found fault injection | File saved, explicit UI warning, safe 404/model_not_found log; qwen3-vl-plus restored afterwards |
| Runtime rollback and reapply | Both actually executed; sources/config restored without DB/Storage writes |
| Existing acceptance media descriptions | All 13 unchanged by SHA-256 comparison |
| Business isolation | Configuration hashes and business container identities/start times unchanged |
| Contract / framework validation | Frozen digest unchanged; 42 qualification tests passed |

Only three new synthetic uploads and two new owner tasks were retained; no new listing publication.
The failure test's second task sync briefly returned `Failed to fetch`; after reload the uploaded file
and failure status remained available. This existing task-sync limitation was not hidden or broadened
into the vision repair. Model output correctly notes synthetic test content; semantic accuracy and
chat follow-up policy are not newly certified by this transport/status repair.
See the [updated runbook](../../docs/runbooks/acceptance-spec-034-035.md) for repeatable steps,
evidence paths and the required runtime-first, Git-second rollback sequence.

## Retained isolated acceptance environment — 2026-10-11

User authorized a separate local acceptance stack for SPEC-034/035. Baseline tag
`codex/baseline-acceptance-034-035-20261011` points to `008554a`; work proceeds on
`codex/acceptance-spec-034-035`. New tools and records only; production code and frozen contract unchanged.
See [acceptance runbook](../../docs/runbooks/acceptance-spec-034-035.md): independent Supabase project,
private buckets, synthetic accounts/media, retained frontends on 3100/3101 and API on 8100.
77 real HTTP/storage checks and 115 scoped regressions passed, plus private-bucket configuration and
separate Next production build. Connected browser login, image/video upload, publication and role
previews were verified. Original environment-file hashes and business container identities/start times
unchanged. No business migration, worker, push, merge, deployment or next optimization item.
Lifecycle remains REVIEW; retained test resources are intentional under the latest user instruction.

Status: user-approved contract implemented and locally verified; local Git delivery only. Framework
lifecycle remains REVIEW with no READY_FOR_HUMAN_REVIEW gate: no remote CI, independent candidate review,
merge or deployment is claimed. This replaces the historical planning-only review record.

## Authorization and Git baseline

The user explicitly approved SPEC-035 and authorized implementation, checks, changelog and local commits.
The user explicitly excluded existing business data migration, running business bucket changes, push,
merge, deployment and the next optimization item. These exclusions were maintained.

- Branch: `feature/SPEC-035-unify-media-storage-access` (existing repository task-schema convention).
- Baseline tag: `codex/baseline-media-access-20261011`.
- Baseline SHA: `829723cd0490fb7cb9a19ee655d649f419ea0d63`, including SPEC-034 implementation `881c260`.
- Planning commit: `e0785d5`; approval/freeze commit: `541eb36`.
- Frozen spec/plan/tasks digest remains `6d269398dc2de41fa26d73445721a132cbbba569251ca7429a789e13fdda18c9`.
- Root/web AGENTS.md, applicable SPECs and ADR-0001 were followed. No framework, auth model, historical
  SPEC, application schema migration, Storage RLS policy or infrastructure change was introduced.

## Changes

1. Extracted the existing Supabase transport into a shared adapter with an acquisition compatibility seam.
   Every operation rechecks private bucket configuration; paths, signature origin/target, TTLs, timeouts
   and error content are bounded. Owner uploads now write private objects and commit metadata before
   returning an ID. Blocking upload/analysis/database work runs outside the async request event loop.
2. Added typed media-ID read requests, database queries and a service-level permission matrix. Own uploads,
   published/active renter media and reviewer staging/linked media follow the frozen rules. Raw HTML,
   unknown backend/bucket, public buckets and unavailable objects fail closed. Removed the public static
   mount and stopped search/admin public or durable signed URL generation.
3. Added reusable protected image/video rendering, batched grants, expiry refresh, bounded error retries
   and account-scoped memory cache. Updated owner, search/chat, browse/gallery and admin review surfaces.
   Media IDs cross persistence boundaries; owner/renter task state and frontend caches drop legacy URL
   fields. Historical recommendation references rehydrate from listing IDs without changing scores/facts.
4. Added default-read-only configuration and bounded legacy migration tools plus a cutover/rollback
   runbook. Manifests bind database/schema/Storage target and row before-images; source paths use safe file
   descriptor traversal, bytes are verified after copy, and only storage columns are conditionally changed.
   Resume preserves IDs, ownership, ordering and SPEC-034 replay. Orphan inventory is partial/read-only.
5. Canonical TOML configuration is private, 50 MiB and the owner MIME union plus AVIF. Staging stays private
   with its prior 20 MiB/types. The old public snapshot writer exits without writing new local media.

The running business buckets and existing business rows/files were not changed. Editing TOML does not
complete a runtime privacy cutover. Existing legacy files can display unavailable until separately
approved migration/configuration/deployment; there is no public fallback.

## Verification

| Check | Result |
| --- | --- |
| API Ruff, full source/scripts/tests | PASS |
| New/rewritten media Python formatting | PASS |
| API full pytest suite, explicit disposable PostgreSQL DB | **512 passed**, 0 failed/skipped |
| Real local Supabase Storage integration | **3 passed** within the 512; only UUID test buckets/synthetic bytes |
| Web executable/static regression tests | **107 passed**, 0 failed/skipped |
| Web ESLint | PASS, 0 errors/warnings |
| Next.js production build | PASS, TypeScript and 14 static pages |
| Frozen contract validation | PASS, 13 invariants / 15 scenarios, unchanged digest |
| Task schema/DAG, state schema and framework qualification | PASS; **42 qualification tests** |
| Git whitespace / changed-path inspection | PASS; one documented test-only allowlist correction |
| Browser production-component fixture | PASS, detailed boundary below |

Backend uses Python 3.13 and disposable `spec035_test_<uuid>` databases. Existing Alembic revision
`20261011_0036` is explicitly applied; the repository's older separate head is not modified. Test-specific
schemas/databases are dropped afterward. No test falls back to a business database URL for media integration.
Storage tests create only new `spec035-test-<uuid>-core/staging` buckets, clean them in finally, and read-only
compare business bucket metadata before/after; it remained identical. Synthetic authenticated JWTs do not
create Auth users. No paid model/API calls were made.

Known pre-existing notices: Starlette httpx TestClient deprecation, Alembic legacy path separator, and
Node's module-type warning for listing-evaluation.ts. These are not new test failures.

Development checks caught and repaired a REST-vs-SDK bucket-field naming mismatch, stale private-bucket
caching, old renter-task URLs at read time, a legacy preview assertion and test fixture/style issues.
Final results above are after repair. Configuration and migration real integrations were exercised again
when their assertions were strengthened; broad checks were rerun after material code changes.

### Contract traceability

| Contract / scenarios | Executed evidence |
| --- | --- |
| INV-001/003/004; SCN-003/004/005 | Principal permission matrix, own/other/unlinked/reviewer/Guest cases; archived listing stops fresh grants; staging image-only; bounded request IDs and rejected extra fields |
| INV-002/009; SCN-006 | Real private core/staging: public URL denied, anon/authenticated reads/listing/writes denied, signed read succeeds, tampered/expired links fail; missing object fails; /media returns 404 |
| INV-005/006; SCN-001/002/010 | Auth before upload analysis/storage; MIME/name/stream size/empty checks; actual 21 MiB video, HEIC/AVIF/WebM/QuickTime writes; private metadata transaction failure and unavailable storage |
| INV-004/008; SCN-007/008/009 | Production client batch/dedup/expiry/manual refresh/inflight account-change tests; task persistence/read scrubbing; historical media rehydration preserves score; browser refresh/logout/failure |
| INV-007/010; SCN-013 | SPEC-034 full regression incl. concurrency/replay; existing acquisition promotion regressions; actual staging-to-core copy; legacy migration preserves publish replay |
| INV-011; SCN-011/012 | PostgreSQL dry-run/apply/resume/conflict/wrong-target/hash/failure cases; symlink/traversal/missing source blocks; real Storage legacy copy verification before row update; retained originals; bounded orphan report |
| INV-012; SCN-014 | Configuration mismatch/RLS/client bypass/policy checks; real test bucket public fail-close and explicit private apply; unchanged business bucket metadata |
| INV-013; SCN-015 | Frozen digest and Git boundary; browser owner/browse/admin/image/video/mobile acceptance; no next item or runtime cutover |

### Browser acceptance and limits

Bundled the actual ProtectedMedia, media-api, owner component/client, browse/search client, task cache,
admin inventory and acquisition-review components with installed React/Next tooling in a temporary local
fixture. Auth/API boundaries and UI wrappers were synthetic; production CSS was included. This is browser
interaction evidence plus separate real backend/Storage integration, not a full connected production E2E.

Verified: owner history image recovery; file chooser upload of a synthetic PNG, immediate preview,
follow-up and publication success/disabled publish; browser reload requests fresh grants; renter card and
in-app gallery; reviewer staging card/evidence and canonical draft detail; real decoded synthetic video;
short-lifetime renewal; broken image produces one automatic retry then stable unavailable state; logout
removes all old image elements and account switch obtains a fresh grant; denied media leaves text usable.
At 390×844, owner, browse and video document scroll width equals client width (390); unavailable card
renders no nested button. Temporary browser viewport override and fixture server are cleaned up afterward.

### Scope accounting

Production paths are within the approved task scopes. One necessary test-only correction was made outside
the enumerated QA allowlist: `apps/web/src/lib/listing-photo-experience.test.mjs` asserted the replaced
`media.previewUrl` implementation. Its one assertion now checks staged ProtectedMedia by ID; the other
regressions are unchanged. This is a maintenance correction required by the approved behavior, not a
product/architecture extension. It is recorded explicitly instead of silently editing frozen tasks.yaml.
No other scope exception is intended.

## Runbook and rollback

See [media-storage-access.md](../../docs/runbooks/media-storage-access.md) for read-only configuration checks,
reviewed manifest commands, separate runtime authorization, cutover ordering, test reproduction and limits.

For this local-only implementation, use `git revert <evidence-only commit>` followed by `git revert de0eb9f` to
undo the implementation while retaining audit history. Inspect/recover the pre-item-2 version on a new
branch from `codex/baseline-media-access-20261011`; do not use destructive reset or force push. Existing
business DB/storage need no rollback because they were not changed. After any future runtime cutover,
keep buckets private and use the manifest-aware recovery procedure; Git cannot undo copied objects or
storage-pointer changes, and public access is not the default fallback.

## Final local verification record

- Frozen contract and state schema validated; framework qualification: 42/42.
- Changed-path audit found only the test assertion exception documented above.
- Final API lint/format, web lint/build/tests and git diff --check passed.
- Cleanup verified: zero remaining SPEC-035 disposable databases or Storage buckets. Browser test tab,
  viewport override and local fixture server were closed/reset.
- Implementation commit: `de0eb9f895df6549a40c8d3553d7df5b36342fba` (`feat(spec-035): unify private media storage and authorized access`).
- The following `docs(spec-035): record local acceptance and rollback` commit changes only this review,
  state evidence and the runbook. Revert that evidence commit first, then `de0eb9f`, to avoid overlapping
  documentation conflicts. Planning/approval commits and the item-1 baseline remain available.
