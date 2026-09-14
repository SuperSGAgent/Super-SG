# SPEC-019 — Authoritative Rental Preference State

## Status

- Product status: **M03 COMPLETED**
- Architecture: FastAPI modular monolith; PostgreSQL authority; model proposes patches only
- Risk: **R2 — conversation races or model omissions can corrupt renter requirements**

## Objective

Move rental preferences from a browser-carried full snapshot to an owner-scoped, revisioned PostgreSQL state. The language model may propose typed `set`, `remove`, and clarification operations grounded in the current user message. Deterministic backend code validates and atomically applies them. Accepted turns are append-only and idempotent.

## Invariants

- **INV-019-001:** `UserTask.preference_state` and `preference_revision` are authoritative; cached or generic task-state constraints are presentation data only.
- **INV-019-002:** Omitted fields never change. `remove` requires explicit current-message evidence. A newer `set` replaces only its named field.
- **INV-019-003:** Every operation and clarification references the current `client_message_id` and an exact bounded quote from the current user message.
- **INV-019-004:** A patch is accepted only against its exact base revision. Concurrent stale writes return a stable conflict and leave state unchanged.
- **INV-019-005:** `(task_id, client_message_id)` is unique. An identical retry returns the stored accepted response without another model call or state mutation; reusing the ID for different input is rejected.
- **INV-019-006:** The task is loaded by both ID and authenticated owner. A foreign task is indistinguishable from a missing task.
- **INV-019-007:** Model context begins with canonical confirmed state and pending clarifications, then includes only bounded recent accepted turns. Browser-supplied history cannot override canonical state.
- **INV-019-008:** Accepted turns record the user message, validated patch, resulting state, assistant reply, actual model, release and fallback usage. Provider-private state and hidden reasoning are never stored.
- **INV-019-009:** Existing `find_home` tasks migrate lazily from their persisted display snapshot without deleting messages. Legacy values are marked as migrated evidence; subsequent changes use normal message evidence.
- **INV-019-010:** Release changes preserve canonical preference state because state is independent of model/profile configuration.
- **INV-019-011:** Generic `user_tasks` updates cannot write authoritative preference columns.
- **INV-019-012:** M03 does not execute search, tools, POI, route enrichment or autonomous actions.

## API Contract

The authoritative request contains `task_id`, a stable client-generated `client_message_id`, `base_preference_revision`, and one bounded user `message`. Legacy message arrays remain a temporary compatibility path only when the authoritative fields are absent.

The model output contains natural-language reply/profile plus a strict patch:

```json
{
  "schema_version": "1",
  "base_revision": 4,
  "operations": [
    {
      "op": "set",
      "field": "budget.max_monthly_sgd",
      "value": 1000,
      "strength": "hard",
      "source_message_id": "msg-5",
      "evidence_text": "最多 1000"
    }
  ],
  "clarifications": []
}
```

The response returns the server revision, canonical state, derived legacy-compatible constraints, accepted message ID, replay flag, actual model/release and deterministic readiness.

## Supported Preference Fields

Budget, bedrooms, household occupants and commute minutes are bounded numeric values. Rental mode, priority, property type and media requirement use closed enums. Move-in uses a typed date window. Area, school, workplace, MRT, lease, furnishing, amenities and policy preferences are bounded text values. Adding a field requires a schema change and tests; models cannot invent field names.

## Compatibility and Rollback

Existing task `state`, cache and message rendering remain available during migration. The new frontend uses canonical responses and never submits a full constraint snapshot to rental chat. If rollback is required, deploy the previous app and downgrade `0022` to `0021`; legacy task-state snapshots remain intact because M03 never deletes them.

## Acceptance

1. Omission retains prior values; explicit set/remove changes only its field with provenance.
2. Ambiguous input produces a clarification without inventing a confirmed value.
3. Duplicate identical requests replay; reused IDs and stale revisions fail without mutation.
4. Two-tab concurrent writes permit at most one commit at the shared base revision.
5. Refresh/cross-page restore uses canonical values and accepted server turns.
6. Foreign users cannot read or mutate the task through task or chat endpoints.
7. A model Release switch changes no preference value.
8. Old tasks migrate without losing persisted chat history.

## Non-goals

- M04 workflow phases, tool runs, SSE event persistence or worker recovery.
- M05 catalog projection, PostGIS search, eligibility or ranking.
- POI, commute, recommendation or ordinary-user model selection.
