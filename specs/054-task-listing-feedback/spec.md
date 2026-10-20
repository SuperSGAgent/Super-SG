# SPEC054 — Renter-controlled task-specific listing feedback

The user approved the third grill-me recommendation after message4092 (2026-10-20): reject a specific candidate first; do not infer a whole-area/type rejection or silently change preferences. Ask for a reason without making it compulsory. Explicitly confirmed reasons may later become normal grounded task requirements; long-term persistence still requires the separate SPEC053 save control.

## Boundaries and implementation

- Exact listing feedback through controls on a current owned recommendation. A vague natural-language "this one" is not authorization to pick an arbitrary candidate. This batch adds the exact candidate control and optional reason, not a claim of unrestricted conversational feedback understanding.
- Per-task append-only feedback events: reject, restore, optional reason. Record source snapshot, exact listing, actor, bounded reason, idempotency identity and input hash. No source-listing facts or global inventory status changes. Rejection is reversible and never a hard-condition failure.
- Separate monotonically increasing feedback_revision in the existing typed task consultation context; preference facts/revision and conversation turn fences remain untouched. This reuses the intended conversation-context store rather than duplicating a revision column. Snapshot response_payload binding (also filtered in SQL) and route batch query bind feedback_revision. Old clients default to zero and fail closed when nonzero context is required.
- Same task row lock serializes feedback with preference commits and route completion. Check owned active find-home task, expected preference/feedback revisions and source recommendation membership. Replayed identical request must not duplicate an event; changed input with reused nonce conflicts.
- Exclude rejected IDs server-side BEFORE inventory candidate counts, qualification/ranking and bounded Top50/Top10 pools. Generic public browsing stays unchanged. No client/model-supplied global exclusion list.
- After feedback, old snapshots are not current. Old queued/in-flight route batches fail their feedback fence before calls and after I/O; they cannot resurrect rejected candidates. No paid/model/provider call is automatically triggered by rejection.
- UI acknowledges exact exclusion and invites a reason without inferring an explanation. Clear the stale recommendation and offer explicit re-match; the next standard advisor turn queries the filtered pool. Manage rejected candidates and undo from the same task, including after reload. Source listing disappearance is honestly labelled historical/unavailable, not verified current availability.
- Reason text is feedback evidence only: no direct preference or memory write, no fabricated impact beyond this candidate. User can state a new requirement in chat through the existing grounded patch validation; no hidden conversion from a click or explanation to global/long-term fact.
- Backend-only private feedback table, RLS and revoked browser roles; task deletion clears private feedback. No new infrastructure, worker, external communication or autonomous contact.

## Acceptance

Real PostgreSQL, not only UI filters: another account/source not in snapshot hidden, stale revisions and nonce drift rejected, replay safe, reasons do not change requirements/memory, only same-task exclusion, undo, count/pool replacement under50/10 limits, current-snapshot invalidation, old async route completion/stale-client requests blocked. Full backend/Web/migration layouts and production build. Actual browser reject/reload/restore/re-match under synthetic labelled fixtures, no live model quality claim. Final-head4CI, guarded merge, formal-main verification; original business0035 untouched.
