# Advisor Contract v1 — frozen for Phase A/B

## Authority and module boundaries

Preference Service atomically validates/persists patches and one task revision.
Retrieval reads current published canonical projection; Evaluator makes criterion
judgments; Question Planner picks an evidence-backed gap; Ranking orders eligible
candidates; Composer renders only server facts; Snapshot persists the result.
Geo/POI/Route workers use existing PostgreSQL outbox/lease mechanisms. HTTP routes
authenticate and map errors, not implement decisions. React never computes eligibility.

## Closed vocabularies

- strength: `hard | soft | flexible`
- importance: `primary | important | nice_to_have`, ordinal weights 3/2/1
- status: `confirmed | ambiguous | declined | unknown`
- criterion result: `pass | fail | unknown | not_applicable`
- qualification group: `verified | soft_tradeoff | needs_verification | excluded`
- decision: `ask | clarify | advise | recommend | no_result`
- evidence status: `current | stale | unavailable | ambiguous`
- route state: `queued | running | succeeded | no_route | retryable | failed | stale`

These are the new versioned contract, not a rename of historical snapshots.
Existing preview/confirm API values receive explicit versioned adapters during M2;
M0 does not silently change existing responses. `flexible` means explicit no
constraint; it is not a weak hard condition. Declined and unknown do not cancel
previous requirements. Ambiguity never overwrites a confirmed value. Removing a
fact requires current-message evidence; omitted fields remain unchanged.

## PreferenceFact and patch

`field`, typed `value`, `strength`, `importance`, `status`, `evidence` (accepted turn
ID, bounded span start/end), `updated_at`, `task_revision`. Preserve accepted turn
text privately, validate spans against that turn, and never use listing prose as
user consent. Patch operations are set/remove/mark_ambiguous/mark_declined;
owner, client_message_id and expected_preference_revision are mandatory.

Carry forward existing budget/bedrooms/area/commute/move-in/lease/property/pets/
cooking/visitors/rental-mode/privacy/occupants/destination/MRT/amenities/furnishing
fields. Add symmetric renter fields for landlord-resident acceptance, private
bathroom, cooking requirement, utilities inclusion, two-occupant policy/price,
transport mode, destination anchor, depart_at versus arrive_by and time range.
Field validators specify real booleans (not strings), positive money/count bounds,
aware datetimes and permitted enums before a patch can execute.

“No private bathroom needed” removes that requirement only; it never means the
property can have no bathroom. Capacity >=2 does not prove two-tenant acceptance
or identical rent. Long-term profile enters a task only by explicit visible action.

## CandidateEvaluation

Per criterion: field, pass/fail/unknown/not_applicable, strength/importance,
evidence_ref, reason_code, fact_revision, observed_at and expires_at when relevant.
Known hard fail → excluded. Hard unknown → needs_verification. Otherwise known
soft miss → soft_tradeoff. Complete pass → verified. Unknown never receives a
positive weight; not_applicable only follows a domain applicability rule, never
as a way to hide a missing fact. Group precedence is verified, soft_tradeoff,
needs_verification. Excluded never enters returned recommendation cards.

Within a group use versioned ordinal 3/2/1 utility on comparable known criteria,
then evidence freshness, then stable listing ID. No unexplained match percentage.
Conflicting primary goals with a meaningful rank change generate one tradeoff
question. Route scores require identical destination/time/mode/options semantics.

## Retrieval, questions and actions

First valid preference can trigger internal retrieval. Return at most 50 internal
candidates initially, route at most 10 and disclose at most 3. Internal candidates
are distinct from selected cards. Model question context contains bounded aggregate
counts/reason codes, not undisclosed IDs/addresses. Already known/flexible/declined
fields cannot be asked again just to fill a form. Listing-side unknowns request
listing verification, not repetition of the user's preference.

Question priority is deterministic eligibility_impact × ranking_impact ×
user_relevance / answer_cost, with versioned bounded ordinal terms. Normally one
question; at most two tightly linked questions. Score zero means no question.
State and rule version must reproduce the same decision. Clarify real ambiguity,
conflict or proposed hard relaxation; do not mandate initial-summary confirmation.
All hard relaxations require current-message evidence and a new task revision.

## Snapshot and idempotency

Snapshot includes owner/task, preference and catalog revision, every selected
listing fact revision, route/POI evidence IDs/revisions, ranking policy version,
selected IDs, satisfied/tradeoffs/unknowns and created_at/expiry. Snapshot is private
and immutable. Cross-user requests return not-found. Same client_message_id and
same body replays saved response byte-for-byte; a conflicting body conflicts.
Refresh is read-only. Old policy snapshots are historical and never reclassified.

## Time, cache and controlled enrichment

RouteRequest binds owner/task/preference revision, listing/origin fact revision,
destination revision, aware depart_at OR explicitly supported arrive_by, timezone,
mode, max walk/transfers, provider/version, budget and idempotency key. Cache uses
all semantic inputs including tenant/task. Unsupported arrive_by is rejected, not
reverse-calculated. Provider failures never become no_route. Missing credentials
produce unavailable, never a duration or indefinite pending.

No time → ask, or propose a labelled representative time and require acceptance.
Route wait is bounded by the existing request budget (initial sub-budget <=2s);
otherwise save pending snapshot and let the controlled worker finish. Worker
completion re-evaluates already qualified internal Top-N at the same revisions;
not limited to previously disclosed 3 cards. A final revision check and transaction
prevent stale results overwriting current recommendations. Never introduce a new
unscreened candidate on completion. Exact address requires unique postcode/building
match or audited manual correction. Coarse PostGIS distance is straight-line only.
POI zero requires complete current coverage; partial failure preserves stale evidence.

## Events, retry and privacy

`listing.approved` → geocode; `listing.geo_confirmed` → POI;
`candidate.shortlisted` (internal Top-N, not just shown cards) → route;
`route.completed` → fence/evaluate/rank/snapshot. Event envelope includes event ID,
owner scope as applicable, aggregate ID/revision, created_at and schema_version.
Outbox write is atomic with state. Dedupe by event/input identity, bounded lease,
backoff/max attempts/dead-letter, task/global budget and provider kill switch.
No raw prompts, contacts, private destinations or provider bodies in generic logs.

## Version reservations and acceptance

contract `advisor-contract-v1`; next conversation policy `advisor-policy-v5`
(experimental v2–v4 are historical); ranking `advisor-ranking-v1`; question planner
`candidate-question-v1`; snapshot `advisor-snapshot-v1`; initial ordinal weights
`importance-v1`. Introduce adapters and bumps explicitly in their milestone.
No hot rewrite of v1–v4 turns or snapshots. Golden hard-error targets are all zero:
hard failures shown as recommendations, unknown called satisfied, repeated answered
questions, cross-owner reads and duplicate model/provider effects on replay.
