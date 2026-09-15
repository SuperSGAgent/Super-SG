# SPEC-029 — PropertyGuru local RSS learning import

## Purpose

Allow an administrator to exercise Super SG's multi-source acquisition and Review
pipeline with an official PropertyGuru RSS snapshot, while respecting the feed's
personal/non-commercial terms and PropertyGuru's prohibition on automated page
crawling.

## Boundaries

- The API accepts only an administrator-uploaded RSS/XML file in `local`,
  `development`, or `test` environments.
- The administrator must explicitly acknowledge non-commercial local learning use.
- Super SG never fetches the RSS URL, a listing detail page, contact data, or images
  for this adapter.
- Every item link must use HTTPS on `propertyguru.com.sg`; redirects and arbitrary
  origins are not accepted.
- DTD/entity declarations, files over 2 MB, feeds over 500 items, malformed dates,
  and entries without a title, link, or address fail closed.
- Each RSS item is stored as immutable raw XML evidence. Parsed records enter the
  normal staging and Review boundary; no item is auto-approved or published.
- The import is a point-in-time partial snapshot. It cannot advance a discovery
  watermark, prove full inventory coverage, or mark existing listings unavailable.
- The `propertyguru_rss` adapter is import-only and cannot be submitted to the
  network Worker or enabled for schedules.

## Audit result

Each import creates an Acquisition Job recording the actor, filename, item count,
created/unchanged revision counts, zero network detail fetches, zero imported media,
and `coverage_complete=false`.

## Source terms

- RSS terms: https://www.propertyguru.com.sg/customer-service/rss-terms
- Acceptable use: https://www.propertyguru.com.sg/customer-service/acceptable-use
