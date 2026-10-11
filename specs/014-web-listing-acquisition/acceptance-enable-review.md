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

## Shichengzufang contact repair — 2026-10-11

User authorization: retain the landlord's phone, WhatsApp and WeChat when acquiring
Shichengzufang listings. This repairs SPEC-014 INV-007/012 within the retained
acceptance environment. It does not change SPEC-030/031's no-contact policy for
RentInSingapore/Hozuko. No schema, architecture, dependencies or permission grants.

- Clean baseline `78555a6`; tag `codex/baseline-shicheng-contacts-20261011`;
  branch `codex/fix-shicheng-contacts-20261011`. Root/web AGENTS, SPEC-014/033/035,
  and installed Next.js client/server guidance were checked.
- The current page's WhatsApp anchor displays only `WhatsApp`; v5 interpreted this
  label as both phone and WhatsApp and ignored `tel:`. Current WeChat markup uses
  `data-contact-method=wechat` rather than the legacy class. The previous global
  scan could select a related ad. The referenced stored revision actually retained
  WeChat but had `WhatsApp` in both telephone fields.
- Parser v6 reads validated `tel:` / `wa.me` / `api.whatsapp.com/send` targets and
  WeChat clipboard/method markers, scoped to the current details card. Legacy
  explicit contact markers remain supported; absent phone is not fabricated from
  WhatsApp. No links are followed or contact actions performed.
- Contacts stay in immutable `acquisition_contacts`; title/description/address/tags
  are cleaned before fact extraction, AI context or promotion. No raw contact
  values are added to job events, material diffs or ordinary review responses.
- The unchanged shortcut now checks both parser version and restricted contact
  snapshot. New collection creates a new immutable revision after parser/contact
  changes (including removal), while identical repeats remain idempotent. Existing
  rows are not modified or backfilled. Parser-only/contact-only revisions do not
  create material review changes unless the public content itself changes.
- A separate typed, revision-pinned GET endpoint requires `listing:acquire` and
  returns `Cache-Control: private, no-store`. Renter, review-only and data-only
  roles cannot read it. Review evidence reveals contacts only on request, with
  hide/error/empty/legacy-version states. Switching selected revisions resets UI
  state. Old job replay reports that a new task is needed after the parser upgrade.
- `contact_update.py` journals runtime before-images and the one owned acceptance
  source configuration; checks credentials, exact DB55322/Storage55321, file/config
  drift and idle jobs; changes only parserVersion v5→v6; restarts retained services
  with manual-only worker. Rollback restores runtime/config and retains all data.
  Unknown changes and active/paused jobs block it; interrupted transitions resume.

Validation:

- 110 backend acquisition/contact regressions; one actual PostgreSQL test exercises
  four immutable versions, contact-only change/removal, idempotency, revision/item
  binding, public projection isolation and immutability. Disposable test DB removed.
- 33 acceptance-tool tests including apply/rollback/retry/interrupted update, drift
  rejection, job-idle guard and existing source/isolation regressions. Temporary DB
  removed. 16 frontend API tests pass; targeted ESLint and Ruff pass; new Python
  files pass formatter; isolated TypeScript/Next.js production build passes.
  Framework validation and all 42 qualification tests pass.
- Read-only reparse of stored raw evidence for source 161476 identifies distinct
  numeric phone/WhatsApp and WeChat; public payload excludes those values. No
  historical reparse result is saved and no real acquisition task is started.
- Actual 8100 API returns the synthetic contact fields only with the admin token;
  anonymous request is rejected. Browser 3101 Review → Review evidence → 查看联系方式
  displays the three distinct fields, hides and reopens correctly. A synthetic
  `CONTACT ACCEPTANCE - synthetic room` fixture is retained in staging for review;
  it is not approved/published. Its completed offline job uses the already-disabled
  acceptance fixture source, never the live crawl worker.
- Before/after fixture checks preserve all 4 existing jobs, 228 items, 229 revisions,
  226 contacts, 229 listings, 377 listing_media rows and 229 observations. All three
  live-source schedules remain off. Business configuration/container isolation
  checks pass; no business DB/bucket/config writes, history backfill, push, merge or
  deployment.

Private runtime evidence stays outside Git: `contact-repair-before/manifest.json`,
`contact-verification-before.json`, `contact-fixture.json`, `contact-admin-verified.png`,
`logs/contact-build.log`. Fixture contacts committed with tests are synthetic.
