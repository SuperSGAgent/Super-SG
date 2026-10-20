# SPEC-051 — Lifestyle evidence expansion

Status: scoped / NOT_IMPLEMENTED. User authority: 2026-10-20 request for parks, sport, hospitals, malls, education/study and other decision-relevant rental information. Supplemental to approved Phase A/B B0–B7. M6/SPEC050 remains independently unfinished; its local checks do not validate this extension.

## Boundary and existing solutions

Reuse PostgreSQL/PostGIS, registered official snapshots, approved public geo→POI jobs and tenant-private route services. No new map platform, paid dependency, arbitrary external URL, crawler/contact worker or original-business cutover. Check current branch/runtime/contracts before implementation; align onto delivered M6 main before this feature's protected PR.

## Product contract

1. Support separate parks, sport facilities/subtypes, hospitals/clinics, shopping malls, schools/childcare and libraries/study-space categories alongside current everyday/transit categories. A missing source is explicit unknown, not support inferred from enum names.
2. Approved source registration binds exact dataset/theme ID, owner, geometry semantics, permitted fields, licence/attribution, geographical/subtype coverage, source-age/fetch policy, quota and retention/deletion. OneMap token or theme-directory visibility alone does not establish import permission/completeness/freshness.
3. Initial verified candidate sources: NParks Parks point dataset `d_0542d48f0991541706b58059381a6eca`; SportSG point dataset `d_9b87bab59d036a60fad2a91530e10773`. Both official pages and Open Data Licence checked 2026-10-20, neither adapter is implemented yet. NParks points are representative, not entrances; SportSG excludes DUS, not exhaustive gyms. OneMap catalogue HTTP200 lists `moh_hospitals` and `libraries`; content/licence/freshness gates pending. School/mall/other source candidates remain unverified; do not hardcode sample records or convert search hits into complete coverage.
4. Extend typed facility/summary DTOs and source coverage model before changing behavior. Append-only snapshots and geo-revision/expiry fencing remain mandatory. Invalid, partial, stale or failed data cannot create a zero/verified match. Strategy changes invalidate prior summaries/recommendations using explicit policy versions.
5. Multi-source categories retain a source-version set and merge only qualified coverage; no last-source-wins overwrite. Deduplicate venues across datasets with audited mappings while keeping genuine separate facilities; multiple entrances do not multiply venue counts.
6. Shared bounded proximity uses qualified listing geo and explicit radius, straight-line method and facility geometry semantics. Claim nearest only within eligible coverage/range. Never derive walk minutes from point distance, infer access from park centroid, or infer hospital emergency service/school eligibility/opening/fees from facility existence.
7. Renter-facing current recommendation/detail/comparison expose a bounded relevant evidence subset and unknowns, not just Admin health. Evidence endpoints enforce existing ownership/disclosure boundaries; no internal shortlist/tenant destination leaks.
8. Explicit amenity preferences use existing criteria/hard gates/three-level importance, candidate-aware next question and versioned ordinal explanations. No universal livability score/count-based default weighting or fabricated match percentage. Unknown hard conditions remain pending; no soft alternative disguises hard relaxation.
9. Preserve recall50/route10/display3 and existing1km summary default. Shared public snapshots/caches are reused by property; user POI route requests need explicit scenario and bounded separate accounting, never automatic50×categories network fan-out. Costs unpriced until actual price contract.
10. Quality backlog includes known vs all-in monthly costs, deposits separately, occupancy/privacy/owner sharing/bathroom/cooking/visitor/pet/lease/move-in and source availability/duplicates/media. Reuse existing source evidence/Review; absent data does not become true via LLM. Environmental noise/construction/access claims require distinct evidence, not inference from roads/nearby features.

## Required delivery

051-A registered source/geometry/coverage adapters and complete source proof; 051-B bounded renter evidence/detail/comparison; 051-C preference/evaluation/question/rank integration and scoped source-backed rental-quality backlog. All requested categories remain tracked even when no qualified source is available. No completion claim until each required behavior is implemented or explicitly reported blocked by a concrete unavailable source.

Each batch: new SPEC contracts, appropriate migrations, actual source/PG failure/expiry/dedup/privacy evidence, Chrome desktop/390px/network/error proof, complete repository gates, final-head4CI, guarded protected merge and formal-main runtime proof. Original0035/3000/8000 stays untouched unless separately authorized.

Sources:
- https://data.gov.sg/datasets/d_0542d48f0991541706b58059381a6eca/view
- https://data.gov.sg/datasets/d_9b87bab59d036a60fad2a91530e10773/view
- https://data.gov.sg/open-data-licence
- https://www.onemap.gov.sg/apidocs/themes

Detailed Chinese product/source/acceptance supplement: workspace `Super-SG-Lifestyle-Enrichment-Addendum.md`.
