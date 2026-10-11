# Manual acquisition in the retained acceptance environment — 2026-10-11

The user explicitly authorized enabling the existing 3101 acceptance sources and
a worker connected only to the acceptance database/private buckets. Schedules stay
off and the user creates collection jobs manually. Original business environment,
data and buckets must not change. No push, merge or deployment.

- Clean baseline `df5b9f4`; tag `codex/baseline-acceptance-acquisition-20261011`.
- Branch `codex/enable-acceptance-acquisition`.
- Root/web AGENTS.md, SPEC-014/030/031/033/035 and installed Next.js client guidance
  were consulted. This activates existing approved capabilities, not a new source
  or architecture. No migrations or new dependencies.

## Implementation

- Enable only the existing RentInSingapore and Hozuko rows. Preserve source
  configuration, intervals, limits and every schedule flag. Retired 99.co and the
  offline fixture remain disabled.
- Reuse `acquisition.worker.run_once(enqueue_scheduled=False)` in a dedicated
  acceptance process. Existing callers keep scheduling enabled by default. The
  acceptance loop never invokes workflow processing or guest cleanup and cannot
  enqueue scheduled jobs even if someone later checks the UI automation box.
- Validate exact local database host/port/name, storage host/port, bucket names,
  service credential ownership, runtime source and environment fingerprints. Run
  from the retained checkout with a minimal inherited environment and unique
  worker/application identity. Check both buckets are private without changing them.
- Register the process in the existing acceptance lifecycle. A persisted opt-in
  marker enables restart; scoped stop affects only this recorded worker PID.
- Preserve before-images and source flags. Disable restores flags/runtime source
  and retains jobs, evidence, media and accounts. Unknown edits fail closed.
- Browser verification found an existing offline sample with empty source snapshot:
  Jobs called `undefined.toUpperCase()` and crashed. Render `Executor not recorded`
  for missing/unknown executor metadata, with a regression test. No historical
  snapshot is filled in or replaced; valid executor labels remain unchanged.

## Verification

- 54 backend acquisition tests passed, including manual-only vs unchanged default
  scheduling, both approved adapters, acquisition acceptance, continuity and contracts.
  Tests used a disposable DB on port 55322, removed afterward.
- 20 acceptance-tool tests passed, including rejection of business DB/storage,
  foreign credentials and wrong buckets/runtime; prior updater tests still pass.
- 126 frontend tests, ESLint, Ruff/format and isolated Next.js/TypeScript build pass.
- Browser Sources displays both active sources and enabled manual buttons; schedules
  remain unchecked. Defaults are 20 items, 3000 ms; RIS 2 pages, Hozuko 1 sitemap.
  Jobs renders the unchanged pre-existing offline task after the display repair.
- Actual disable/re-enable and idempotent enable exercised. API, frontend and admin
  processes were not restarted. The separate worker heartbeat reports manual-only
  acquisition, DB 55322 and Storage 55321.
- No collection jobs were created, no real website collection was executed, and no
  staged item was approved or published. Live source responses remain to be observed
  when the user starts a task.

Credentials, process metadata, runtime backups, protected-data fingerprints, test
logs and screenshots stay in the external acceptance directory, outside Git.
