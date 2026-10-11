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

## Restore the missing Shichengzufang source — 2026-10-11

The user explicitly requested restoring Shichengzufang after read-only comparison
proved the acceptance seed omitted the original primary source. Original job
`629d3b07-526e-44b2-9aa8-aa31efb35d4b` observed 214 listings (213 after deduplication)
in a 24-hour window. SPEC-033 retained this adapter; it was not retired.

- Baseline `a827cb7`; tag `codex/baseline-acceptance-shicheng-source-20261011`.
- Branch `codex/restore-acceptance-shicheng-source`.
- This is a correction within SPEC-014/033 and the authorized acceptance scope.
  No adapter, collection algorithm, frontend, schema, infrastructure or business
  environment changes. Existing scheduler bypass and private-storage guards stay.
- Acceptance `enable` now ensures the missing source before enabling all three
  approved adapters. Its public configuration matches the original source:
  root discovery URL, adapter 1.1.0, parser shichengzufang-html-v5, HTTP, 250 ms,
  and no item/page caps. Original watermarks, jobs and listings are not copied.
- A private journal records source ownership and the previous acquisition rollback
  file before insertion. The existing rollback baseline gains the new source's
  disabled state. Retries reuse its UUID; unknown source/configuration edits fail
  closed. Fresh initialization leaves it disabled until worker opt-in.
- `disable-shicheng` disables only this source, refuses active tasks, and retains
  its identity, jobs and evidence. Global disable/re-enable includes all three.

Validation:

- 41 tests passed: 13 PostgreSQL source-repair regressions in a disposable database
  on 55322, 10 isolation-guard tests, and 18 existing adapter/manual-worker tests.
  The temporary database was removed after testing.
- Ruff, format check, Python bytecode compilation and `git diff --check` passed.
  No frontend source or dependencies changed; no new frontend build was needed.
- Browser Sources shows all three active sources. Shichengzufang retains the root
  URL, blank safety limits, 250 ms interval, latest-24-hour window and unchecked
  scheduler. The manual action is enabled; no action was submitted.
- Actual source-only disable/re-enable and repeated enable passed, retaining one
  source identity. API/web/admin/acquisition PIDs were unchanged; worker healthy.
- Original acceptance listings, media, tasks, jobs and items have unchanged row
  hashes. Other source rows, backend/frontend env files, runtime marker, business
  config hashes and business container identities/start times are unchanged.
- No new collection job, real-site crawl, approval or publication was performed.
  Source counts on a new live run remain for the user's manual verification.

Retained evidence: `shicheng-repair-before.json`, `shicheng-source-before.json`,
`shicheng-source-verification.json`, `shicheng-source-enabled.png` and
`logs/shicheng-source-tests.log`, all outside Git in the acceptance directory.
