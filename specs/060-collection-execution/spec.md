# SPEC-060 — Collection plan execution recovery

## Problem and scope

The full-inventory acceptance environment restored a Shicheng source configured
for parser v5 while the installed adapter requires v6. New jobs therefore fail
before enqueueing. The environment also omitted the acquisition consumer. Live acceptance exposed a third restored-state defect: the acquisition event identity was behind the retained maximum ID (1 versus 668).
Repair the existing acquisition pipeline; do not redesign Super intelligence.

## Contracts

- Newly created manual and scheduled jobs resolve adapter/parser versions from
  the installed server registry, retaining validated source identity, URL and
  executor, frozen publication bounds and limits. Audit requested versions when
  upgraded. Existing job snapshots and checkpoints are never rewritten.
- Source projections advertise effective installed versions without mutating
  stored configurations. Repeating a historical window creates a new job using
  the current parser and explicitly says so; resume remains snapshot-bound.
- A late worker failure after pause/cancel or lease takeover cannot replace the operator/new-owner state or terminate the consumer.
- Expose authenticated acquisition-consumer liveness; queued is not running.
  Render an actionable warning when no fresh consumer heartbeat exists.
- Run the existing acquisition worker against the verified full inventory DB,
  retaining all source schedule enablement states (currently all disabled).
  Only explicitly enabled eligible schedules can enqueue jobs. Hozuko remains
  bounded/manual-only; local source restrictions and rate limits remain.
- Preserve raw objects, parser revisions, reviews, contacts, listing inventory,
  tasks, account permissions and the one-task membership model scope. Partial
  bounded runs never advance complete-coverage watermarks or disappearance.

## Acceptance

Regression tests cover stale source/manual/scheduled snapshots, immutable
history, allowlisted identity/executor and scheduler restrictions, and worker
liveness. Run a bounded real Shicheng job through authenticated Chrome, observe
enqueue/claim/terminal status and persisted raw/revision/media evidence. Verify
desktop/mobile, full backend/Web/lint/build gates, final-head protected CI and
formal-main runtime before handoff. Migration 20261021_0046 advances the acquisition event identity under an insert lock without changing rows or rewinding an already-ahead sequence.
