# SPEC-019 Implementation Plan

1. Add canonical preference schemas and deterministic patch application with exact evidence and removal checks.
2. Extend `user_tasks` with protected preference state/revision/turn sequence and add append-only accepted rental turns.
3. Add an owner-scoped service that prepares bounded canonical context, handles lazy legacy migration, applies patches under a row lock and replays idempotent turns.
4. Change rental chat to accept one authoritative turn, ask the M02 runtime for a patch, and commit only validated backend state.
5. Derive frontend constraints from the canonical response; create stable message IDs and stop sending the browser's full condition snapshot.
6. Restore accepted server turns and canonical preferences on task reload while retaining browser cache as a fallback.
7. Prove deterministic domain behavior, service ownership/idempotency/concurrency, migration round-trip, real local API, full suites and live service health.

M03 does not add asynchronous tools, SSE, candidate search, POI, commute or recommendation logic.
