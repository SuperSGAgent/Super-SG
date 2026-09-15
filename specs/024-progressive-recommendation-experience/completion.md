# M08 completion evidence

## Scope delivered

- The first validated preference starts a backend search without waiting for a completed questionnaire or a model readiness flag.
- Every displayed recommendation is stored as an immutable snapshot bound to the task, workflow run, preference revision, catalog revision, rule/score versions, observation IDs, and generation time.
- The backend groups up to five candidates into confirmed matches and needs-confirmation candidates, with deterministic satisfied facts, trade-offs, unknowns, route evidence, disclosures, and next-question planning.
- Relaxations are explicit proposals only. Small budgets round upward to a genuinely higher S$50 boundary; accepting a proposal creates a later user message rather than mutating preferences in the browser.
- The browser restores the current revision-bound snapshot from the server, keeps the previous complete cards while a new turn runs, and atomically replaces them after acceptance.
- Opaque trusted identity-provider subjects receive a stable internal shortlist UUID, preserving saved-listing behavior without weakening authenticated ownership.

## Database and migration

- Active UAT database: `spec014_review_uat`.
- Migration round trip verified: `20260914_0026 → 20260915_0027 → 20260914_0026 → 20260915_0027`.
- Test tasks, workflow runs, recommendation snapshots, turns, and shortlist entries were deleted after UAT. Four pre-existing user tasks and 213 public listings remain.

## Automated gates

- Backend: 339/339 tests; Ruff passed.
- Web: 72/72 regression tests; ESLint reported zero errors and four pre-existing `<img>` performance warnings; Next.js production build passed.
- Framework: 89/89 tests; qualification: 42/42; SPEC-001 dry-run passed.

## Real API and browser evidence

- A real model/API task accepted an initial S$2,000 budget, replayed the same client message idempotently, and replaced the snapshot when the budget changed to S$2,200 and then S$100. Current-snapshot reads returned only the task's latest preference revision.
- A later provider response was malformed and returned `LLM.MALFORMED_RESPONSE`/502. The failed turns created no accepted preference revision and the UI restored the previous authoritative snapshot; no fabricated recommendation was shown.
- Chrome restored a server-side S$100 snapshot, displayed four confirmed and one needs-confirmation candidate, and retained those cards with a loading indicator during a rapid follow-up. The low-budget S$100 → S$150 upward relaxation is covered by the zero-result backend contract and is not shown while candidates exist.
- Chrome navigated to the full evidence view, displayed snapshot bindings and candidate warnings, and successfully added and removed a shortlist item under the local opaque authenticated subject.
- Desktop and 390px layouts were exercised. At 390px, document width equaled viewport width, keyboard focus reached an actionable constraint-details control, and fresh-tab page/console error collections were empty. Full-page screenshots were captured for both viewports.

## Rollback

Stop the API/Web processes, deploy the previous application revision, and downgrade only the verified active migration chain to `20260914_0026`. Recommendation snapshots are derived, revision-bound records; removing the M08 table does not change authoritative preferences, public listing facts, M07 route caches, or shortlist data.

## Remaining operational risk

The configured model provider can occasionally return malformed structured output. M03/M04 fail closed and M08 preserves the previous snapshot, but provider/release quality and malformed-response rate should be surfaced and gated in M09/M10 evaluation rather than hidden with permissive parsing.

## Protected delivery

Protected delivery is tracked in PR #96. Completion requires all required checks to pass and the exact reviewed head to merge into `main` without bypassing branch protection.
