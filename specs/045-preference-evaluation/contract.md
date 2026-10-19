# M1 contract details

PreferenceFact is a typed read view over PostgreSQL's existing canonical values,
acknowledgements and pending clarifications, not a second authority. Confirmed
values survive a later ambiguous/refused answer and retain their earlier evidence;
the view marks pending_clarification / answer_declined separately. Unestablished
fields have status unknown and no asserted strength, evidence or timestamp.
Flexible acknowledgements map to explicit flexible strength, not an unknown false.
This clarifies nullable metadata for historical/unknown facts without fabricating it.

Accepted values persist importance, importance evidence, original-turn codepoint
span where located, accepted_at and task revision inside the existing atomic task
transaction. The pure validator receives accepted_at from the transaction owner;
it never reads the wall clock while validating or comparing model/fallback output.
Importance defaults to versioned policy, explicit primary/nice-to-have needs a
relevant same-clause subject and marker. Subsequent value correction preserves an
established importance and its original evidence unless explicitly changed.

New renter fields: landlord_resident.accepted, private_bathroom.required,
cooking.required, utilities_included.required, two_occupants.required,
budget.two_occupants_max_monthly_sgd, commute.mode, commute.time_semantics,
commute.time_window. Existing school/workplace fields remain destination authority.
Boolean false for a required feature removes that requirement, never bans the
feature. Accepting landlord residence permits it, never demands it. Arrival intent
may be recorded, but no route execution support is claimed by M1.

Canonical room observations and projection add six nullable, typed columns with
per-field normalization status/provenance. Selected observation facts are copied
by the existing projection path's companion trigger; migration never rebuilds
historical observations or documents. Archived original media migrations remain
outside the only active chain. Owner fingerprint v2 preserves v1 retries and
unchanged-content dedupe, while new facts participate in new request/content hashes.
The owner form explicitly shows optional facts and rejects conflicting two-person
price/refusal; chat facts need user evidence or explicitly reviewed draft fields.

CandidateEvaluation binds listing ID, preference/catalog revision, per-criterion
result, importance/strength, all supporting evidence/revisions and freshness.
Current hard failure always excludes before any optional consideration; unknown
never becomes pass. Room capacity cannot establish two-person permission or price.
New Boolean criteria are screened on existing search so accepting new preferences
cannot silently ignore them while the M2/M3 policies remain pending. Backend
comparison reads owned current task state and published active candidates only,
performs no writes and fences both task and catalog revisions.

New recommendation/ranking/planner policy is NOT activated by M1. Old snapshots
stay stored as-is. M2/M3 will consume this comparison foundation and introduce the
reserved versioned policy/snapshot adapters from SPEC-044.
