# Milestone 0 evidence (in progress)

- User accepted all six guide defaults on 2026-10-19.
- Baseline origin/main: 696a135; clean new feature worktree.
- Business checkout: ecc6a41 on feature/SPEC-036-rental-constraint-fidelity.
- Live ports: business 3000/8000; retained acceptance 3100/3101/8100 and 3200/8200.
- API 8000 /health: 200; /ready: 503, database=ok / migration=mismatch.
- Launcher DB: 127.0.0.1:54322/spec014_review_uat; recorded 20260915_0035.
- Deployed readiness code expects obsolete 20260915_0031.
- Existing graph: duplicate legacy 20260903_0008 plus active 20261011_0036.
- Extension placement inspected in business DB: postgis/public, pg_trgm/public.
- No business DB/config/bucket write and no service restart performed during preflight.

Checks and PR/main verification will be appended only after observed execution.

## Observed local checks

- Readiness behavior: 11 passed (exact head, stale/extra/empty revisions, outage
  redaction, fork rejection and liveness independence).
- Full backend: 835 passed + contact suite 7 passed = 842, no skips. Strict test
  guards require two distinct named disposable databases on isolated port 55322.
- Added complete release migration roundtrip: 2 passed, fresh databases for public
  and extensions layouts, upgrade 0036 / downgrade 0035 / re-upgrade 0036.
- Ruff: passed. Web regressions: 135 passed. ESLint and production build passed.
- Framework validation/test/qualification passed; qualification 42 tests.
- Production audit baseline: PyJWT 2.13.0 vulnerabilities, Next 16.3.5 critical,
  sharp/source-map-js high. PyJWT locked 2.15.1, Next/config pinned 16.4.2 and
  affected transitives updated. Python and Web production audits now clean.
- Isolated serving worktree: super-sg-phase-ab; Web/API 3300/8300, independent
  disposable PostgreSQL port 56332. /health and /ready both 200 after graph fix.
- Public and extensions whole-chain upgrade and 0036 boundary roundtrip passed.

Browser, PR terminal checks and formal-main verification are still pending.

## Chrome / actual served release

- Browser automation skill used, managed Chromium tab super-sg-phase-ab.
- Real click: concierge → Browse listings; browse issued POST 8300/api/v1/listings/search
  and received 200, correctly rendered intentionally empty inventory.
- 390px viewport: document width 390px, no horizontal overflow.
- Fresh page errors and error-level console: empty. Network script and search 200.
- Dedicated API running from edited worktree; health/ready 200.
- This smoke checks M0 dependency/serving integrity, not Phase A conversational
  quality or real transport. Those golden cases remain pending in their stages.
