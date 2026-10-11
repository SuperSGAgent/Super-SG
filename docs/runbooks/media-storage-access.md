# SPEC-035 media storage and access

This release is local code and isolated verification only. Existing business files, records and running
`listing-media` / `acquisition-staging` buckets have **not** been migrated or reconfigured. Do not restart
Supabase to apply the checked-in TOML automatically. Runtime cutover requires separate authorization.

## Application contract

- New owner uploads use the shared backend Supabase adapter. Canonical media is private, 50 MiB,
  JPEG/PNG/WebP/HEIC/AVIF/MP4/WebM/QuickTime. Staging remains private, 20 MiB, existing image/HTML types.
- `POST /api/v1/media/read-urls` takes 1–100 distinct `{kind: "core" | "staged", id: UUID}` references.
  It rejects client-supplied paths, buckets, owner IDs and TTLs. The verified account and current database
  associations decide access. Denied/missing/unavailable entries all return `availability: unavailable`.
- An uploader with intake permission can read their own uploads. Reviewers can read linked core media
  and staged images, but cannot read another owner's unlinked uploads. Search users, including Guest,
  need published **and** active core listings. Raw HTML is never served by this endpoint.
- Grants last at most 300 seconds and responses use `Cache-Control: no-store`. Existing grants can remain
  valid for their remaining lifetime after archive/logout/revocation. This is not immediate revocation.
- Browsers retain grants in memory and clear them on account changes. Tasks, search caches and new
  recommendation snapshots retain media IDs. Legacy URL fields are ignored/scrubbed on read; no bulk
  rewrite of existing history occurs. Historical recommendations retain facts, ranking and scores.
- `/media` is no longer mounted; missing/legacy media has an unavailable state, with no public or source
  URL fallback. HEIC conversion, MIME sniffing/transcoding and virus scanning are outside this release.
- Storage upload and DB commit are separate operations. DB failure can leave a private orphan; it does
  not return a successful media ID. No automatic deletion is introduced.

Backend configuration remains `ACQUISITION_STORAGE_URL`, `ACQUISITION_STORAGE_SERVICE_KEY`,
`LISTING_MEDIA_BUCKET`, `ACQUISITION_STAGING_BUCKET`; `MEDIA_READ_URL_TTL_SECONDS` defaults to 300.
Service credentials must remain backend-only. The existing admin token boundary is unchanged.

## Read-only configuration check

Run from `apps/api` with the explicitly selected backend environment:

```sh
PYTHONPATH=src .venv/bin/python scripts/configure_media_storage.py
```

The default mode reads bucket metadata and Storage RLS metadata. A public bucket, size/MIME mismatch,
missing Storage schema, disabled RLS, privileged client role, or a permissive client policy fails the check.
The tool does not rewrite policies. Arbitrary/custom role policy designs need operator review and real
client probes; this report alone is not an access-test attestation. New policy management requires the
ADR/SPEC process. No `storage.objects` write or new RLS policy is part of this change.

After **separate runtime approval**, application of only the allowlisted bucket properties is explicit:

```sh
PYTHONPATH=src .venv/bin/python scripts/configure_media_storage.py --apply \
  --target-storage-url "$REVIEWED_STORAGE_URL" \
  --confirm-buckets listing-media acquisition-staging
```

The endpoint and both bucket names must exactly match the selected configuration. Existing buckets only;
this tool does not create buckets, grant access or delete objects. The two bucket changes are not atomic:
if one fails, rerun the check and resume the approved configuration. Never restore `public=true` as an
automatic rollback. MIME and size changes must preserve compatibility with existing media.

## Bounded legacy migration

Dry-run reads only explicitly selected `local_dev` records and registered files. Select an absolute root,
1–100 distinct media UUIDs, and a new manifest path outside Git. The manifest contains identities and paths,
not credentials or signed URLs; it is created with mode 0600 and should be retained as private audit evidence.

```sh
PYTHONPATH=src .venv/bin/python scripts/migrate_local_media.py \
  --root "$REVIEWED_MEDIA_ROOT" --ids "$MEDIA_ID_1" "$MEDIA_ID_2" \
  --output "$NEW_MANIFEST_PATH"
```

Review each `ready`, `not_local`, `invalid_source`, or `unavailable` entry. Dry-run performs no upload,
row update, bucket change or deletion. Missing/corrupt files, traversal, symlinks and invalid size/hash
block the affected entries. Never broaden a failed batch to all records automatically.

Only after **separate data-migration approval**:

