# SPEC097 — Owned alternative discovery and task continuation

Status: implementation and real-user regression in progress.

The deployed SPEC096 release rejected the current user's fourth turn, “不合适，
还有别的选择吗”, after correctly saving NUS/student/shared, approximate rent 1500,
and one occupant. The model proposed the correct current comparison goal; the
polarity guard mistook the nominal 别的 for a prohibition. A full-schema retry
then exceeded the unchanged input budget. Earlier checks did not demonstrate
completion of this ordinary multi-turn user journey.

Retain the modular monolith, existing writer, owner/task/epoch checks, search
history, stable catalog/query identities, and bounded execution. No migration,
new service, new provider or numerical budget increase.

- Distinguish the nominal alternative phrase from an actual negative imperative;
  retain whole-clause denial, quoted/reporting/hypothetical scope checks.
- A validated current discovery goal may request new alternatives. Project that
  accepted goal into the existing discovery-coverage control so actual detail
  reads and shortlist selection advance beyond already-read/displayed listings.
  Raw message keywords alone never authorize discovery or activate old goals.
- Current pause, route scope, readiness and source ownership remain independent
  gates. Alternative discovery never changes saved rent, party, gender or needs.
  An unsatisfactory result is not evidence of the user's gender or another hard
  constraint. Keep older evidence internally, but do not recycle it as new options.
- Scope/catalog/reset changes invalidate old read coverage normally. Exhaustion
  produces an honest bounded outcome, never fabricated availability.
- Preserve the user's original task; replay its exact original messages and model
  proposals only on isolated test tasks. Test real HTTP, cold state and idempotent
  replay, including negative scope controls and actual distinct detail IDs.

Acceptance: the original four-turn journey must preserve the approximate 1500
budget and one occupant, admit the alternative request without repair-schema
churn, and progress to new evidence or an accurate exhausted/source-gap result.
A generic internal failure or repeating the same optional question is not success.

Real candidate 1 exposed an additional delivery dead end: successful new detail
reads were hidden behind optional eligibility questions. A subsequent request
to inspect found sources could not bind because no sources had been disclosed.
Extend the existing source-verification projection to current `ask_user` plans:
show at most two fully read, current, source-bound, comparable-price leads with
unresolved tenant conditions, followed by the existing material question. Preserve
all conditions and unknown eligibility; never promote these to suitable matches.
Known conflicts, partial/index-only reads, stale/foreign evidence and paused work
remain excluded. Alternative discovery previews only its fresh scope. Persist
the exact delivered question and disclosed source IDs through the ordinary final
transaction, so a cold follow-up can inspect those sources without new discovery.
Acceptance additionally requires visible pending cards, partial completion,
question-history persistence, and an owned-source follow-up with no scope error.

Candidate 2 delivered new cards but exposed a cumulative referent mismatch:
“当前已找到的房源” selected all three disclosed sources in the model proposal,
while the resolver silently restricted it to the last presentation's two.
Represent cumulative disclosed history separately from last-answer/role scope.
Resolve only proven owned display references, retaining epoch, chronology,
polarity, bounded count and exact proposed-ID equality. Literal last-answer and
role restrictions take precedence; hidden/index-only sources remain inaccessible.

Candidate 3 exposed a scheduler type mismatch: completed source IDs were strings
but read planners compared UUIDs. Completed reads occupied the truncated call
allowance, starving a third source even with budget left. Normalize compiler
attempt IDs to UUIDs before invoking both existing source planners. Do not add
retries, increase budgets, or skip failed-attempt tracking.

Browser acceptance additionally found current owned source cards carrying the
raw retrieval score version. The frontend correctly rejected that mismatched
advisor snapshot as historical and offered a new search. Bind source-inspection
previews to existing advisor presentation-order version; preserve no-fit source
projection and all expiry/catalog/context checks. Cold reloading must retain
current source cards without claiming personal match or triggering discovery.
