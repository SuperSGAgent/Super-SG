# SPEC-020 implementation plan

1. Add domain phases, transitions, tool definitions, and bounded errors.
2. Add workflow run/event/tool-run tables on the active Alembic chain.
3. Integrate one workflow run with each authoritative rental chat turn.
4. Persist phase and tool events transactionally.
5. Add owner-scoped read and SSE replay endpoints.
6. Add lease/retry/stale-result/cancel repository and Worker consumption.
7. Prove idempotency, permission, budget, recovery, cancellation, and revision fences.
8. Complete local migration, API, process, CORS, and protected-PR delivery.
