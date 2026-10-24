# SPEC072 — Locality-aware retrieval and appropriate room offers

User4422 authorizes investigation and optimization after the actual four-turn
Jurong East → International Business Park → Chinatown journey. Baseline main
2c524d4; retain GPT-only named-local-owner scope, historical failures and schema0047.
Reuse existing OneMap, PostGIS, source observations, screening and route tools;
no new vendor, paid key, framework or autonomous contact.

## Proven baseline

Private evidence074/latest-real-tests and inventory-coverage capture original
requests, replies, values, tool parameters/results before any repair.

- The first1500 request saved only budget and workplace: neither rental object nor
  privacy was established. Shared-bedroom400 offers were returned as budget leads.
- Explicit private-room refinement was then saved, but retrieval still returned
  far northern offers after a workplace change. Jurong East and Chinatown are not
  in the controlled area catalog; destination hints only use catalog-resolved names.
- The adviser reads only five rows after a50-row preselection; ranking can replace
  relevance with cheaper/better-documented remote offers. Existing address fragments
  are not spatial nearby coverage, and parent district labels are not coordinates.
- The real213 published records have only1 current usable precise geo fact. A1200
  Jurong East condo single-room advertisement exists but its privacy is unknown:
  the evidence extractor misses explicit单间/source-category facts. Its bare source
  price also lacks independently verified monthly-period evidence.

## Ordered implementation

### 1. Locality/reference and candidate recall

Create one extensible server-owned area/station alias catalog, shared by retrieval
and commute reference resolution. A known area without a user-specified endpoint
uses its MRT station as an explicitly disclosed *reference*, never as the tenant's
actual employer/home address. Exact building/postal/campus input takes precedence;
do not overwrite the user's original destination or impose an MRT housing condition.
Only publish coordinates from actual provider-verified precise station endpoints;
no guessed coordinates or area centroid. Multiple exits/platforms in one registered
station complex need not force a user form; the chosen reference point is labelled.

Use full current published inventory before paging/ranking. Combine evidence-bound
spatial proximity where precise coordinates exist with separately attributed source
area/station links when they do not. Do not quietly fill a requested locality with
remote cheaper rooms. Keep exact-location matches, regional leads lacking coordinates,
and outside-area alternatives distinguishable. Any default radius is an explicit
retrieval assumption, not a confirmed renter hard constraint or commute proof.
Report usable-geo/unknown coverage and bounded returned count; never claim all market
housing or precise distances for unlocated ads. Existing hard requirements still hold.

Audit whether existing property identities can safely accept enrichment from source
postal evidence. Shared area-level properties, conflicting/multiple address offers or
unproven identifiers must not be assigned one listing's coordinates. Preserve source
observations and append auditable geo facts only for independently supported identities.
If evidence is insufficient, retain and disclose the data gap rather than fake coverage.

### 2. Offer/price semantics

Separate private-bedroom, shared-bedroom, bedspace and whole-unit offers and their
price basis before comparing budgets. Recognize explicit单间 and source category
evidence; conflicting or multi-offer advertisements stay uncertain. Do not promote
a bare price to verified monthly/private-room rent without supporting source evidence.

For ordinary unspecified room-seeking, compare private rooms first as a labelled
provisional adviser default, not a fabricated confirmed user preference. Explicit
bed-sharing/bedspace/whole-unit wishes override it. The rule is not an arbitrary
1500-price threshold, and it must not require spending the whole ceiling. Maintain
price ceiling versus ideal, privacy, capacity, location and exclusions independently.
Do not choose a cheap per-bed quote as if it buys an exclusive room; do not suppress
local plausible leads solely because their missing facts need verification.

### 3. Qualification and delivery

Preserve the actual four-turn failure, then verify reply/state/query/returned-offer
consistency in a complete-data clone. Test Jurong East/Chinese alias, Chinatown,
different station exits, user-specified exact endpoint override, destination switching,
no radius/minute hardening, no coordinate inference for generic shared properties,
pagination coverage and removal of explicit location limits. Test private vs bedspace,
mixed price/room ads, unknown monthly basis, genuine cheap private rooms, explicit
sharing and whole-unit/family requests. Replay/tenant isolation/history stay intact.

Run each stage's complete appropriate backend/Contacts/Web/lint/build gates before
the next, then freeze new journeys for first-submit actual-model/Chrome desktop390px
acceptance. Keep every failure, distinguish repair from independent evidence, qualify
the exact immutable local GPT prompt snapshot. Final-head four CI, protected terminal
merge receipt and serving-main verification are required. Back up main and preserve
inventory, tasks, media, permissions and prior failed production latency admission.

No schema change is currently proposed. Any necessary migration or new persistent
business contract requires an explicit amendment before implementation.

## Retrieval boundary clarification after first-submit UAT

A provisional private-room scope applies to discovery, not an explicit request to
revalidate an owned previously observed whole-unit candidate. Do not let that
default veto a direct selection. Source category 单间租房 is weaker than explicit
搭房/床位 wording; hard private-room requests cannot compare a contradictory room/bed
quote as if it purchased a private room. Soft wishes must not become exclusions.
Multiple anchors cannot silently elect a primary target. A single residential area
can also use the public MRT reference without creating a personal commute destination.
Reference disclosure does not establish the renter's required distance radius.
When no appropriate area leads exist, an exact office-building question does not
repair missing inventory and should not be presented as required input. Offer useful
comparison or an optional wider search instead. Rent ceilings remain rent ceilings
unless the renter explicitly made them all-in budgets.

Final human review retained another mixed-offer defect: a multi-address BLK311/302
advertisement has independent postal identifiers and party quotes, not one private
room price. Read-time evidence marks multiple-premises quote association as conflict;
private-room comparison omits it rather than comparing its cheapest number. This is
not geocoding or source rewriting. A future offer-level normalization can recover
individually evidenced rooms without relaxing this association boundary.
