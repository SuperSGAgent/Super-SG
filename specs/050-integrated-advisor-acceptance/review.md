# M6 observed local acceptance — protected delivery tracked separately

## Source/deployment

`feature/SPEC-050-integrated-advisor-acceptance` based on actual merged M5 main b3386b6. Edited checkout `super-sg-phase-ab-m6`, Web3900/API8900, distinct public/route workers, no acquisition/contact worker. New isolated `phase_ab_m6_uat`56332 restored from a read-only original inventory dump and migrated0035→0040. Original business3000/8000 remained unchanged; original DB read-only revision reconfirmed0035 after live tests. Formal main remains0039 until this PR's own guarded merge and postmerge verification.

User-supplied OneMap credential is reused from backend private600 configuration only; not in Git, Web, screenshots or committed evidence. Same four existing local-UAT Admin permissions were reissued for one hour when the previous token expired, without changing auth policy.

## Local gates

- Complete backend **1038 passed =1031general +7contacts**, no skips, final same-environment logs `m6-final-backend.log`/`m6-final-contacts.log`. Ruff fullsrc/tests passed. New PG public-pipeline module23 tests, plus pure control/provider tests included in the full total.
- Prior full run had4 queue/cache timing-related failures. A focused same-env30-test rerun passed without code/test changes, then the complete same-checkout/env suite passed1038. This establishes verified recovery, **not a demonstrated root-cause fix**. Failed logs retained; no guards/assertions skipped or weakened. Earlier test HTTP mocks were made explicitstatus200 after typed Provider status handling; production validation was not bypassed.
- Final Web **151 passed**, ESLint and actual-env Next production build passed. A mistaken `npm test` invocation failed because this repository has no test script; the documented actual command `node --test src/lib/*.test.mjs` then passed151. Do not count the failed invocation as a passing check.
- Framework89 passed, qualification42 passed, validate passed; SPEC001 dry run passed earlier. No production dependency change/new platform.

## Real public event chain, not a fixture

- Read-only-copy baseline **227 canonical ads,213published/14draft**, all227 canonical availabilityNULL. Publication and search projection activity are not proof of currently available rentals. Original property postcodes were missing; do not manufacture precise points from area labels.
- Actual Admin official Sync imported NEA129records/123nonconstruction usable facilities. Snapshot source coverage2025-11-07/release2026-10-19 retained separately from fetch2026-10-20; registry/TTL/license limits unchanged. Four other registered-type-but-unconfigured categories remainunknown.
- Existing real ad0112cc6d-cfca-4181-973a-d438a7c6b1ee explicitly says block925 JurongWestSt92 in captured title/description. Actual Admin Edit+Save appended an audit reason and standardized only that source-backed address. StatusNULL/rent/source capture were not promoted or rewritten. New property coordinates were empty until the worker resolved an exact building via OneMapv2.
- Real provider result:925JURONGWESTSTREET92/NANYANGEMERALD/640925, precise current geo; automatic POI job produced **1hawker within1km,nearest909.4m straight-line**, no claim of walking time/operating hours. Geo→POI completed without manual recompute or injecting a geo fixture.
- Actual public searchHTTP **1**, latency **130ms**;3 completed public jobs after fresh-geo reuse. Replaying the exact Admin enqueueUUID returned the same job; fresh qualified geo reused, actualHTTP remained1/cacheHits1. Public/route ledgers separate. Source snapshots and all per-query/lease/context fences additionally covered by actual PG with explicit NOT_LIVE fault providers.

## Real renter journey and denominators

Guest taskabdc951a-de10-42f3-b895-57b71b21315d uses copied real inventory, not the labelled M5 synthetic ad. Chinese/mixed request:two people/private ordinary room/budget1500/Pioneer/NUS/soft60min/no cooking requirement. Candidate-driven privacy question; reply corrects budget1600/adds private room/2026-11-01/12months without losing previous facts. No suitable Pioneer candidates; user-style explicit consent changes area toJurongWest, not silent relaxation.

