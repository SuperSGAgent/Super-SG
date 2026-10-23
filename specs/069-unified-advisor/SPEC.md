# SPEC069: one rental conversation controller

Status: implementation, not delivered or qualified.

## Authorization and change from SPEC066/068
User4377 explicitly requests retirement of the old conversation path and retention
of the new controller. This supersedes the old per-task ENGINE rollout boundary,
not model membership, production release activation or quality/operational gates.
Keep OneMap, stored data, historical replies, default provider/model and role rights.
No new vendor, billing integration, microservice or autonomous contact.

## Target contract
- Every current task-based rental-chat request executes one model-led conversation
  loop, including environment-default Qwen tasks. No regex extraction/recovery or
  fixed questionnaire may run as a parallel/fallback conversation controller.
- Model/release selection remains separate from engine selection. Personal model
  credentials stay authorized only for the original owner/task. Stored release
  snapshots remain immutable; never label an unqualified release production passed.
- Keep typed business actions, shared context, atomic state commit, ownership,
  original revision/lease fences, idempotency, bounded calls, source evidence and
  controlled failed-turn recovery. Never guess place/route failure without a call.
- Preserve supported native and structured-JSON transports as transports of the SAME
  controller, not independent semantic routers. Qualify actual endpoint behavior.
- Retire the stateless messages-only legacy chat protocol explicitly; current Web
  already sends task/message/revision. Return an actionable upgrade error without
  making a model call or modifying state. Do not create anonymous implicit tasks.
- Preserve historical typed JSON, migration/audit documentation and domain contracts
  still used by non-chat APIs; delete dead production controller code only after
  reference analysis. Historical tests remain in Git; replace obsolete endpoint
  contracts with modern behavior tests, not skipped or weakened failure assertions.
- Preserve operational bounds and record calls/usage/latency for ordinary and member
  endpoints separately. New defaults need an explicit bounded conversation policy;
  legacy extraction-only shadow/canary evaluation is not an agent qualification.
  Such configured rollouts fail explicitly before model/state execution; their
  separate full-turn migration must not be silently skipped or counted as measured.

## Sequence and acceptance
1. Freeze user4372 raw reply/proposal/recovery/state/tool evidence and current live
   baseline. Establish code/endpoint/transport dependency map and rollback backup.
2. Replace chat selection with one controller; remove old reachable controller and
   dependent dead rendering/extraction entry points. Keep unrelated business APIs.
3. Test original exploratory request (cheap AND convenient single room, no exact
   place), genuine place queries, mixed question/update, no-op, corrections, resets,
   ordinary/member model scoping, missing capability, model/provider failures,
   retry/replay, owner/version/lease fences and strict response compatibility.
4. Complete backend/contacts/Web/lint/build and fresh ordinary-model and member-model
   journeys. Freeze independent ordinary-user journeys before execution, preserve all
   first failures; repair cohorts become development evidence. No blanket switching
   because transport is schema-valid. Do not lower operational acceptance thresholds.
5. Exact-head CI/protected merge/data-preserving3300 delivery only after required
   actual-default-endpoint acceptance. Confirm current Web uses new controller for
   ordinary tasks, model remains Qwen, original member scope unchanged, all original
   user task/history/data preserved. Retain original failed conversation unchanged.

If endpoint quality/availability blocks qualification, keep source isolated and
report concrete failed gates; do not silently re-enable old code or bypass checks.
