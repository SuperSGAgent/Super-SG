# M10 completion evidence

## Implemented

- Server-authoritative `shadow → canary → production → completed` lifecycle with no phase skipping or browser-supplied deployment identity.
- Exact authorized-task scope, stable SHA-256 assignment, task-pin precedence and one-running-rollout enforcement.
- Offline Golden evaluation prerequisite and phase-local gates for success, structured output, tool success, safety, unsupported claims and P95 latency.
- Privacy-bounded online observations with model, release, latency, token and error evidence; no raw prompts, messages or outputs.
- Shadow output isolation, M09 runtime-control/budget enforcement, deterministic activation and user-data-preserving rollback.
- Governance UI for starting, observing, advancing and rolling back an integrated release campaign.

## Verified locally

- Backend 351/351; Web 76/76; Framework 89/89; qualification 42/42.
- Ruff and ESLint passed with no new errors; Next.js production build passed.
- UAT migration round trip: `20260915_0028 → 20260915_0029 → 20260915_0028 → 20260915_0029`.
- Real PostgreSQL phase-window verification accepted exactly 10 new observations in each of shadow, canary and production; earlier-phase evidence was excluded.
- Full rollout and explicit rollback paths were exercised; target activation and baseline restoration preserved user data. All temporary M10 records were removed.
- Chrome performed a real Governance refresh. Offline mode surfaced a bounded failure without clearing the page, and the next online refresh recovered. Desktop and 390px layouts had no horizontal overflow, page errors or console errors.

## Rollback

Use the rollout rollback endpoint first. If application rollback is required, stop affected services, deploy the previous application SHA and explicitly downgrade the active migration chain to `20260915_0028`. M10 rollout evidence tables are removed; user tasks, preferences, listings, shortlists and acquisition history are unchanged.
