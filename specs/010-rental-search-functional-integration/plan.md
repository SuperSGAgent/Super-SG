# SPEC-010 Plan

Status: BUILDING_READY — prototype reuse audited; Human Contract Freeze required.

The implementation seed is the pre-SPEC branch `feature/functional-vertical-slice` at `9cccbdf0a36b19b71231414b0a78695151a46f66`. It is integrated as a reviewed seed on the SPEC-010 branch, not merged directly. The seed is limited to the search endpoint, persisted active-listing/latest-observation read path, deterministic screening response, Intake API call, sessionStorage handoff, Results consumption, auth permission, tests, and documentation listed in the frozen scope.

Execution DAG: `BUILD-001 -> QA-001 -> REVIEW-001`.

`BUILD-001` is the bounded integration task. It may correct defects in the seed required by the frozen Contract, but must not expand scope. `QA-001` runs backend tests including a supported PostgreSQL environment, frontend lint/TypeScript/build, Framework validation/tests, and diff checks. `REVIEW-001` is independent review of the exact frozen candidate. No provider is dispatched merely to rewrite the already audited seed; provider counters must record zero new implementation dispatches unless a later Human decision explicitly changes that authorization.

Required validation commands:

- `npm run framework:qualify`
- `uv run pytest -q` in `apps/api` with `TEST_DATABASE_URL` pointing to a real supported PostgreSQL test database
- `npm run lint` in `apps/web`
- `npx tsc --noEmit` and `npm run build` in `apps/web`
- `git diff --check`
