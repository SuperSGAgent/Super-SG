# SPEC074 — implementation and local qualification

## Scope

Adds `journey.plan` to the existing typed JSON/native advisor loop. It routes
user-reported endpoints independently of listing inventory, persists temporary
trip context in committed owned workflow evidence, and does not turn travel into
rental constraints. Existing rental search, property commute checks, authorization,
atomic commit, provider budget and replay boundaries remain. No migration, new
provider, additional listening port or model authorization expansion.

Adds exact-span itinerary citations for line, bus and transfer instructions,
complementing numeric travel evidence. These are bounded identifier/evidence
checks, not universal natural-language truth verification. Transit and walking
with departure-time semantics are supported; drive/cycle/arrival-time requests
are explicitly rejected rather than silently substituted. Reference points and
default next-weekday 08:30 SGT are disclosed, not property-doorstep guarantees.

## Final local gates

- Backend: 1,567 passed; Contacts PostgreSQL: 7 passed; Ruff passed.
- Web: 159 passed; ESLint and isolated production build passed.
- Framework: 89 passed; qualification: 42 passed.
- PostgreSQL integration proves cross-turn origin reuse, destination correction,
  reset boundaries, foreign-owner rejection and replay without duplicate changes.
- Real service replay retained task state/revision, workflow/tool/turn counts;
  foreign owner received 404 and made no changes.

## Actual-model/provider evidence

Private evidence directory `super-sg-evidence-079` retains original requests,
unedited replies, source observations, state and failures (not committed).
Tests use a full inventory clone and the internal bounded-owner authoritative
service with actual GPT and OneMap, NOT browser/HTTP authentication fixtures.

The initial eight-turn development cohort failed: itinerary source results lacked
state identity, and a station-complex postcode required explicit reference
handling. Both were corrected without weakening validation; the failed cohort
remains development evidence, not a passing independent score.

- Previously seen repair cohort: 7/7 valid, no guarded corrections.
- New frozen independent point journeys: 5/5 valid, no guarded corrections.
- New frozen housing → temporary trip → housing: 3/3 valid, no corrections.
  SMU, S$1,500, single occupancy and private room values remained exactly equal;
  the final turn resumed actual rental search.
- Original failed task continuation in the clone: valid after one guarded
  `ANSWER.UNSUPPORTED_ITINERARY_CLAIM` correction; old history and old rental
  values retained. This is recovery, not clean first-pass model output.

Actual provider observations included 570408 → The Strategy (~66 minutes),
origin reuse after destination changes, reference-only station postcodes, and
both endpoints changed. Observed service timings are not browser latency or an
SLA. Provider outputs are time-dependent and are not claims of an optimal route.

## Delivery boundary

Release is the exact qualified immutable SPEC074 local-owner staged/non-default
snapshot; prior production latency rejection remains. Existing model access and
account scope stay unchanged. Only user entry is localhost:3300. Browser access
has reported an unrelated pending bulk-action confirmation; no such approval is
performed for this work. The user's explicit local-test-deployment authorization
allows delivery with that visual-acceptance limitation disclosed. Protected
final-head CI/merge and serving-main checks are recorded separately at handoff;
this document does not claim those future actions already completed.
