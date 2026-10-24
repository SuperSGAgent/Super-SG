# SPEC075 — Practical route comparison and median estimates

User4481 authorizes: general commute-time estimates use the median of available
plans; explicit route questions offer multiple actual alternatives; fastest,
fewest transfers or least walking requests prioritize that criterion.

Reuse OneMap, existing 3-plan/provider limits, endpoints, current-state/owner/time
fences and local GPT authorization. Use Python statistics, no new vendor/service,
port or database migration. No transit-network inference or fabricated alternatives.

Preserve original itinerary indexes for evidence. A shared pure comparison groups
exact duplicate plans, computes median/min/max and stable rankings for time,
transfers and walking. Median is of this bounded current query, not a population
prediction, guaranteed duration or an actual itinerary. One retained plan is
reported as one plan, never a multi-plan median. Unavailable plans cannot yield
statistics. Different origins/times/sources cannot be pooled.

Keep full candidate itineraries in existing private cache evidence; older caches
with only scalar/legs form one observed option, never fabricated additional plans.
Existing actual first-itinerary cache fields remain actual evidence. Estimated
advisor comparison may use the median; hard reference limits remain unknown, not
promoted by an aggregate. No property facts/needs/authorization changes.

Typed final route plans communicate model-selected intent (estimate/options/
fastest/fewest_transfers/least_walking). Backend validates selections against
actual available indices/rankings; it does not keyword-classify user intent.
Median numeric evidence is separately typed and recomputed from actual candidates,
not accepted as an observed route duration. Individual total/walking times bind
to itinerary index; line/transfer claims keep existing itinerary citations.

Natural replies may exceed the short-answer guideline when comparing options.
State time/reference assumptions once, show useful differences and trade-offs,
merge duplicate choices, and do not claim global optimality. An explicit priority
wins over the default median presentation. Single-option/provider failure and
missing last-mile facts are disclosed without forcing forms.

Qualify odd/even/single/duplicates/ties, wrong median/metric/index/ranking, source/
expiry/state fences, old cache compatibility and real PG reuse/replay. Run complete
backend/contacts/Web/lint/build and final-head CI; freeze independent actual GPT/
OneMap multi-turn inputs, preserve first failures, then protected local3300 delivery.
Old ports stay closed. Staged/nondefault named-owner scope/failed latency admission
remain; no production/default promotion. Browser manual limitations stay explicit.
