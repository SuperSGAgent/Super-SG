# System review — 2026-11-27

Reviewed the active task-v2 transport/lifecycle, preference proof/writer, readiness,
progressive planning/refinement, shared budget scoring, portfolio/delivery and
frontend ordering contract, plus recent owned non-simulation conversation records.
Baseline: 39ca0e8. These findings concern the active rental path, not unused legacy
controllers. No production-wide quality claim follows from unit test totals.

## Findings

- High: the primary model prompt describes all budgets as ceilings, conflicting
  with target-budget ranking. This can bias extraction before correct ranking
  code gets a chance to act. Align prompt with accepted target/cap semantics.
- High: optional preference planning treats source-only mentions as reasons to
  stop comparison. User task 54db5ef3-3dd1-4036-84e4-12b2546f0775 needed eight
  turns before one source-backed option; cooking and landlord questions were
  triggered by one unresolved source mention each. Separate evidence acquisition
  from questions that can distinguish actual choices. Hard restriction questions
  remain independently required by the eligibility planner.
- High: generic feature bonuses can reward an upgrade for an amenity the renter
  explicitly does not need. Pricing and factual quality are distinct: keep the
  fact visible, but remove its willingness-to-pay proxy across all three stages.
- High, remaining: the literal-proof layer duplicates portions of model semantics.
  Valid everyday paraphrases can be rejected; repeated corrections then consume
  context budget. Prior SPEC105 real failures demonstrate this. Replacing it safely
  requires a separately evaluated semantic-proof contract, not removing factual,
  source/actor or hard-limit validation. This change does not claim to solve all
  natural-language coverage.
- High, remaining: incomplete party/monthly/offer evidence reduces the actionable
  inventory. More dialogue cannot manufacture those facts. Improve source-bound
  ingestion/extraction with independent corpus evaluation before broadening
  claims; do not label unsupported prices as verified to increase result count.
- Medium, remaining: readiness requires a destination for every personal search,
  even when a residential-area-only search could suffice. It needs an explicit
  geographic-versus-commute search contract across continuation and routing.
- Medium, remaining: source-bound prose repeatedly appends caveats, dominating the
  useful comparison. Consolidate presentation only with source/reference replay
  tests; do not remove material uncertainty to make output appear confident.
- Medium, remaining: 180 random cases cover ranking invariants, not 180 independent
  user journeys. Acceptance should report successful task progress, useful-question
  count, time-to-first-comparison and evidence correctness separately.

## Implementation direction

Use the existing planner and shared value policy as the single decision layer:
ask for missing renter facts, investigate missing source facts, compare when enough
known options exist, and refine only on consequential evidenced differences.
This iteration fixes the first three findings. Remaining items stay explicit; no
new orchestrator, vector database, multi-agent system or quota increase is needed.

Follow-up findings addressed in this iteration:
- Automatic portfolio size inherited `len(initial_draft_ids)` when no explicit
  count existed, so a one-home draft suppressed other qualified alternatives.
  Use the existing user presentation bound over the admitted comparison pool.
- Expanding the task prompt tripped unchanged conservative input accounting in
  four JSON continuation cases. Consolidated the prompt from 5,618 to 4,509 file
  bytes; those four paths and their 23-test suite pass without larger quotas.
- OneMap credentials were expired; actual lookup returned authentication failure.
  User supplied a replacement. Updated private backend config only, and actual
  lookup/search now progress. This is separate from recommendation intelligence.
- Critical: the active task-v2 finalizer did not set the legacy-only
  `automatic_choice_scope` flag. Its advice bypassed the shared portfolio selector,
  so passing legacy portfolio tests did not prove active-dialogue behavior. Derive
  selection scope from typed owned active personal goals and cover actual task-v2
  delivery/replay. This also enables the concrete price/route advantage disclosures.

- Final-head real-provider variation exposed an inferred optional student profile
  repeatedly rejected for a future study plan. Added explicit profile-omission
  instructions, preserving existing role proof. This reduces this observed trigger
  but does not resolve the broader semantic-proof limitation above.
- An evidence-correct derived journey delta had no exact measurement reference,
  so final travel validation withheld the whole comparison. Render comparative
  language beside individually attributed measured durations; add ordinary travel
  validation to the automatic portfolio test, not only canonical replay assertions.