- Five actual conversation turns: **2rules fallback,1validated model,2explicit controls**. First two model proposals failed validation; visible notice truthfully retained safe literal requirements. Third model proposal passed. Preview controls are not advertised as valid extraction/model proposals. Each still uses the existing bounded extraction call.
- Corresponding persisted chat workflow elapsedms:6888,6086,2697,2480,2678. These include model/validation/search orchestration, not raw DB-only latency. Route workflow totals2205/1182ms, distinct from actual provider latency. Tiny sample, not a performance SLA.
- Current scoped search **1candidate,0eligible,1needsverification,0knownhardfail/rejected**. Disclosed **0confirmed/0alternatives/1preview**. Known hard failures in that one disclosed candidate **0/1**; this does not prove all market facts or justify promotion.
- Selected evaluation has11criteria:3notapplicable,8applicable; **5pass/3unknown** among applicable. Projected field statuses **1present/10missing/3ambiguous** out of14. Card additionally calls out the unknown double-occupancy policy. Missing double total rent/occupancy/lease stayed unknown, despite raw source advertising a price; no guessed all-in cost.
- Actual route controls initially mode/time blank. Explicit transit/depart_at2026-10-21T09:00+08/maxwalk2000/maxtransfers2, actual multiple-building confirmation selects NUSFrontierCanteen119077. Exact origin/current geo above; real route **50.2min,walking11.3min,2transfers**. Two completed private batches for revisions4/5,2actual routeHTTPs. Actual mean654.5ms/P95≈1071.65ms across just2samples; not representative-load evidence. No new provider calls on expanding disclosures.
- Route completion preserves explicit preview, updates recommendation facts, and keeps double rent/occupancy/lease/policy unknown. Aggregate Admin shows only counts/cache/latencies/budgets, no private identities. Provider monetary charges unpriced, not claimedzero.

## Actual UI and discovered fix

- Desktop1440 and mobile390 screenshots inspected:bb566b64-79d7-403c-a3f2-c8aa71255320.png; mobile expanded actual route2c3fc625-bcdf-4ac9-b9e0-fac3db1beab1.png. Mobile docwidth390==viewport390; full bounded route legs/source/query/expiry readable. Admin mobile health53ba5902-6b83-4e43-a9f0-c17287da83c9.png inspected, doc390.
- Fresh postrestart page errors[]; captured relevant API200/201/202. Console retains5 historical static-chunk500s at06:21:46–47Z from rebuilding the isolated server while its previous build was still running; current rebuilt/restarted journey06:26+ has no new console errors. Historical failures are not claimed absent; new-process baseline distinguished. Restart helper initially refused a path case difference (`projects`/`Projects`) before any stop; verified samefile identity then restarted only own Web3900.
- Actual UI found client parsing discarded `control` status, incorrectly adding an AI label. Fixed exact API mapping, added two behavioral Web cases, rebuilt/restarted the served checkout and sent a fresh control: no AI attribution, no false new preference; actual route still completes. No business architecture/rank-weight change.
- Legacy copied real media cannot be privately signed: target test storage has no original objects; original source bucket ispublic. Existing privacy guard correctly returns unavailable, no publicURL fallback. Original bucket/config not mutated. Cards show honest mediaunavailable. Positive private-storage signing/copy and denial/expiry remain complete-suite integration evidence, **not a claim that copied real photos loaded**. Media migration is a separately scoped data operation.

## New scope and delivery boundary

User's parks/sport/hospital/mall/education/study expansion is recorded in SPEC051 and workspace guide supplement. Those sources, renter evidence and personalized criteria are **NOT_IMPLEMENTED**, not covered by this M6 pass. Preserve requested categories as follow-up scope rather than treating enum registration or source discovery as delivery.

Local evidence resides privately under `/tmp/super-sg-phase-ab-evidence`; only sanitized facts are committed here. This review proves local source/Provider/browser acceptance, not pending final-headCI, merge or formal-main verification. Those must be observed separately before reporting M6 delivered.
