# SPEC071 qualification record

Source gates passed: Backend1503, Contacts PostgreSQL7, Web159, Ruff, ESLint
and production build. Final live journeys, exact-head CI and serving-main
verification remain separate delivery gates; private evidence records their outcome.

- Removed the independently mounted CommuteEstimatePanel from chat, including its
  automatic estimate submission, polling, destination buttons and advanced form.
  Existing explicit route APIs/results and historical observations are preserved.
- Conversational tool returns ambiguity as evidence for a material natural-language
  question, not an instruction to use a separate panel. Time goals remain optional.
- Exact compound postal addresses auto-resolve only when a trusted unique postal
  result agrees with the explicit building/address. Wrong streets, extra vague prose,
  multiple postal codes and campuses never auto-authorize an endpoint. Old ambiguous
  compound observations can be re-resolved without faking user confirmation.
- First six-turn cohort completed6/6 replies but5/6 behavior checkpoints: campus
  refinement was rejected by a current-message-only entity check. The failure is
  retained and this cohort is now development. Added bounded same-field literal
  parent+detail validation with negative reset/cross-field/invented-detail tests.
- The second six-turn cohort retained another address-update rejection: the model
  added a country/canonical-address form not in current user text. It is development
  evidence, not a passing final cohort. Clarified destination argument schemas,
  literal-preserving prompts and actionable rejection recovery; did not loosen the
  current-user evidence rule to accept invented canonical text.
- Subsequent five-turn checks returned valid no-rejection replies but manual audit
  found postcode omission in the requirement value. The old turns remain unchanged.
  Tightened argument/prompt instructions to copy the entire contiguous street/postal
  span including its label and punctuation, not concatenate an older institution.
  Final qualification must explicitly check postcode retention, not just validity.
- Default and immutable staged local GPT prompt contracts require background commute
  investigation without a route form. Local named-owner scope and GPT-only policy
  retained; no schema, inventory or historical message rewriting.

Evidence is kept privately in super-sg-evidence-073. Backend/Contacts and actual
OneMap destination checks are separate from live model/browser journeys. The first
six frozen UI submissions use the pre-cache-retry process; subsequent final-source
checks must be recorded separately, not retroactively called the same candidate.

Known limitations: a resolved destination does not establish a listing's exact
origin, vacancy or owner permission. No coordinate/route evidence means no claimed
minutes. No new production latency/admission claim; prior failed gate retained.
