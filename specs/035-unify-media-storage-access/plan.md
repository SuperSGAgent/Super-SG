# SPEC-035 Plan

Status: BUILDING_READY package for Human Contract Freeze; implementation remains unauthorized.

## Baseline, authorization and rules

- Request: prepare item 2 (media storage/access), on item 1 commits, with a baseline tag and isolated branch;
  obtain SPEC approval before implementation. No push, merge or deployment.
- Clean baseline: `829723c` (SPEC-034 final evidence), containing implementation `881c260`.
- Annotated tag created before edits: `codex/baseline-media-access-20261011`.
- Branch: `feature/SPEC-035-unify-media-storage-access`. Repository task schema requires feature/SPEC-NNN;
  no framework change is used to accommodate a branch name.
- Read root AGENTS.md, apps/web/AGENTS.md, ADR-0001, relevant SPEC-014/015/017/028/034 and existing code.
  SPEC-001/012/027 compatibility remains in force; no extraction, search or release-policy redesign.
- Framework 0.3.13: exactly five SPEC artifacts; spec/plan/tasks freeze together. State remains PLANNING
  with CONTRACT_FREEZE_REQUIRED and no contract_freeze until the user confirms this completed package.
- No subagents, billable provider dispatch or independent candidate review occurred during preparation.

## Findings from the current checkout

| Evidence | Finding and implication |
| --- | --- |
| routes/owner_listing.py upload_media | Writes bytes under MEDIA_ROOT, saves local_dev metadata and returns /media URL; not the acquisition storage path |
| main.py | Mounts MEDIA_ROOT through unprotected StaticFiles; knowing a path bypasses media ownership/publication checks |
| acquisition/storage.py | Existing Supabase put/copy/sign adapter can be reused; currently coupled to AcquisitionError/StoredObject |
| supabase/config.toml | staging private, canonical listing-media public; formal bucket 20 MiB/image-only vs owner 50 MiB/images+videos |
| services/search.py _media_for | Constructs local /media or Storage public URLs without per-media read grants |
| acquisition/routes.py | Admin preview signing implemented directly in route loops, including canonical objects; local_dev rows not handled consistently |
| services/recommendations.py | Saves complete response_payload; simply introducing signed URLs into search would persist expiring bearer capabilities |
| owner-listing-intake.tsx / task cache | Saves preview URL in durable task state; old URLs need a safe read-time compatibility path |
| listing_media schema | Has ID, ownership/session, listing, backend/bucket/path/hash/size; older acquisition rows may have NULL owner/backend |
| scripts/import_public_media_snapshot.py | An additional local_dev writer; guard against creating new local storage records instead of extending its scraping behavior |

Findings are code/configuration evidence, not claims about the current live buckets or existing file counts.
No business data, credentials, real media contents or running bucket settings were inspected/changed.

## Proposed implementation

### 1. Shared storage and private configuration

Add a narrow shared storage adapter (`api/storage.py`) and typed media contracts. Reuse current Supabase
HTTP transport, put/copy/sign semantics with bounded errors; keep `acquisition/storage.py` as a compatible
adapter/re-export seam so existing workers do not need a redesign. Validate bucket/path boundaries,
encode paths, bound timeouts, and do not trust arbitrary absolute signed URLs returned by an unexpected host.
Existing acquisition error behavior is preserved through explicit translation.

Keep existing backend-only ACQUISITION_STORAGE_URL/SERVICE_KEY as compatible configuration; using it for
both producer paths does not require renaming secrets. Add bounded signed-URL lifetime configuration with
maximum 300 seconds. `listing-media` becomes private, allows the existing owner MIME union plus AVIF,
and supports 50 MiB; staging remains private with its current 20 MiB and MIME set.

Provide `configure_media_storage.py` with read-only check default and explicit apply mode. Use the official
Storage API to inspect/apply only listed bucket properties; do not edit storage system tables. Report
unknown/broad user access policies rather than claiming private=true alone proves isolation. Tests must
exercise anon/authenticated direct reads/listing/writes as well as signed reads. Broad existing grants are
an actionable failed configuration check, not permission to silently rewrite RLS.

