# M5 observed implementation evidence — not live-route acceptance

## Isolated deployment and local gates

Edited checkout super-sg-phase-ab-m5; Web3800/API8800 and dedicated phase-ab-m5-route-worker; independent database phase_ab_m5_uat at56332 migrated0038→0039. Existing language provider retained. Original business3000/8000 and schema0035 unchanged; formalmain still M4/0038. No dependency/new infrastructure added.

- Latest complete backend **1008 passed =1001general +7contacts**, no skips. Logs m5-frozen-backend.log/m5-frozen-contacts.log under private local evidence directory. Ruff entire apps/api passed. One upstream Starlette/httpx deprecation warning remains, not a test failure.
- Web148 passed (including3 exact disclosure-fence regressions), ESLint clean, Next production build passed. Framework validate/test/qualification and SPEC001 dry run passed. Web production audit0; Locked Python production audit: no known vulnerabilities.
- Actual disposable PostgreSQL20 tests: qualified internal10 before displayed3; ninth candidate promotion; hard-fail exclusion; owner/current-pool binding; replay/cache accounting; in-flight preference/geo/source/catalog fences; slow old time; task/day/global concurrency limits; append expired cache history; 429 retry/dead letter; auth circuit after1 actual attempted fixture call; reclaimed lease rejection; private purge/public evidence and anonymous budget retention; dedicated worker identity, plus destination replacement during an actual in-flight fixture request. Expanded targeted PG20 passed; final full1008 suite then passed including the destination fence and five malformed-measurement regressions. Provider fixtures explicitly NOT_LIVE_PROVIDER.
- Two additional pure contract tests prove route overlay recomputes hard/soft aggregate truth and serializes through its typed SearchScreening wire. Initial test fixture enum/group and missing explicit test environment were corrected without weakening production guards. Final full1008 passed after the fix.

## Actual Chrome and public provider evidence

- Actual guest UI natural-language request: intent200/task201/rental-chat200/task update200. This particular language proposal only partially passed validation; UI truthfully disclosed fallback and retained budget1500/commute30/public transport/NUS/one occupant, asking rental-mode clarification. This is NOT reported as a fully valid model-proposal case.
- Route panel status/destinations/latest-batch GET200. Mode and departure initially blank; no silent08:30. Missing route credential shows clear pending/unconfigured notice and disables compute.
- Actual public OneMap postal119077 lookup POST201 returned multiple buildings. User-style click selected NUS FRONTIER CANTEEN; confirm POST200. No area center substituted. Explicit transit +2026-10-21T09:00 Singapore input was filled; compute remained disabled because provider is unavailable. No actual routing call was made.
- Desktop1440 and mobile390 screenshots inspected:05bfd8dd-b4f8-408d-af5a-661a79a9c0e6.png and0777847a-5fa5-457c-b89a-d8dd096cbd58.png. Mobile document width390; viewport capture includes route inputs and honest degraded notice, not a claim to capture hidden contents. Page errors[] and console[]; all relevant captured API responses200/201. Local evidence m5-chrome-network.json.

## Initial credential gate (resolved by controlled UAT below)

**Historical initial blocker: no effective OneMap route token.** User notified (Telegram4042); never requested account/password and never fabricated real-provider evidence. Positive actual-route completion/re-ranking UI, live provider latency/cost and route-enabled main verification remain UNVERIFIED. At that checkpoint the PR was a draft, not merge-ready; the later evidence below supersedes this blocker. M6 public approval→geo→POI automation/integration acceptance remains separate, not implemented by reserving outbox kinds.

## Final provider-contract hardening

