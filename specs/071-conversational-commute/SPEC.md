# SPEC071 — Conversational commute investigation

User4403/4406 authorizes removal of the automatic route panel from rental chat.
Baseline main d4e857c. Preserve SPEC070 named-local-owner GPT-only authorization,
history, inventory, schema0047 and staged non-default admission boundaries.

## Demonstrated defect

RentalIntake mounts CommuteEstimatePanel when a school/workplace/commute field
exists. Its mount effect submits advisor-estimates independently of conversation,
then renders destination/time questions and a separate selection UI. This second
controller interrupts chat and can ask for minutes before useful investigation.
Conversation check_commute already accepts saved/staged destinations and uses
bounded, owned, revision-fenced real route observations without a mandatory goal.

## Changes

1. Remove the automatic panel/controller from rental chat. Page mount, restore,
   requirement edits and reload must not start independent route batches. Retain
   explicit route comparison elsewhere and historical APIs/data for compatibility.
2. Reuse the existing conversational commute tool. The adviser identifies named
   destinations from authorized user needs, investigates useful observed candidates
   in the background and explains only material outcomes in chat. No forced minutes,
   transport form or building-selection buttons. Unknowns do not halt other work.
3. Permit automatic compound postal address resolution only when a trusted unique
   postal result AND the remaining explicit address/building agree exactly. Do not
   choose a campus, centroid, first candidate, or ignore conflicting street text.
   Genuine ambiguity returns a tool observation for natural chat clarification,
   never an instruction to use a nonexistent panel. No user-confirmation flag is
   fabricated. Read-only observations do not modify preferences.
4. Permit model-selected destination refinement across turns only when its exact
   parent is the same saved destination field and its appended detail is a contiguous
   current-user literal. No residence inference, cross-field parent, invented alias,
   token union or reset resurrection. Preserve prior provenance in history. This
   closes the first independent NUS→Kent Ridge rejection; that set is now development.
5. Keep destination requirement values literal. Canonical/geocoded address text
   belongs to lookup observations, not user requirements. Make this explicit in
   tool argument descriptions and bounded rejection feedback; retain and report
   the second independent canonical-address failure rather than weakening evidence.
6. Complete street/postal addresses must retain the entire contiguous current user
   address span, including postal code/label/punctuation, without an older institution
   prefix. Named-place/campus-only refinements may use the bounded parent+detail
   representation above. Verify postcode retention explicitly in final live checks.
7. Update default prompts and stage an immutable revision of the existing local
   GPT prompt snapshot; editing defaults alone does not update a managed release.

## Acceptance and delivery

Test panel absence on fresh/restored chat; no automatic estimate request; natural
chat with a destination but no time goal; precise compound destination; conflicting
postal/address; multiple campuses; provider failure; question without school change;
revision/owner fencing and replay. Keep real provider evidence separate from fixture
evidence. Complete backend/Contacts/Web/lint/build gates, actual Chrome desktop390px,
freeze new first-submit journeys before execution, exact-head four CI checks,
protected merge and serving-main/data preservation verification.

No new framework/vendor, migration, paid API, model change or broader credential
access. Route success is not vacancy verification; no invented minutes. Existing
production latency rejection is not waived by this local UX change.
