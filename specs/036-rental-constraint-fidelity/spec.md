# SPEC-036 — Rental constraint fidelity

Status: proposed contract; **awaiting user confirmation**. Implementation is not authorized yet.

## Objective

Repair three gaps identified while comparing historical PR #62 with current main: hard MRT/commute
requirements must not disappear from eligibility, soft locations must not exclude other areas, and
Chinese furnishing requirements must reach deterministic screening. Reuse the current server-owned
preference, search and recommendation services; do not merge the old implementation.

## Scope

- Typed, explicit unresolved evidence for hard `transit.mrt` and `commute.max_minutes` preferences.
- Preserve location strength from extraction/fallback through search, ranking and explanation.
- Normalize a bounded Chinese/English furnishing vocabulary in the backend without rewriting facts.
- Regression coverage and isolated browser acceptance, including restored historical results.
- No new database tables, columns, infrastructure, model/provider configuration or scheduled jobs.

The baseline is main `3802d86722ca064c157837757dab24816cc11df5`. Applicable contracts are SPEC-019
(authority/evidence), SPEC-021 (eligibility/ranking), SPEC-022/023 (geography/route evidence), SPEC-024
(recommendation groups), and SPEC-035 (protected media). This contract changes only the three scoped
behaviors and associated result-version handling. The current consultation gate remains intact.

## Invariants

### INV-001 — Preserve authoritative preferences

PostgreSQL remains authoritative. Keep each preference's hard/soft strength, current-message evidence,
task ownership, revision fence, explicit removal and idempotent retry. Projection into search must not
mutate saved preferences, accepted turns, listing facts or historical recommendation snapshots.

### INV-002 — Hard transit requirements remain visible

Every hard MRT/commute preference must produce a typed screening decision with the original field and
an explicit evidence-unavailable reason. Never omit it because the search projection lacks that field.
In this bounded repair these conditions are `UNKNOWN`/`UNSUPPORTED`, not passed or disproved.
Consequently otherwise qualifying listings are `needs_confirmation`, never `confirmed_match`.
Known failures of other hard conditions still exclude the listing. `include_unknown=false` excludes
these candidates; the default may show them in the separate pending group.

### INV-003 — No invented transit verification

This iteration does **not** introduce a route-to-requirement verification engine, automatically call
OneMap, or define how many metres/minutes count as “near MRT”. Existing SPEC-022/023 evidence and
route UI remain available as references, but do not automatically discharge these pending conditions.
Even an available cached route does not by itself prove the user's unbound destination/time/MRT
condition. Stale, expired, foreign-task or absent evidence must never support a verified claim.
Removing or explicitly softening the preference can remove its hard eligibility block; soft transit
preferences remain visibly unverified and provide no unsupported score bonus.

### INV-004 — Hard and soft locations have different effects

For `location.area`, `destination.school` and `destination.workplace`, carry explicit strength into
search: hard values use existing location filters, soft values do not constrain SQL recall. Preserve
existing hard-location combination semantics and explicit request `locations` compatibility. Resolve
both via the existing area catalog/address-fragment resolver; do not create a second catalog.
Fallback recognizes explicit 最好/优先/尽量/prefer/ideally as soft and 必须/只能/must/only as hard.
Ambiguous or contradictory strength requires clarification, not an automatic hard-to-soft conversion.
Neutral phrasing keeps existing behavior. Omitted later messages cannot change a saved strength.

### INV-005 — Bounded deterministic location preference score

Within an eligibility group, supported soft-location matches can improve order; nonmatches remain
eligible and must not be described as location matches. Apply the location component before
pagination. With at least one resolved soft location, use `0.95 * existing_base_score + 5 * matched`,
where `matched` is 0 or 1 and duplicate/multiple matching aliases do not stack. With no resolved soft
location, retain the existing base formula. Scores remain bounded to 0–100. Existing deterministic
diversity/tie rules remain, and a bonus can never override hard failure or promote unknown evidence.
Use a new score version and bind cursor fingerprints to the scoring contract; reject stale cursors.

### INV-006 — Ambiguous soft locations do not block other matches

An ambiguous soft-only location creates a disclosure/clarification with no location bonus or exclusion.
Other resolved hard conditions continue to work. Ambiguous hard locations retain the existing explicit
ambiguity behavior. Emit “soft location matched” only for actual address/catalog evidence; never
convert a regional label into a precise coordinate, distance, walking time or commute.

### INV-007 — Shared bounded furnishing normalization

Use one pure backend normalizer in authoritative and supported compatibility search paths. Normalize
Unicode/whitespace/case, then apply exact recognized phrases, not broad substring guesses:

| Requirement text | Accepted stored furnishing statuses |
| --- | --- |
| 家具齐全、全套家具、全配家具、fully furnished、furnished | `furnished` |
| 部分家具、半配家具、partially furnished、partially_furnished、partial、partially | `partially_furnished` |
| 无家具、没有家具、不带家具、unfurnished | `unfurnished` |
| 有家具、带家具 | `furnished` or `partially_furnished` |

For accepted literal phrases embedded in a current message, extraction/fallback must preserve the
full evidence and strength and respect negation/alternatives before proposing an operation. Preserve
original preference text/evidence; canonical values are a derived search representation. Listing
furnishing facts and photo inference remain untouched.

### INV-008 — Unknown furnishing never silently passes

Unknown, conflicting or negated expressions such as “家具一般”, “不要没有家具”, and “不一定要家具”
must not be guessed as fully furnished or unfurnished. If a hard furnishing value cannot be normalized,
keep it visible as unresolved and return pending candidates (or clarification before search). Soft
unknown values produce no bonus and are disclosed. Cancellation language follows SPEC-019 rather
than being treated as an unfurnished requirement. Known unmet hard furnishing excludes; missing
listing evidence stays unknown. Supported soft furnishing only affects score and trade-offs.

