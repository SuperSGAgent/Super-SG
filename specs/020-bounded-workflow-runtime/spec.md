# SPEC-020 — Bounded rental workflow runtime

Status: COMPLETE

## Purpose

Add one durable, auditable workflow runtime for rental-assistant turns. PostgreSQL
remains authoritative. The model may propose structured actions, but only the
orchestrator may authorize and execute a registered tool.

## Scope

- Explicit phases: understanding, validating, querying, clarifying or enriching,
  comparing, responding, and a terminal state.
- Durable workflow runs, append-only events, and tool runs.
- Per-turn time and tool-call budgets.
- Owner-scoped run/event reads and administrator job control.
- Persisted SSE replay by monotonically increasing event sequence.
- Lease-based async tool execution with bounded retries and terminal failed queue.
- Preference-revision fences for all async results.
- Integration with the authoritative rental preference turn from SPEC-019.

## Contracts

### Run identity and idempotency

- `(task_id, client_message_id)` identifies one run.
- The request hash must match on retries. Reusing the identifier with different
  content is rejected.
- A live lease prevents concurrent execution. An expired lease may be reclaimed
  without creating a second run.
- A completed accepted turn is replayed from the SPEC-019 response payload.

### Phase transitions

Only transitions declared in the domain state machine are allowed. A phase change
and its event are committed in the same transaction. Terminal runs cannot return
to a non-terminal phase.

### Tool authorization

Each tool declares:

- a stable name and version;
- allowed phases;
- required permission;
- a strict Pydantic parameter schema;
- synchronous or asynchronous execution;
- timeout and retry bounds.

Unknown tools, disallowed phases, missing permissions, malformed parameters,
exhausted call budgets, and expired time budgets are rejected before execution.
The first production tool is `preferences.apply_patch`; later modules register
search and enrichment tools without changing this authorization boundary.

### Async results

Every async tool run stores the task preference revision it was created for.
Completion locks both the tool run and task. If the task revision changed, the
result becomes `stale`, emits an event, and never updates current workflow output.

### Events and SSE

- Events are append-only and uniquely ordered per run.
- SSE accepts `Last-Event-ID` or an `after` query value and replays stored events.
- Event payloads contain bounded operational metadata, not provider secrets or
  full user messages.
- A reconnect reads PostgreSQL; correctness never depends on an in-memory stream.

### Worker and cancellation

- Async work is claimed with a lease.
- Expired running work is reclaimable.
- Retryable failures use bounded attempts and `available_at`; exhausted failures
  remain queryable as terminal `failed` records.
- Administrators may cancel queued, retryable, or running work. A running worker
  must observe cancellation before committing its result.

## Compatibility

- The existing synchronous rental-chat response remains available.
- It additionally exposes `workflow_run_id`.
- Legacy one-shot Browse filtering remains outside the authoritative workflow.
- Existing accepted turns and old tasks remain readable.

## Acceptance

- Duplicate submission cannot create duplicate tool effects.
- A stale async result cannot overwrite a newer preference revision.
- Unknown tools and unauthorized arguments are rejected.
- Event replay resumes strictly after the supplied sequence.
- A reclaimed lease reuses the same run/tool-run identity.
- Admin cancellation prevents result commit.
- Process interruption leaves durable state that can be resumed or inspected.

## Non-goals

- Candidate-search quality changes (M05).
- POI or route provider integration (M06/M07).
- Autonomous multi-agent execution.
- A second workflow framework or state store.
