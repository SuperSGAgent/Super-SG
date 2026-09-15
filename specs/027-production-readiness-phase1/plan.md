# Production readiness phase 1 plan

1. Separate liveness from fail-closed database and migration readiness.
2. Persist acquisition and route worker heartbeats and expose stale authoritative leases.
3. Add an administrator-only status card without exposing secret values.
4. Document deploy, rollback, alert and backup/restore procedures.
5. Prove migration round trip, isolated restore, service restart and Chrome recovery.
6. Deliver through protected GitHub CI and re-verify from formal `main`.