No new RLS policy is proposed. ADR-0001 requires a separate ADR before introducing policy management;
if actual implementation needs that, return with a concrete SPEC delta/ADR rather than changing policy
under this contract. Application schema fields suffice: no Alembic schema migration is currently planned.
Object relocation is a separately audited data operation, not a DDL migration.

### 2. Unified upload service

Move upload persistence out of the FastAPI route to `services/media.py`, with DB queries in
`persistence/media.py` and Pydantic DTOs/errors in `domain/media.py`. Authenticate before reading/analyzing
bytes; cap streamed request size at MEDIA_MAX_BYTES without relying only on Content-Length. Enforce
allowlisted types, safe server-generated object keys, server SHA and actual size. Store object first,
then commit ListingMedia; expose an ID only after commit. Do not label Storage and DB as one transaction.

Use immutable names scoped to the operation/asset, not original filenames or client paths. Never upsert
across user assets. Private objects orphaned by DB failure are reported by dry-run inventory, not deleted
automatically. Existing media analysis is retained with its current size limit; no new provider behavior.
Disable the legacy public-snapshot script's local file write path with a clear migration/unsupported-path
message; do not add scraping or run that script in this task.

Remove the public static mount and its startup directory creation. Keep MEDIA_ROOT only as an explicit
legacy migration input. Owner publication service, fingerprint, receipts and database entity logic from
SPEC-034 remain unchanged unless a narrow interface seam is strictly required and covered by regressions.

### 3. Central read authorization by ID

Proposed API: `POST /api/v1/media/read-urls` accepts 1..100 deduplicated references of `{kind: core|staged,
id: UUID}`. It accepts no bucket, path, URL, user ID or requested lifetime. Verify JWT using the existing
security module, then apply the SPEC authorization matrix in the service against current PostgreSQL rows.
`listing:review` grants staged and associated canonical review access; it does not grant all unattached
owner uploads. Existing registered intake and Guest search permissions are reused.

Return per-reference `{kind, id, url, expires_at, availability}` for authorized available media;
unauthorized/missing resources use the same generic unavailable result with no target metadata. Invalid
JWT is 401; malformed/oversized batches are 422. Known infrastructure faults have bounded retryable
errors; no raw upstream body. Responses containing grants are Cache-Control: no-store. Never sign raw HTML.
Unknown backend/bucket and local_dev before migration return unavailable. NULL backend is accepted only
for the existing canonical Supabase bucket, with no inferred owner access.

Use one policy service for owner, search/browse/recommendation and admin previews. The stable listing-media
DTO gains media_id and a non-durable reference; url becomes optional/nullable rather than a public fallback.
Browser byte requests use the returned short-lived URLs, so normal img/video loading does not require
putting bearer account tokens in URLs or custom headers. Signed endpoints continue to support video ranges
via Storage; verify this with the actual isolated runtime.

### 4. Presentation, expiry and historical compatibility

Add a small `media-api.ts` client and reusable protected media component/hook with in-memory grants keyed
by authenticated subject and media ID. Batch/deduplicate visible requests, refresh before expiry or once
on load failure, then show an explicit retry/unavailable state. Bound retries; clear grants on logout or
subject change; late responses from the previous account must not update the new account's view.

Update only media rendering in owner intake, browse/details, result cards, rental chat and acquisition
review/core-listing screens. Preserve media_scope and source attribution. No match/rank/filter changes.
Store IDs and descriptive metadata in task/cache/search snapshots, never the component's signed URL state.
Admin API response shapes are extended with stable staged/core IDs as needed, then use the same policy.

Handle old task/snapshot payloads at a presentation boundary: owner media already has IDs; recommendations
can be rehydrated from each bound listing ID's current media rows. Preserve old ordering/scores/business
facts. Discard old public paths for rendering; do not sign/fetch arbitrary URLs from persisted user JSON.
If an older record cannot be resolved, show unavailable. No bulk rewrite of historical conversations.
Restrict any task-state sanitation to the documented owner media/preview fields, not unrelated JSON.

### 5. Legacy data migration and operational cutover

Add `migrate_local_media.py` backed by service functions, default dry-run. Select a bounded explicit batch
of database local_dev records; resolve paths under the supplied root and reject escaping/symlink inputs.
Read and compare bytes to stored size/SHA; record missing/corrupt/skipped items. Build a versioned manifest
with media IDs, old/new locations, expected metadata and digest; exclude credentials/URLs/tokens.

