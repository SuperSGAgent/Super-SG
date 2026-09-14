# SPEC-019 Completion Record

## Delivered

- PostgreSQL-backed `PreferenceState`, monotonic `preference_revision`, and accepted-turn sequence on owner-scoped `user_tasks`.
- Append-only `rental_preference_turns` records with unique client message IDs, request hashes, validated patches, resulting state, reply, actual model, Release, and fallback usage.
- Strict typed patch domain with closed fields, bounded values, exact current-message evidence, explicit removal markers, clarification handling, and grounded profile changes.
- Two-phase service flow: prepare canonical context without holding a database transaction during model I/O, then re-lock and atomically validate/commit.
- Separate versionable `preference_patch` protocol prompt under the authorized `rental_intake` runtime role; the one-shot Browse filter retains the legacy snapshot protocol.
- Frontend sends one user message, a stable `client_message_id`, and the last server revision. A transport retry reuses the same request identity.
- Task reload prefers accepted server turns and canonical projected constraints; browser task state remains a presentation/cache fallback only.
- Lazy projection of legacy task constraints without deleting legacy messages or silently persisting a migration before the next accepted turn.

## Proof

- Domain/service focused tests cover omission, set, explicit remove, clarification, profile grounding, legacy migration, exact replay, message-ID reuse, stale revision, foreign ownership, atomic state update, and append-only turn creation.
- Real PostgreSQL UAT proved: one accepted write at a shared base revision, stale-tab rejection, exact retry replay, reused-ID rejection, foreign-owner 404, and generic snapshot updates unable to overwrite the authoritative budget.
- Real API + configured model proved: task creation, patch generation, revision 1 commit, identical replay, stale revision 409, two-message restore, and foreign-owner 404.
- Existing four local tasks retain their legacy messages and project 4/1/2/3 canonical constraints respectively; no task or listing was deleted.
- Alembic round trip `0021 → 0022 → 0021 → 0022` passed on the running UAT database.

## Rollback

Deploy the previous application and downgrade the verified active migration chain from `20260914_0022` to `20260913_0021`. The generic `user_tasks.state` snapshots and legacy messages remain available. Downgrade removes authoritative turns/state, so it is appropriate only before production reliance or with an explicit export/retention decision.

## Deferred to M04+

Workflow phases, tool runs, SSE event persistence, candidate search orchestration, POI/commute enrichment, ranking, and proactive question planning remain out of scope.
