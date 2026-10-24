# Measured evidence (not a latency SLA)

The frozen initial four-turn model baseline completed2/4. Both rental failures
lacked route presentation metadata and exhausted review budget; they are retained
and cannot be counted as fast successful responses. Independent journey and empty
private secondhand catalog completed. Comparisons must report completion/correction
separately and use the same accepted state/history, not just the same final text.

The source parsing projection is separate from canonical observations. Payloads
retain excluded diagnostic fields (privacy conflict, multiple addresses, source
scope, per-offer pricing) as private data; public DTO shapes remain unchanged.
Full input fingerprints fence raw source, lease, property address/type and parser
changes. Parser version includes parser/reference source hashes and station data.
Retrieval never writes a missing/corrupt/stale projection, including READ ONLY
transactions. Ingestion writes the rebuildable cache in its existing transaction.
Existing numeric/spatial indexes are reused: this comparison did not establish a
need for another index, so none was added speculatively.

An early diagnostic mistakenly parsed all origin references on a cache miss and
exposed repeated regex compilation. It was explicitly interrupted and retained,
not scored. Literal station patterns are now compiled once without changing their
matching rules. Cold search falls back to the existing facts parser; only selected
routes resolve an uncached origin. Ingestion/backfill computes origins once.

Complete-inventory read-only, full-cursor comparison (3 cold / 3 warm):91 unique
candidates, all returned facts/order identical;915 projection rows built. Cold
195.930/150.232/164.898ms, warm135.272/132.563/128.895ms. Warm199/199 projection
reads hit (repeated pages included), no parser invocation. This is search-only,
not an end-to-end or pure SQL timing comparison, and is not compared causally with
a different earlier2.6s tool trace.

Stage3: owned provider cache keys bind owner, credential fingerprint, exact
endpoints/mode/time/options and provider namespace. Short SQL leases coalesce
requests without holding task locks over external I/O. Failed/ambiguous results
are not cached. Original measurement timestamps determine route expiry; an early
real probe exposed expiry extension and is retained as failed evidence.
The corrected real route-cold/address-warm comparison measured346.486→132.597ms,
physical route calls1→0 with identical itineraries and unchanged business state.
This is not an end-to-end model speed claim. Final full recovery gate1705 passed;
a previous full run had four queue/scheduling failures, affected files then passed
19/19 and the complete suite passed unchanged. Cause is not established.

Stage4 retained changes compact only the model read view: identical per-card
instructions move to shared authority; an exact offer quote can reference a span
inside its retained excerpt. Unique/conflicting restrictions, all planning cards,
paging and full persisted evidence remain. Only an already-frozen selection may
narrow review cards; the existing final subset fence still rejects substitution.
Aggregate measurement references can deterministically bind estimate metadata;
all actual numbers, context, source and expiry are still independently validated.
An artifact-only citation does not itself assert a route or require a route plan.
Independent owned address lookups use two bounded workers with separate cache
wrappers/sessions and the original provider timeout and post-lookup state fence.

A preliminary top-two route-prefetch experiment was rejected. Its first rental
reply took19.813s but chose less relevant leads and wrongly described a current
route as expired. The four initial outcomes/patch/immutable clone-only profile are
retained; the policy field, controller branch and helper were removed, and this
candidate must NOT be installed. Correctness/relevance takes precedence over fewer
model turns. Retained non-prefetch development replay completed4/4, with rental
37.456s, journey15.190s, empty market11.744s, rental update9.866s. The original first
rental failed and the fourth has different preceding state, so neither is a valid
successful speedup pair. These small samples do not demonstrate an end-to-end SLA.

Final frozen independent cohort:6/6 completed and manually audited; one journey
needed evidence correction. Rental SIM/private/budget1550→1450, independent
Queenstown→SMU trip, and empty private desk90 catalog/hypothetical120 discussion
kept their own state. Replay produced no model/tool/state duplication; foreign
turns and progress reads were denied before execution. One-second read-only stage
observation was enabled, so these are service-plus-observer measurements, not pure
inference. Full durations11.019–27.285s, P50=19.284s, nearest-rank P95=27.285s, n=6
mixed business turns. First advanced public stage5.042–7.112s; initial preparation
is not counted as meaningful provider progress. This small cohort establishes no
causal full-response improvement or production latency/cost admission.

Progress uses exact owned task/message IDs, active/retention checks, no-store
responses and only fixed execution enums. Owner/task changes abort polling; read
failures do not resend messages. Final answers appear only after validated atomic
commit. This is stage display, NOT streaming unvalidated LLM text or early cards.
Final local gates:Backend1715, Contacts7, Web162, API Ruff including migrations,
Web ESLint and isolated production TypeScript/build. Browser fresh snapshot still
reports unrelated pending bulk publication confirmations; no UI acceptance claimed.

Remaining bottleneck is model generation/round trips and occasional correction.
Do not install the rejected prefetch profile or advertise an end-to-end speed SLA.
Keep only the tested original immutable owner GPT profile, production admission
false, existing3300/8300, source data/history and unrelated permissions unchanged.

Post-deploy acceptance did NOT pass on the first rental response: it called two
successful still-current observations expired. The original three main submits
are retained without rewriting. Their structured validation success is not a
behavioral success. UTC expiry fell on the prior calendar day while model context
provided only Singapore's date; this read-view ambiguity is corrected by full
Singapore current time, a server-calculated read-time freshness status and a
Singapore-offset expiry representing the SAME instant. Raw persisted expiry,
cache TTL and validators remain unchanged. Boundary tests cover local midnight,
real expiration, missing/naive timestamps and source immutability. No new keyword
repair, fresh TTL, fabricated itinerary or disabled validator is introduced.

The next frozen two-turn cohort also remains failed: its first reply repeated the
same20-minute clause for two aliases of one measured station query, omitted exact
span offsets and exhausted correction budget. Its second reply was dependent on
that failed first turn and cannot establish a completed journey. A saved read-only
counterfactual now binds one occurrence per explicit reference ONLY when count,
reference signature, current endpoints/provider/time/full itineraries/task/catalog/
preference identity all prove the same measured reference query. It changes no
reply, number, source or state and passes the existing full travel validators.
Different queries/numbers, expired data and missing references stay rejected.
New first-submit acceptance must follow; do not count this counterfactual as a new
independent model success or erase the original failure.
