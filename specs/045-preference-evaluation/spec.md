# SPEC-045 — Preference and Evaluation Foundation (Milestone 1)

Status: AUTHORIZED by strict action-guide execution and accepted defaults (2026-10-19).
Prerequisite: SPEC-044 merged PR #112, formal main a233da4 smoke-tested at3300/8300.

## Objective and scope

Extend existing PostgreSQL authority, not a second state store. Persist importance
and evidence metadata on validated values; expose complete typed PreferenceFact
views derived only from canonical values, clarifications, acknowledgements and
accepted-turn evidence. Keep task/profile separate. Add symmetric renter fields
and nullable observation/projection facts, with explicit owner review controls and
backward-compatible publication fingerprints. Implement deterministic, evidence-bound
CandidateEvaluation and groups for backend comparison before changing UI policy.

## Invariants

### INV-001 — Authority and compatibility

Existing owner/revision/idempotency transactions remain authoritative. Historical
turn response payloads are not rewritten. Legacy facts may have unknown timestamp
or span; never invent original observation time. Each newly accepted value records
current turn/span, update time and task revision. Importance default is versioned
policy, not an inferred user statement. Explicit importance needs source evidence.

### INV-002 — Updates and negative semantics

Omitted fields remain unchanged; ambiguity and refusal never erase confirmed facts.
Hard/soft strength and importance are independent. Accepting landlord co-residence
is permission, not a requirement that the landlord must live there. A private
bathroom not being required is not a ban on private bathrooms, nor permission for
no bathroom at all. Value validation preserves real booleans, finite positive
budgets and aware Singapore time semantics.

### INV-003 — Candidate evidence

Each criterion has pass/fail/unknown/not_applicable, severity/importance, evidence
reference, reason, fact revision and freshness. Missing/stale evidence never passes.
Known hard failure excludes before weighting. Hard unknown produces a separate
needs-verification group. Soft misses produce labelled tradeoffs. A disabled
requirement is not_applicable, not a manufactured positive. Two-person acceptance
and two-person rent are independent from max occupancy and single-person price.

### INV-004 — Incremental schema

Add only nullable room facts to immutable observations and search projection;
copy selected observation fields without rewriting historical records. One reversible
migration follows 0036. Do not import experimental user profiles or confirmation
gates. No business DB/backfill/reset or provider call during isolated validation.

## Scenarios

- One message/mixed languages supports independent facts with explicit evidence.
- Changing budget preserves area and an explicitly established importance.
- Ambiguous replacement preserves last confirmed value and reports clarification.
- No landlord plus optional private bathroom remains two distinct dimensions.
- Hard failure never gets rescued by other passes; missing evidence stays unknown.
- Owner isolation, stale revision, duplicate replay and no-op turn fences still pass.
- New observation facts roundtrip normalization/projection; historical rows remain null.

## Out of scope

M2 question planner/retrieval policy, M3 ranking/UI recommendation changes, automatic
long-term profile inference, live geocoding/POI/routes, external messaging workers.