### INV-009 — Consistent API and UI evidence

Search eligibility, screening decisions, score, reasons, confirmed/pending counts and recommendation
groups must agree before truncation. Both the chat and full results UI render these backend values;
no frontend rule engine or guessed eligibility. A pending card names the missing MRT/commute/furnishing
evidence. Lack of data never becomes a zero-minute commute or a claim that the landlord confirmed it.
Keep property facts, private destinations and media permissions behind existing access boundaries.

### INV-010 — Versioned results without historical backfill

New results use score version `m05-score-v2` and the new scoped contract. Preserve all accepted historical
turns/snapshots byte-for-byte in storage. Old-version results restored in the UI are visibly historical
and require re-matching before showing a current “confirmed match” badge. A new explicit user turn or
search can create a new snapshot through the existing workflow; never re-run the model, mutate state,
or call providers merely on page load. Identical accepted-request retries retain their stored response.

### INV-011 — Narrow operational boundary

During planning change only this five-file SPEC package. After approval, implement and verify only in
local development and the retained isolated acceptance stack. Never touch business data, buckets,
configuration or processes, perform historical backfill, or merge PR #62. Push/merge/deployment and
any decision to close/comment on #62 are outside this implementation authorization.

## Scenarios

### SCN-001 — MRT hard requirement without evidence

“整租两房，大巴窑，预算最多3000，必须靠近 MRT。” With otherwise matching synthetic listings and no
verified MRT condition, all displayed cards are pending, show the missing evidence, and confirmed count
is zero. Both search and recommendation APIs agree. `include_unknown=false` yields none.

### SCN-002 — Commute requirement and reference routes

With “通勤最多30分钟”, absent, expired, stale, wrong-owner, and reference-only current route fixtures
never turn the condition into a verified match. No provider calls are made by search. A separate valid
existing route can still be shown by the current route UI with its time/destination context.

### SCN-003 — Hard failure remains exclusion

A S$3500 or one-bedroom listing fails confirmed maximum S$3000 / minimum two-bedroom requirements
even when MRT evidence is unknown. It must not reappear as merely pending or receive a location bonus
that makes it eligible.

### SCN-004 — Explicit removal or softening

A later explicit cancellation/softening of MRT/commute removes only that hard block. Other preferences
and evidence survive; stale revisions and reused message IDs still fail, and identical retries replay.
Soft unsupported transit remains disclosed and does not create a fabricated match reason.

### SCN-005 — Soft location retains alternatives

“最好住大巴窑，整租两房，预算最多3000。” Otherwise identical matching homes inside and outside Toa
Payoh both remain; the matching location gets the bounded bonus. Repeat with Chinese and English
aliases, model success and literal fallback. The original screenshot's neutral-location flow still works.

### SCN-006 — Hard location and strength continuity

“必须住大巴窑” excludes outside-area homes using current location semantics. A later budget-only turn
keeps its hard strength; an explicit “其他地方也可以，最好大巴窑” can make it soft. Contradictory
must/prefer wording produces clarification rather than silently changing the requirement.

### SCN-007 — Ambiguity, duplicates, pagination and stable order

Soft “中部/central” does not suppress otherwise valid inventory and has no location-match claim.
Hard ambiguity stays explicit. Duplicate bilingual aliases get at most one bonus; a matching listing
beyond the old first 50 candidates is considered before pagination. Stable inputs repeat the same
order; changed request/score contract/catalog invalidates cursors and no page duplicates appear.

### SCN-008 — Chinese furnishing parity

For every mapping row, Chinese and canonical English requests yield the same decisions and score.
Hard 家具齐全 excludes partial/unfurnished facts, missing facts remain pending; soft 家具齐全 retains
nonmatching homes with a trade-off. 有家具 accepts partial or full without claiming full furnishing.

### SCN-009 — Unrecognized furnishing and cancellation

Unknown/double-negative furnishing does not become a pass or a guessed canonical status. An explicit
“不需要家具要求了” removes the preference through normal evidence checks. Both model and literal
fallback paths preserve hard/soft distinction and avoid reintroducing cancelled constraints.

### SCN-010 — UI, history and isolation

On isolated 3100 chat and results, verify pending reasons, soft-location alternatives, furnishing
exclusions and identical confirmed counts. Refresh/restore a v1 snapshot: show historical status and
require explicit re-match; no storage rewrite/model call. A fresh v2 snapshot renders current badges.
Foreign task/media access remains denied. The 3101 collection admin remains functional; schedules
and business processes/configuration/data are unchanged.

## Traceability

| Invariant | Scenarios |
| --- | --- |
| INV-001 | SCN-004, SCN-006, SCN-009, SCN-010 |
| INV-002, INV-003 | SCN-001, SCN-002, SCN-003, SCN-004 |
| INV-004 | SCN-005, SCN-006, SCN-007 |
| INV-005, INV-006 | SCN-003, SCN-005, SCN-007 |
| INV-007, INV-008 | SCN-008, SCN-009 |
| INV-009, INV-010, INV-011 | SCN-001, SCN-003, SCN-007, SCN-010 |

## Out of Scope

- Direct merge/cherry-pick of PR #62; restoring its old matching API/UI/state machine.
- Bathroom/area fields, numeric range expansion, move-in semantics or target-budget proximity ranking.
- New transit/MRT proximity thresholds, automatic routing/geocoding/POI imports, a route verification
  engine, new external providers, worker queues or infrastructure.
- Database migration, historical preference/fact/snapshot backfill, source collection changes.
- Business environment changes, bucket migration, model changes, push, merge or deployment.
