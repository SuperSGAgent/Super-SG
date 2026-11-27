# SPEC106 — Decision-led rental consultation

Authorized by the 2026-11-27 request to review and improve the whole rental
experience. Retain the modular monolith, one typed preference writer, existing
model/runtime, source evidence and revision/ownership boundaries. No schema,
provider, infrastructure, budget-limit or external-contact changes.

Replace conflicting local consultation incentives with these shared rules:

1. Distinguish missing renter input from missing advertisement evidence. Source
   mentions and unknown amenities alone must not block an otherwise executable
   comparison with another preference question. Before comparison, an optional
   lifestyle question must distinguish at least two independently evidenced
   candidate groups. Unknown remains unknown; retain source verification and
   hard restriction gates. No fixed question count: genuine new tradeoffs can
   trigger more rounds, answered/declined dimensions remain suppressed.
2. Explain the observed tradeoff briefly, offer preference/flexibility choices,
   and avoid phrasing every amenity as a mandatory filter. Never interpret missing
   property data as the opposite group or ask the renter to certify it.
3. A user's explicit lack of need/flexibility for an amenity cannot justify paying
   extra for that amenity. Share feature-valuation exclusions across target-budget
   search, shortlist and final portfolio. Keep property facts and eligibility
   unchanged. A soft positive preference still has value; no inferred dislikes.
4. Model instructions must distinguish approximate target from explicit hard cap,
   avoid cheapest-first absent explicit priority, and align with backend decision
   stages. No instruction may demand universal ceiling behavior.

Acceptance: full conversation reproductions distinguish user questions from
source verification; true candidate differences can prompt multiple rounds;
source-only mentions no longer cause a questionnaire; price premiums cannot be
justified by an explicitly irrelevant feature; search/shortlist/portfolio agree;
hard fences, unknown facts, unchanged needs, feedback, ownership and cold replay
remain intact. Retain failed real-provider attempts and report provider expiry or
inventory limitations separately from deterministic tests. Review remaining
system issues explicitly rather than claiming that local fixes solve all quality.

2026-11-27 follow-up: the user explicitly requests real-world dialogue research
and useful alternatives (cheaper, better commute, practical benefits). For a soft
budget target with no explicit price/commute/comfort priority, retain the leading
qualified option and use remaining requested slots for distinct, non-dominated
tradeoffs: a cheaper option, then a shorter comparable measured reference journey,
then an evidenced feature advantage. Apply hard fences and ad-family deduplication
first; keep the original target and never add slots. A hard constraint cannot be
relaxed for a nicer alternative. Route advantages require the same known scenario;
unknown price, access legs or neighbourhood amenities cannot create an advantage.
Explicit priorities and explicit factual-comparison selections retain their rules.
Expose concrete differences versus the lead, not generic 'best' labels. Location
convenience without source/route evidence remains a gap, not a fabricated score.

Regression revealed the expanded prompt could exceed the existing conservative
wire-input allowance before any model call. Consolidate duplicated instructions
into a smaller shared task prompt, preserving typed authority and evidence rules.
Do not raise input/call quotas or omit the current user message to hide the issue.
Existing JSON/native cold-continuation tests must pass under unchanged limits.

An automatic comparison's result count comes from the owned user request and
existing display limit, not the number of IDs in the model's initial draft.
Compare the admitted read/proven pool before applying that bound. Explicit one-item
requests and factual source selections remain bounded; do not invent extra homes.

Live multi-round replay exposed a further control conflict: unmeasured 'nearby'
hints let restricted leads postpone already compatible alternatives repeatedly.
Compare/measure compatible candidates first instead of asking about a restricted
lead solely because its locality hint is preferred. Restricted leads stay pending;
if compatible options fail measured hard limits, a subsequent plan can ask the
remaining necessary restriction question. This supersedes the coarse-hint priority
exception in SPEC097/101, not the route or eligibility requirements themselves.

Active task-v2 personal comparison must actually invoke the same portfolio policy
as legacy automatic delivery. Derive automatic selection from the owned active
personal_comparison goal, not a transient flag set only by the legacy controller.
Normal delivery, subset recovery and canonical replay share that read-only scope.
Paused, source-only and factual-comparison tasks cannot acquire automatic scope.

A route hold permits the existing factual room preview, not an automatic fit
portfolio that silently waives saved commute limits. Omit inferred optional profile
labels when only a destination or future study plan was stated; retain current-role
proof validation. Numeric journey durations keep exact observed-route references.
Derived time differences are described comparatively beside those durations, not
presented as a new provider measurement with no evidence reference.
