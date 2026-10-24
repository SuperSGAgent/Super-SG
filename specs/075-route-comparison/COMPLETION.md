# SPEC075 — Implementation and qualification

## Implemented boundary

One pure standard-library comparison computes median/min/max, removes exact
identical observations and ranks current returned itineraries by time, transfers
and walking with stable tie-breaks. Original source indexes remain unchanged.
`journey.plan` and candidate `commute.check` expose this shared comparison.

Precise private cache evidence retains all actual itineraries; original scalar
cache fields/public batch values still describe one actual first itinerary, not
a synthetic median route. Legacy scalar caches produce only one observed option.
Estimated advisor screening uses the median and preserves hard-limit UNKNOWN;
explicit measured-route evidence is not silently replaced by an aggregate.

The model chooses conversational purpose: estimate, options, fastest,
fewest_transfers, least_walking or a user-selected option. Typed `route_plans`
are checked against actual rankings/indices. User selection requires an exact
current user quote and can retain a slower route. Validated presentation policy
is recorded as a private workflow event, not new strict public response fields.

Numeric provenance separates `route_median` from an individual measured duration;
actual total/walking measurements bind to an itinerary index. Source, expiry,
owner/state, temporary-trip and itinerary line/transfer guards remain. Median is
recomputed from one actual source, requires multiple plans and an explicit label,
and cannot masquerade as a concrete route time. Short-answer guidance allows
numbered multi-option replies; no automatic form/panel or new entry port.

No migration/new vendor/model access expansion. JSON/native share the same
contracts. Existing stored conversation/task models remain unchanged; extra
private workflow/cache JSON evidence is backward-readable by previous code.

## Local gates

- Final complete Backend: 1,592 passed; Contacts PostgreSQL: 7 passed.
- Web: 159 passed; Ruff, ESLint, isolated production build passed.
- Framework and qualification suites passed.
- Tests include odd/even/skewed/single/duplicate/tied plans, independent priorities,
  slower user choice, median versus actual path duration, walking-index binding,
  user-goal versus walking-metric separation, source/state/expiry rejection, cache reuse/all-plan persistence, estimated
  hard-limit UNKNOWN and soft matching based on the representative median.
- Initial full regression failed two old 5-minute-padding wording assertions;
  these now assert the actual observed single duration and unchanged hard/soft
  semantics. First targeted failures were earlier applicable guard errors in test
  fixtures; corrected tests without relaxing runtime validation. Failures retained.

## Actual GPT/OneMap qualification

Private evidence081 retains fixed first inputs, full unedited replies, saved state,
actual query results and guarded recoveries. No new Web/API listener was created;
these are bounded-owner internal authoritative-service tests on the full inventory
clone, NOT browser or HTTP login qualification.

- First 9 turns: all valid; 8 clean and 1 guarded itinerary-citation recovery.
  Includes 52-minute median, three 47/52/54-minute choices, fastest/least-transfer/
  least-walking requests, NUS interruption, a single-plan 66-minute result, and
  a rental candidate's 33-minute station-reference median with access gaps.
- Next 5 fresh expressions: all clean; validates the same five purposes plus
  durable presentation-audit events (before the additive user-choice schema).
- Final immutable snapshot v2: 3 new expressions all clean; median, three options,
  then the user's slower TE/NS-via-Woodlands choice (not fastest). Audited final
  `selected` index2 and literal selection quote in the committed workflow event.
- Exact replay produced no new state/revision/workflow/tool/turn/event; foreign
  owner404 created no changes. Housing requirements remain exactly unchanged by
  commute estimation; standalone trip questions create no rental values.

## Handoff

All measurements are of the current constrained provider query, not global
optimality, a travel-time distribution or guaranteed doorstep/vacancy evidence.
Personal-model access remains the named authorized local owner, immutable staged,
non-default release; prior failed production-latency admission is retained.
Final-head four-job CI/protected merge and local3300 smoke/data preservation are
separate recorded handoff gates, not assumed completed by this document. Existing
browser bulk-confirmation blockage, if still present, is disclosed and is never
approved by route acceptance. The user's explicit local-test deployment remains
separate from visual qualification and public production/default promotion.
