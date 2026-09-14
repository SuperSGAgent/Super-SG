# M07 local completion evidence

- Migration round-trip: `20260914_0025 → 20260914_0026 → 20260914_0025 → 20260914_0026`.
- Backend: 334 tests passed; Ruff passed.
- Web: 69 tests passed; ESLint had no errors (four pre-existing image performance warnings); production build passed.
- Framework: 89 tests passed; qualification 42 tests passed; SPEC-001 dry-run passed.
- Deterministic provider transaction: a 28-minute two-leg itinerary was stored; the identical request hit cache; cross-tenant access was rejected; a preference revision change hid and invalidated the old result; the transaction was rolled back.
- Real route worker: without a configured OneMap token, the tool and workflow ended failed with `ROUTE.PROVIDER_NOT_CONFIGURED`; zero fabricated route rows were created and all temporary data was removed.
- Protected API: unauthenticated access returned 401; exact postal-code resolution returned 201; unsupported `arrive_by` returned 422 with a stable error code; UAT records were removed.
- Chrome: destination resolution was completed by an actual click against the API; the ranked-batch button enabled only after exact resolution; 390px viewport had no document overflow; page error list was empty. Historical 400/404 console entries were traced to an expired injected task and the existing non-UUID local shortlist identity, not the M07 requests; the final destination GET/POST requests were 200/201.
- Provider reachability: the official route endpoint returned 401 without authentication, which matches the intentionally disabled local provider state.
- Existing public listing facts were not changed by M07.
