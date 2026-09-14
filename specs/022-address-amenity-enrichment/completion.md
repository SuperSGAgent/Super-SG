# M06 local completion evidence

- Migration round-trip: `20260914_0024 → 20260914_0025 → 20260914_0024 → 20260914_0025`.
- Backend: 321 tests passed; Ruff passed.
- Web: 67 tests passed; ESLint had no errors; production build passed.
- Framework: 89 tests passed; qualification 42 tests passed; SPEC-001 dry-run passed.
- PostGIS transaction: all five registered categories returned one nearby place; a duplicate Hawker record counted once; straight-line method was explicit.
- Invalidation: a second manual geo revision marked the previous amenity summary stale.
- Failure fallback: provider timeout preserved the previous counts and expiry while recording stale/failure state.
- Protected API: administrator paths returned 200 and unauthenticated access returned 401; UAT records were removed.
- Worker: `listings.enrich_amenities` completed once on its first attempt and stored JSON-safe timestamps; UAT task/run/geo/place/summary records were removed.
- Chrome: Admin listing dialog rendered the M06 controls; an unresolved area never published coordinates; recompute was disabled; 390px view had no horizontal overflow; page and console error lists were empty.
- Existing canonical listings were not bulk geocoded because their addresses are only area-level labels.