```sh
PYTHONPATH=src .venv/bin/python scripts/migrate_local_media.py --apply \
  --root "$REVIEWED_MEDIA_ROOT" --manifest "$REVIEWED_MANIFEST_PATH" \
  --confirm-digest "$REVIEWED_MANIFEST_SHA256" \
  --target-storage-url "$REVIEWED_STORAGE_URL"
```

The manifest binds the database endpoint/name, schema, Storage URL, bucket, ordered entries and exact
before-images. Credentials are excluded. Each entry locks/rechecks its row, copies to an immutable legacy
key, downloads and verifies SHA-256/size, then commits only backend/bucket/path. Concurrent changes produce
`conflict`; interrupted batches can be replayed and verified as `already_migrated`. Original files, IDs,
ownership, upload sessions, listing links, hashes, order and SPEC-034 receipts remain unchanged.

```sh
PYTHONPATH=src .venv/bin/python scripts/migrate_local_media.py --inventory-orphans
```

This is a bounded read-only report of **possible** owner/legacy orphan paths. It is partial, can include
in-flight/uncommitted uploads, and is never deletion authorization. Acquisition namespaces are excluded.

## Future cutover order and rollback

1. Separately approve the target environment, private bucket configuration and reviewed migration batches.
2. Retain Git baseline, manifests and source files; arrange a maintenance window if legacy access must be
   interrupted. Check configuration and client policies before exposing the new application.
3. Apply private bucket properties and migrate needed legacy batches. Verify signed reads, public-path
   denial, anon/authenticated direct read/list/write denial, expiry, owner isolation and archive behavior.
4. Deploy approved API/UI together; test owner image/video upload and publish, browser/recommendation
   images, reviewer staging/drafts, history reload, logout, unavailable/retry and mobile layout.
5. Do not delete source files or candidate orphans as part of cutover.

For this local-only delivery, `git revert <SPEC-035 evidence-only commit>` followed by
`git revert de0eb9f` reverses this delivery while retaining history. The evidence-only commit is named
`docs(spec-035): record local acceptance and rollback`; revert it first because both commits update the
review/state documents. The implementation SHA is `de0eb9f895df6549a40c8d3553d7df5b36342fba`. The pre-item-2 tag is
`codex/baseline-media-access-20261011` at `829723cd0490fb7cb9a19ee655d649f419ea0d63`.
Use a new inspection/recovery branch from that tag to examine the previous state; do not reset the shared
checkout destructively. No business DB rollback is needed for this delivery because none was changed.

After a future runtime cutover, Git cannot undo files, bucket settings or data-pointer migrations. Keep
buckets private and pause affected media operations while repairing forward. Any approved pointer restore
must check each row still equals the manifest's migrated state, verify the retained original bytes, and
restore only the prior storage columns. The old public-serving application must not be re-exposed as a
shortcut. Rollback of copied objects is not deletion authorization.

## Verification reproduction

Use a newly created disposable PostgreSQL database and explicit test environment; never point these tests
at the application database. Apply existing migrations through `20261011_0036` (the repository also has an
older independent migration head). No schema migration is introduced by SPEC-035.

```sh
APP_ENV=test DATABASE_URL="$SPEC035_TEST_DATABASE_URL" .venv/bin/alembic upgrade 20261011_0036
APP_ENV=test DATABASE_URL="$SPEC035_TEST_DATABASE_URL" TEST_DATABASE_URL="$SPEC035_TEST_DATABASE_URL" \
  FRONTEND_ORIGIN=http://localhost:3000 .venv/bin/pytest -q
.venv/bin/ruff check .
```

Real Storage cases additionally require `TEST_STORAGE_URL`, `TEST_STORAGE_SERVICE_KEY`,
`TEST_STORAGE_ANON_KEY` and `TEST_STORAGE_JWT_SECRET`, supplied through a protected environment, never
printed or committed. They create only UUID-prefixed `spec035-test-*` buckets, use synthetic bytes and
cleanup in `finally`; business bucket metadata is read-only and checked unchanged. They do not create
Auth users or RLS policies. The test authenticated JWT is short-lived and synthetic.

Frontend checks (from `apps/web`): `node --test src/lib/*.test.mjs`, `npm run lint`, `npm run build`.
Browser acceptance uses the actual production media/client/owner/browse/review components with synthetic
API/auth boundaries, plus a real Supabase integration suite for storage authorization. The browser fixture
is not a production environment or a full connected identity-provider end-to-end test.