Apply requires explicit target identity, approved manifest digest and bounded IDs. Copy valid bytes using
deterministic destination keys; on existing destination verify bytes/hash, not mere HEAD existence. Verify
target content, then update only backend/bucket/path with expected-old-value conditions in a per-row
transaction. If the row changed or verification failed, keep original pointer. Interruption can resume.
Never modify upload/session/owner/listing/hash/position/media IDs, core history or SPEC-034 receipts.
Original files and manifests remain; no auto-delete. No real business apply is part of implementation.

Future deployment order (documented, not executed here): inventory/backup -> verify private storage and
credentials -> stop media writers for cutover -> run separately approved migration -> verify identities/
bytes and access matrix -> release matching backend/frontend -> close/verify old public paths and caches
-> resume writers. Missing/corrupt records require an explicit accepted exception before cutover; they
remain unavailable instead of weakening permissions. Check upload traffic and active readers in staging
before a real cutover. Do not claim privacy for bytes already downloaded or cached outside our control.

## Evidence for platform assumptions

Reviewed official Supabase documentation on 2026-10-11:

- Private buckets require controlled reads; signed URLs provide time-limited access. Public buckets bypass
  retrieval checks: [bucket access models](https://supabase.com/docs/guides/storage/buckets/fundamentals).
- Backend service credentials bypass RLS and must remain secret; client grants must be tested independently:
  [Storage access control](https://supabase.com/docs/guides/storage/security/access-control).
- Storage owner metadata alone is not the application's authorization policy:
  [ownership](https://supabase.com/docs/guides/storage/security/ownership).

The 300-second lifetime and role matrix are proposed product choices, not inferred Supabase defaults.

## Executable DAG and checks

BUILD-001 shared storage/private config -> BUILD-002 upload/access/history services -> BUILD-003 media UI
-> BUILD-004 legacy migration tools -> QA-001 full isolated acceptance and local delivery evidence.
This dependency order serializes database-affecting work. No provider dispatch before Contract Freeze.
Read installed Next documentation before frontend implementation, as required by apps/web/AGENTS.md.

- Backend: ruff; full pytest with explicit disposable DATABASE_URL and TEST_DATABASE_URL; SQL/transaction
  failure cases; ownership/role matrix; two-account isolation; byte/hash/path migration safety; existing
  owner/acquisition/auth/search/recommendation regressions.
- Storage: isolated Supabase test project/instance or demonstrably isolated buckets and database fixtures
  with no business bucket mutation. Real private/public endpoint, signed expiry, direct user access,
  upload MIME/size and video-range checks; HTTP mocks alone do not qualify access-control acceptance.
  If local isolation cannot be established, preserve work and mark these checks unverified rather than
  testing destructively on shared buckets. Do not create a production/cloud resource.
- Frontend: lint, executable API/component tests, production build; browser upload/reload/expiry/logout,
  renter and admin role flows, error handling and 390px layout. Synthetic photos/videos only.
- Migration: dry-run byte-for-byte no-change proof; isolated copy/verify/update/resume/conflict tests;
  record manifest rollback limitations and prove SPEC-034 identity/replay unchanged.
- Framework: contract-validate, schema/DAG/state, validate, framework:qualify; scoped diff and no secrets.
- Record real commands/results, local commit SHAs, skipped checks and limitations in review.md/state.json.
  Stop at local REVIEW; do not claim remote CI, independent approval, merged DONE or production readiness.

## Rollback and limits

Planning rollback: revert the SPEC-035 planning-only commit; baseline tag retains all item 1 work.
After implementation, use scoped Git revert with a tested matching client/server version; do not reset
another tool's changes. Keep buckets private and originals/manifests intact. Reverting to old code that
requires public URLs causes media unavailability; do not restore public access automatically to hide it.
A deliberate data-pointer restoration uses the migration manifest and expected-current guards, preserving
IDs and original files; it does not magically restore authenticated local serving. Git does not reverse
Storage configuration or bytes. No database schema downgrade is planned.

## Preparation record

2026-10-11: clean SPEC-034 final commit verified; baseline tag/branch created before artifacts; relevant
rules/contracts and read/write/display paths inspected; this proposal prepared. Business code, active
services, application database, buckets and real media untouched. Approval is pending.
