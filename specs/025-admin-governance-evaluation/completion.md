# M09 completion evidence

## Implemented

- Independent `admin:data`, `admin:model`, `admin:release`, and `admin:audit` capabilities at API boundaries.
- Immutable Agent Release lifecycle: draft, evaluated, staged, active, retired.
- Server-computed evaluation gate with persisted pass and failure evidence, artifact digest, dataset and threshold versions.
- Runtime provider/completion controls, monthly token/cost budgets, model pricing and activation-time fail-closed enforcement.
- Data-quality dashboard, privacy-bounded turn evidence, immutable replay and distinct read-only reruns without tool writes.

## Verified locally

- Backend 347/347; Web 74/74; Framework 89/89; qualification 42/42.
- Ruff and ESLint passed with no new errors; Next.js production build passed.
- UAT migration round trip: `20260915_0027 -> 20260915_0028 -> 20260915_0027 -> 20260915_0028`.
- Real API lifecycle proved failed-cost evidence persistence, pre-evaluation rejection, pass/stage/activate, kill-switch rejection and audited rollback. Existing task release assignments did not change.
- Chrome desktop and 390px verified Governance and Models; a real budget save was restored after the check. No horizontal overflow, page errors or console errors.
- All temporary profiles, releases, evaluations and UAT audit rows were removed.

## Rollback

Disable model completion if an emergency stop is needed, deploy the previous application revision, then explicitly downgrade the active migration chain to `20260915_0027`. User tasks, preferences, listings and recommendation evidence are not rolled back.
