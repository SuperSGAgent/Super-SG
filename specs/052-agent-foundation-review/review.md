# First batch observed local review — delivery gates separate

## Frozen local checks

- Complete backend1046passed=1039general+7contacts, no skips, logsfoundation-frozen-backend.log/foundation-frozen-contacts.log. New schema legacy/default/downgrade test uses actual PostgreSQL in one rollback-owned UUID schema; both full-head public/extensions migration roundtrips pass. Pure/service gates cover unknown/partial/nonboolean/known failures and shadow-vs-canary scope. Ruff passed. One existing Starlette/httpx deprecation warning remains.
- Web151passed, ESLint and actual4000/9000-env production build passed. Framework89/qualification42/validate and SPEC001dryrun passed. Dependencies unchanged.
- Actual browser UAT found that an unknown tool quality initially also emitted a misleading below95%failure. Corrected it to the missing-measurement reason only and reran the complete1046suite. No tests or safeguards weakened.

## Isolated deployment and fixtures

Edited `super-sg-agent-foundation-review`, API9000/Web4000, separate `phase_ab_foundation_uat`56332 copied read-only from independent formal main0040 then migrated0041. No workers or external Providers enabled. Existing main3300/8300 and original3000/8000 unchanged during local proof.

Operator tokens are explicit **local test fixtures**, not altered user roles: foundation has its own issuer/audience/signingkey. Anonymous401, ordinary fixture403, release fixture200 on rollout AdminAPI; foundation privileged fixture is rejected by main401. No trust key/permission changed in main or original. Credentials/env stay ignored/private600; no OneMap key loaded into this test stack.

Seeded two clearly labelled `SPEC052 NOT_LIVE_PROVIDER` staged/nondefault releases, one synthetic owned task, a canary restricted to that task, ten controlled format-success observations withNULL tool/safety/grounding. These are **not live model calls or measured agent quality**. No release activated and no external request made.

Actual Chrome fills reason and clicks Advancegate: HTTP409 `ROLLOUT.GATE_FAILED execution_quality_unmeasured`; actual PG/API retain canary phase, ten unmeasured samples, quality rates/countsNULL. Authorized observationGET200 preservesNULL/audit; GETscope/health/ready/bothCORS/PIDcheckout verified. The error is handled visibly. ManualRefresh retrieves recomputed metrics; the existing card does not automatically refresh its JSON after a rejected action, a UI follow-up, not a bypass of the server gate.

Desktop1440 screenshot30812e2a-9907-4b23-847a-5579fef7c00a.png inspected (explanatory text/form); mobile canary screenshotee9cd86e-9b23-40de-aa12-b06efea50a51.png inspected separately. Mobile document390==viewport390. Pageerrors[]; console contains exactly the intended business409 from the tested rejection, not an uncaught-page or unexpected server failure. API GETs200. Local private evidencefoundation-live-gate-proof.json/foundation-auth-proof.json/foundation-network.json.

## Remaining review

This fixes fake positive measurements, not the complete intelligence improvement loop. A real target-run terminal-tool/result-quality evaluator is not implemented; canary/production may correctly remain blocked. Strategy selection, no-op/control cost/revision separation and cross-task memory remain separate work. User confirmed renter interests over transactions; second memory question is pending. SPEC051 lifestyle sources/criteria remain tracked, not implemented.

Existing Admin client `NEXT_PUBLIC_API_TOKEN` is a local-UAT fixture mechanism, not a production operator-identity solution. Before production, review session-based Admin authorization/proxy and remove shared browser-bundled authority; this batch did not disable auth or silently change live scopes. The separate test trust domain above prevents this test fixture from authorizing another stack.

No PR/CI/merge/main activation is claimed by this local review; those require independent final-head terminal checks and postmerge evidence.
