# M5 observed implementation evidence — not live-route acceptance

## Isolated deployment and local gates

Edited checkout super-sg-phase-ab-m5; Web3800/API8800 and dedicated phase-ab-m5-route-worker; independent database phase_ab_m5_uat at56332 migrated0038→0039. Existing language provider retained. Original business3000/8000 and schema0035 unchanged; formalmain still M4/0038. No dependency/new infrastructure added.

- Latest complete backend **1008 passed =1001general +7contacts**, no skips. Logs m5-frozen-backend.log/m5-frozen-contacts.log under private local evidence directory. Ruff entire apps/api passed. One upstream Starlette/httpx deprecation warning remains, not a test failure.
- Web145 passed, ESLint clean, Next production build passed. Framework validate/test/qualification and SPEC001 dry run passed. Web production audit0; Locked Python production audit: no known vulnerabilities.
- Actual disposable PostgreSQL20 tests: qualified internal10 before displayed3; ninth candidate promotion; hard-fail exclusion; owner/current-pool binding; replay/cache accounting; in-flight preference/geo/source/catalog fences; slow old time; task/day/global concurrency limits; append expired cache history; 429 retry/dead letter; auth circuit after1 actual attempted fixture call; reclaimed lease rejection; private purge/public evidence and anonymous budget retention; dedicated worker identity, plus destination replacement during an actual in-flight fixture request. Expanded targeted PG20 passed; final full1008 suite then passed including the destination fence and five malformed-measurement regressions. Provider fixtures explicitly NOT_LIVE_PROVIDER.
- Two additional pure contract tests prove route overlay recomputes hard/soft aggregate truth and serializes through its typed SearchScreening wire. Initial test fixture enum/group and missing explicit test environment were corrected without weakening production guards. Final full1008 passed after the fix.

## Actual Chrome and public provider evidence

- Actual guest UI natural-language request: intent200/task201/rental-chat200/task update200. This particular language proposal only partially passed validation; UI truthfully disclosed fallback and retained budget1500/commute30/public transport/NUS/one occupant, asking rental-mode clarification. This is NOT reported as a fully valid model-proposal case.
- Route panel status/destinations/latest-batch GET200. Mode and departure initially blank; no silent08:30. Missing route credential shows clear pending/unconfigured notice and disables compute.
- Actual public OneMap postal119077 lookup POST201 returned multiple buildings. User-style click selected NUS FRONTIER CANTEEN; confirm POST200. No area center substituted. Explicit transit +2026-10-21T09:00 Singapore input was filled; compute remained disabled because provider is unavailable. No actual routing call was made.
- Desktop1440 and mobile390 screenshots inspected:05bfd8dd-b4f8-408d-af5a-661a79a9c0e6.png and0777847a-5fa5-457c-b89a-d8dd096cbd58.png. Mobile document width390; viewport capture includes route inputs and honest degraded notice, not a claim to capture hidden contents. Page errors[] and console[]; all relevant captured API responses200/201. Local evidence m5-chrome-network.json.

## Remaining gates / honest handoff

**Blocked: no effective OneMap route token.** User notified (Telegram4042); never requested account/password and never fabricated real-provider evidence. Positive actual-route completion/re-ranking UI, live provider latency/cost and route-enabled main verification remain UNVERIFIED. This PR is a draft for review/CI, not merge-ready M5 completion. No guarded merge until the actual provider gate passes. M6 public approval→geo→POI automation/integration acceptance remains separate, not implemented by reserving outbox kinds.

## Final provider-contract hardening

Checked the official [OneMap routing contract](https://www.onemap.gov.sg/apidocs/routing): fixed routing endpoint, Authorization header, public-transport date/time and walking preference mapping are retained. Tightened malformed measurements: missing/invalid transfer count or leg duration/distance/mode is unavailable, never invented zero. Walking time can be derived only from fully typed, recognized leg modes/durations; missing walking distance also fails closed. Five additional response-contract regressions cover these omissions. This documentation check is not a live-route call.

Final full1008 backend gate also includes a response-level walking-limit regression for both walk and transit: bounds are checked against returned measurements, not merely forwarded as query parameters. Refreshed actual UI retained the confirmed destination, did not fill a departure time without an accepted route scenario, and remained disabled/unavailable; no route was billed.
