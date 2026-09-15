# SPEC-027 — Production readiness phase 1

## Scope

Add the minimum fail-closed operational controls required before a commercial deployment: dependency readiness, durable worker liveness, an administrator status surface, and a verified database backup/restore procedure. This phase does not provision production infrastructure, buy a provider plan, or install a new telemetry platform.

## Invariants

- `/health` is process liveness. `/ready` is dependency readiness and returns 503 unless PostgreSQL is reachable and the exact application migration head is active.
- Public readiness responses contain only bounded check states. Git SHA, queue counts, provider configuration presence and worker identities are restricted to `admin:audit`.
- Acquisition and route workers write durable heartbeats at most once every 15 seconds. A required worker is operational only when its latest heartbeat is healthy and no older than 45 seconds.
- Queue health is derived from authoritative PostgreSQL leases. A running job with an expired lease is stale and makes the administrator status require attention.
- Capability status reports only whether required configuration is present. It never returns tokens, keys, connection strings or secret references.
- Optional provider absence does not make the base API unready. The relevant capability remains disabled and its product path must fail explicitly rather than fabricate a result.
- Backup readiness cannot be inferred from application configuration. Production launch requires an encrypted backup no older than 24 hours, a checksum, and a successful isolated restore drill.
- Initial launch objectives are RPO ≤24 hours and RTO ≤4 hours. Changing them requires an explicit operational decision and updated runbook evidence.

## Alert thresholds

- Page when `/ready` fails three consecutive checks within five minutes.
- Page immediately when a required worker heartbeat is older than 45 seconds or any active lease is stale.
- Warn at 80% and block at 100% of configured monthly model budgets.
- Page when the newest verified backup is older than 24 hours or the last restore drill is older than 30 days.

## Rollback

Deploy the prior application SHA and explicitly downgrade `20260915_0030 → 20260915_0029`. The heartbeat table is removed; user, listing, acquisition, workflow and governance data are unchanged.
