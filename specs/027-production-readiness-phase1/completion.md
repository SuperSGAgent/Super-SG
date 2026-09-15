# Production readiness phase 1 completion evidence

## Implemented

- Public `/ready` separated from `/health`, with fail-closed PostgreSQL and exact migration checks.
- Administrator-only operational evidence for deployed SHA, queues, stale leases, rollout activity and configuration presence without secret values.
- Durable, replica-safe acquisition and route worker heartbeats with 15-second writes and a 45-second freshness gate.
- Governance UI status card for database, queue, worker and capability state.
- Production runbook covering launch gates, deploy, rollback, alerts, privacy, provider outage and isolated backup restoration.

## Verified locally

- Backend 355/355; Web 77/77; Framework 89/89; qualification 42/42.
- Ruff and ESLint passed with no new errors; Next.js production build passed.
- UAT migration round trip: `20260915_0029 → 20260915_0030 → 20260915_0029 → 20260915_0030`.
- Custom-format backup checksum passed. An isolated restore reproduced revision `20260915_0030`, 213 listings and 4 user tasks, then the drill database and dump were removed.
- A deliberately stale Route Worker heartbeat changed operational status to `attention_required`; a supervised restart restored `ready` within three seconds.
- Authenticated operations status returned 200; an unauthenticated request returned 401. Both required workers were fresh and active/stale queue counts were zero.
- Chrome performed a real Refresh on Governance. Desktop content and a 390px viewport showed readiness and both workers, with no horizontal overflow, page errors or console errors.

## Explicit launch blocker

The local environment has storage and LLM configuration but no OneMap Route Token. Route capability therefore remains explicitly disabled. A commercial production launch still requires operator-approved production infrastructure, secret-manager references and a real target-environment provider smoke test; no paid service or credential was provisioned by this change.

## Rollback

Deploy the prior application SHA and explicitly downgrade `20260915_0030 → 20260915_0029`. User, listing, acquisition, workflow and governance data are unchanged.
