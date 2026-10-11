# Acceptance navigation repair — 2026-10-11

The user requested access to the existing acquisition administrator workspace and
confirmed that the missing entry is on `http://127.0.0.1:3100/rentals`.
This is a shell-navigation repair under SPEC-007, retaining SPEC-014/025/028's
administrator and user API boundaries. It does not implement account-based admin
login or grant the reviewer password session any additional permissions.

- Clean baseline: `e7e5ff8`.
- Baseline tag: `codex/baseline-acceptance-admin-entry-20261011`.
- Independent branch: `codex/fix-acceptance-admin-entry`.
- Root/web AGENTS.md and installed Next.js environment-variable guidance read.
- Plan: show an explicit, responsive link to the separate administrator workspace
  only when a public acceptance URL is configured; default remains absent.
- The public frontend receives a URL only, never the administrator token. Opening
  a new tab preserves the user's rental workspace. Existing API authorization is
  unchanged. No sources, schedules, workers, DB records or buckets are changed.
- Only the retained 3100 source and its local environment file are synchronized,
  with private hash-checked before/after copies and a rollback command.
- No business configuration changes, push, merge, deployment or next work item.

## Verification

- Existing frontend regressions: 125 passed; ESLint passed.
- Isolated Next.js/TypeScript production build: passed, 14 static pages. The build
  used acceptance settings without the new navigation flag, verifying default-off
  compilation without reading or writing business environment files.
- Ruff and changed-file format checks passed; Git whitespace checks passed.
- Browser: 390 px and 1280 px show the top entry with no horizontal overflow.
  Clicking opens the 3101 acquisition page in a new tab and preserves the original
  rental conversation. Original role and API boundaries remain unchanged.
- Actual rollback removes the entry; reapply restores it through Next dev reload.
  API and administrator processes are not restarted. Private backups stay outside
  Git in `admin-entry-before/` under the acceptance directory.
- HTTP acquisition access: missing token 401, reviewer sources 200, collector
  drafts 403. Public web configuration changes only by adding the navigation URL;
  backend config, admin web config/source, and backend authorization source hashes
  remain unchanged. Business isolation check passed.
- No new regression test was added for this low-impact navigation-only change;
  existing regression checks plus actual responsive navigation/rollback cover it.

Screenshots and verification metadata are retained in the acceptance directory as
`admin-entry-mobile.png`, `admin-entry-desktop.png`, `admin-entry-current.png`, and
`admin-entry-verification.json`. This local verification is not remote CI or a
production deployment. The sources remain disabled and the acquisition worker is
not running; displaying the link does not start collection.
