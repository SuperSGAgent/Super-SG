# Direct acquisition sources only — completion evidence

## Delivered

- Removed the 99.co upload endpoint, parser/service, repository commands,
  executable source registration, Web client, Admin controls, fixture, and
  dedicated regression suite.
- Added migration `20260915_0035`, which retires and disables existing 99.co
  source rows while preserving immutable jobs, revisions, decisions, and raw
  evidence.
- Source administration now returns enabled sources only and schedule updates
  require an enabled source.
- Retained the three direct adapters: Shichengzufang, RentInSingapore, and the
  bounded Hozuko sitemap adapter.

## Verification

- Migration round trip: `0034 → 0035 → 0034 → 0035`.
- Backend: 383 passed; Ruff passed.
- Web: 83 passed; ESLint had no errors and four pre-existing image performance
  warnings; Next.js production build passed.
- Framework: 89 passed; qualification: 42 passed.
- Live protected source API returned exactly the three enabled direct adapters;
  the retired 99.co endpoint returned 404.
- API/Web restarted from the edited checkout; health and Admin returned 200;
  CORS preflights for localhost and 127.0.0.1 returned 200.
- Fresh Chrome tab showed only the three direct sources. Desktop width matched
  document width; at 390 px, `scrollWidth` was 390. Page and console errors were
  empty.

## Data safety

- No active acquisition job existed during migration.
- The rejected synthetic 99.co UAT evidence remains auditable under its retired
  disabled source. No acquisition history was physically deleted.