Checked the official [OneMap routing contract](https://www.onemap.gov.sg/apidocs/routing): fixed routing endpoint, Authorization header, public-transport date/time and walking preference mapping are retained. Tightened malformed measurements: missing/invalid transfer count or leg duration/distance/mode is unavailable, never invented zero. Walking time can be derived only from fully typed, recognized leg modes/durations; missing walking distance also fails closed. Five additional response-contract regressions cover these omissions. This documentation check is not a live-route call.

Final full1008 backend gate also includes a response-level walking-limit regression for both walk and transit: bounds are checked against returned measurements, not merely forwarded as query parameters. Refreshed actual UI retained the confirmed destination, did not fill a departure time without an accepted route scenario, and remained disabled/unavailable; no route was billed.

## Controlled live-provider acceptance — 2026-10-20

User-supplied token stored outside Git in backend-only mode600 private configuration; never echoed, committed, put in Web env or returned by API. Restarted only the isolated M5 API and dedicated worker, preserving existing settings. Runtime/source/DB identity and health/readiness verified; original business remains0035.

Actual Chrome on3800 submitted route batches for the existing explicitly NOT_REAL rental fixture using its audited public building origin (2ClementiLoop,129809) and an actually selected public OneMap NUS Frontier Canteen destination119077. This proves an actual route between real public endpoints, NOT that this synthetic fixture is a real rental listing.

- Explicit transit,2026-10-21T09:00+08, maxwalk2000m/transfers2: actual OneMap HTTP success,1776s total(29.6min),906s walking(15.1min),1transfer. First provider580ms. Canonical preference change created a second isolated context/request133ms, not reuse across revisions.
- A new batch at identical owner/task/preference/endpoints/time/constraints reused the exact cache UUID; outbox payloadcache_hit=true and actual provider ledger remained2. No extra paid/remote attempt claimed.
- Explicit10:00+08 query created a distinct cache and actual third HTTP request615ms,1746s(29.1min); no09:00 contamination. Four completed batches,3real provider attempts,3cache facts; sanitized local m5-live-proof.json records IDs/times/counts, no credentials.
- Worker appended immutable recommendation snapshots; actual card updated from29.6 to29.1min. Unverified monthly pricing, lease/date/privacy remained pending, not fabricated as satisfied. Full Top10/before3 promotion remains actual PG with provider fixtures, not a claim of10 live candidate routes.
- Actual desktop/mobile screenshots inspected:29e4acc0-d9ed-43b6-adbf-9070d5e6e517.png(mobile390/doc390) and872b1a89-463e-405e-b6eb-6ebbd4523c37.png(desktop1440). Page errors[]/console[]. Relevant queued/progress and task endpoints200/201/202. Initial multi-turn language proposals had truthful fallback notices; these are not asserted as fully valid LLM proposals.
- Visual verification identified missing provider/query/expiry disclosure in the advisor view despite backend evidence. Added expandable evidence for at most3 disclosed current recommendation cards, exact bound cache IDs/current context/expiry only; unexposed internal TopN candidates cannot leak into evidence rows. Three dedicated frontend regressions prove scope, expired/wrong cache and stale context rejection. New build/browser gate recorded after the change.

Credential gate is now resolved. Final-head4CI/protected merge and formal-main postmerge UAT remain separate delivery gates; M6 public event integration and real-inventory acceptance are not claimed complete here.

Final expanded evidence UI build passed148 Web tests, cleanESLint/Next production build, Framework89/qualification. Actual click-open evidence inspected at1440 and390px:97f11ba3-9b65-4341-8282-7783f4e7bf85.png and25dc0176-e3f0-4b26-8597-aac848e98663.png; provider/version,09:08:35SGquery/09:23:35SGexpiry, bus189/97 legs and explicit29.1min/15.1minwalking/1transfer visible, docwidth390/errors[]/console[]. No extra provider requests from reload/opening disclosure.

Final-head0013c2a hosted Backend failed only the unchanged Storage integration timing test: signed URL TTL1s had already expired on its first read (1007other tests passed). Retained failed log privately. Corrected the test to TTL5s and expiry wait6.1s, keeping all private-public denial, signed-valid bytes, signature-tamper denial and actual-expiry denial assertions. Full same-environment backend1008 then passed (m5-token-final logs); no storage implementation or test gate disabled.
