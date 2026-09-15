# RentInSingapore local acquisition completion evidence

Completed locally on 2026-09-15; protected PR and formal-main evidence are
appended after CI.

## Delivered

- Registered `rentinsingapore` on the exact `rentinsingapore.com.sg` origin.
- Added public whole-unit/room discovery, forward pagination, detail parsing and
  same-origin gallery collection through the existing evidence/Review pipeline.
- Captured rent, address, publication date, category, bedrooms, optional
  bathrooms/area, furnishing, availability, occupancy, MRT, postal code,
  source tags, matching codes, source coordinates as unverified evidence, and
  non-contact description text.
- Excluded phone/WhatsApp/contact lines and promotional external URLs from the
  parsed description; no acquisition contact row is created.
- Enforced local/development/test-only execution, exact public paths and a
  server-side 2-second minimum request interval. The source defaults to 3
  seconds, 20 items, 2 pages and disabled scheduling.
- Bound Job snapshots to the selected source adapter/domain so a client cannot
  submit one allowlisted snapshot under another source identity.

## Real source and UAT evidence

- Public robots allows the site while excluding `/admin`, sign-in and `/api`;
  the adapter excludes those plus account/user/contact-number/premium paths.
- A one-item whole-unit Job completed as partial coverage with 9/9 staged
  `640x480` images. Review preserved 452 characters of non-contact description,
  SGD 3,600 rent, 3 bedrooms, HDB, furnished, 2026-11-15 availability, postal
  560414, seven source tags and no contact row.
- A one-item room Job completed as partial coverage with 3 staged images and one
  duplicate removed. Review preserved SGD 850 rent, single-room/HDB, available
  now, 2 occupants, Yew Tee MRT, postal 680692, internet, cooking, air-con,
  furnishing, long-term and utilities-inclusive facts, with no phone in the
  parsed payload and no contact row.
- Both records remain `pending_review`; neither was approved or published. The
  pre-existing 213 core listings are unchanged.

## Browser evidence

- Chrome 153 created both Jobs from Admin, opened their Review evidence, loaded
  all nine whole-unit images, and displayed structured source facts.
- Desktop and 390px layouts had no horizontal overflow. Page errors were empty;
  a fresh post-restart tab is used for the final console check.

## Automated gates

- Backend: 383/383 tests; Ruff passed.
- Web: 82/82 regression tests; ESLint had zero errors and four pre-existing image
  warnings; Next.js 16.3.5 production build passed.
- Framework: 89/89 tests; qualification: 42/42; SPEC-001 dry-run passed.
- Migration round trip: `0031 -> 0032 -> 0031 -> 0032`.

## Rollback

Deploy the previous application revision and downgrade to `0031`. Downgrade
removes only an unused seeded source; if evidence exists it preserves the source
and its immutable Job/Review history. Reject Review items through the product
instead of deleting audit history.
