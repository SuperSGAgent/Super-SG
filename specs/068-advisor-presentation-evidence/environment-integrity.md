# Environment integrity audit (baseline, not SPEC-068 implementation)

Audited baseline main ec2d5d0 after recoverable old-worktree cleanup.

## Verified

- Tracked source equals origin/main; Git connectivity check succeeds. Unreachable
  historical objects were retained, not pruned or misreported as corruption.
- 209 tracked Markdown files: no unresolved local Markdown link destinations in
  the audit. Historical SPECs and runtime evidence are retained as referenced history.
- Python dependency compatibility and root/Web npm dependency trees pass.
- Complete Backend1465 and separate PostgreSQL Contacts7 pass on explicit isolated
  acceptance databases; serving database is not the test target.
- Web156, framework89, qualification42, framework validation, Ruff and ESLint pass.
- Fresh Next.js production build and TypeScript succeed in a private isolated
  source snapshot using existing locked dependencies; the running .next was not rebuilt.
- Current Python/test caches and unused Turbopack build cache moved to recoverable
  Trash; isolated build snapshot also removed from the active validation directory.
  Running .next/server, static assets, BUILD_ID, dependencies and local config retained.
- No schema migration, model/default change, scope expansion or credential deletion.

One existing Starlette/httpx deprecation warning remains; passing suites are not
proof of future dependency compatibility or general adviser intelligence.

## Documentation correction in this PR

README incorrectly described a newer framework and provider roles while the checked-in
configuration, freeze and guide consistently select V0.3.13. README now links to the
actual authority instead of duplicating drifting routing assertions. Generic fresh
checkout3000/8000 commands are distinguished from the preserved operator3300/8300
instance. Merge authority/configuration is unchanged. SPEC-068 remains prepared only.

## Retained by design

Shared Git common-root and required Supabase project/storage; active dependencies and
production assets; local environment files; source evidence/backups; all user history;
archived uncommitted source; versioned historical specifications. These are not caches.
The operator index and archive restoration manifest are outside tracked project source.
Moving artifacts into Trash is reversible and does not claim immediate space recovery.
