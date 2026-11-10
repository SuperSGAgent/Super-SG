# SPEC104 — Target-budget value matching

User request: “1300左右” is a target, not a cap; a materially better 1400/1500
room can lead, with an economical reference and an explanation of the premium.

Use one shared deterministic tradeoff policy in search ranking, route shortlist
and final portfolio selection. Preserve the accepted budget and all hard filters.
Only explicit hard maximum values exclude by price. Soft targets have no invented
percentage ceiling. Replace the target's binary pass/fail ranking cliff with a
continuous relative premium cost. Higher price is never evidence of quality.

For target-budget comparisons use evidenced non-budget soft misses (importance
weights 3/2/1), advertised room features (0.5 each, at most two), and relative
premium times twice the budget importance weight. This is a versioned ranking
heuristic, not a learned willingness-to-pay estimate or monetary valuation of an
amenity. Known features are positive evidence; missing features stay unknown.
User's explicit price priority remains economy-first. Hard failures, unknown
eligibility, unqualified prices, and incomparable routes retain existing fences.
No target budget: retain existing policy. Do not copy raw/ambiguous prices into it.

Final comparison can lead with a supported upgrade and retain one qualified
at-or-below-target reference within the requested count. Explain target, premium,
and evidenced features; do not assert the renter has accepted the extra expense.
Do not describe an over-target lead as an automatic fallback or fully matching
all preferences. Persist original needs and feedback; no schema/infrastructure change.

Tests: 1300 baseline vs 1500 evidenced upgrade, equal-quality higher price loses,
very expensive weak upgrade loses, hard cap still excludes, unknown prices/facts
never become verified, explicit economy wins, target stays 1300, economical
reference retained, search/shortlist/portfolio order aligned, price gaps disclosed.
