# PropertyGuru local RSS import completion evidence

Completed on 2026-09-15.

## Delivered

- Added `propertyguru_rss` as a registered, exact-origin acquisition adapter.
- Added a strict administrator-uploaded RSS/XML parser with 2 MB and 500-item
  limits, DTD/entity rejection, required listing identity/address fields, and
  HTTPS PropertyGuru-origin enforcement.
- Stored each accepted RSS item as content-addressed immutable XML evidence and
  sent parsed records through the existing Acquisition Review boundary.
- Recorded source, actor, filename, item counts, created/unchanged revisions,
  incomplete coverage, zero detail-page requests, and zero imported media.
- Added a local Admin upload panel with an explicit personal/non-commercial
  acknowledgement and a direct link to the PropertyGuru RSS terms.
- Enforced local/development/test-only import on the server. The adapter cannot
  enter the network Worker or enable a collection schedule.

## Explicit non-goals

- No automated PropertyGuru listing-page crawl, CAPTCHA bypass, browser
  impersonation, contact extraction, or image download.
- No claim that an RSS snapshot represents complete inventory or proves that a
  missing listing is unavailable.
- No production or commercial use without the required PropertyGuru permission.

## Real data and API evidence

- The official rental RSS endpoint returned Cloudflare HTTP 403 to a normal RSS
  client, so the product does not disguise or retry that request as a browser.
- A synthetic two-item official-format snapshot imported through the HTTP
  contract with status 201 and produced two pending Review revisions.
- A real UAT PostgreSQL transaction produced one source, two items and two
  revisions; importing the same file again produced zero new revisions and two
  unchanged items. The transaction was rolled back, leaving no PropertyGuru
  source or test records and preserving 213 existing listings.
- Production-environment import returned 403; network Worker submission and
  schedule activation returned bounded adapter errors.

## Browser evidence

- Chrome 153 loaded `/admin/acquisition` and exposed the upload-only panel,
  limitations, terms acknowledgement, size/item limits, and pending-Review copy.
- Without a selected file, the import action remained disabled before and after
  acknowledgement.
- At 390 px, document width equaled viewport width. Page-error and console-error
  collections were empty.

## Automated gates

- Backend: 377/377 tests; Ruff passed.
- Web: 81/81 regression tests; ESLint reported zero errors and four pre-existing
  image-optimization warnings; Next.js 16.3.5 production build passed.
- Framework: 89/89 tests; qualification: 42/42; SPEC-001 dry-run passed.

## Rollback

Deploy the previous application revision. This change adds no database migration.
If a local test import was intentionally committed, retain its immutable evidence
or reject it through the existing Review workflow; do not delete audit history to
simulate rollback.
