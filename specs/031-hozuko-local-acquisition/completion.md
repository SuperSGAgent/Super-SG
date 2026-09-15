# Hozuko local acquisition completion evidence

Completed locally on 2026-09-15. Protected PR and final main evidence are
recorded below after CI completes.

## Delivered

- Registered `hozuko` on the exact `www.hozuko.com` origin.
- Added descending-last-modified discovery through the published rental sitemap
  and server-rendered `RealEstateListing` JSON-LD/detail-text parsing. Parser v2
  also removes contact-only prompt suffixes that contain no listing facts.
- Captured rent, full address/postal code, category, room/property type,
  availability, preferred lease, features, tenant requirements, full
  non-contact description and exact-account public media.
- Kept source coordinates as unverified evidence and excluded contact fields.
- Enforced local/development/test-only execution, exact paths, one sitemap page,
  at most 20 items, disabled scheduling/reconciliation, and a two-second rate
  floor (seeded at three seconds).
- Corrected the general runner so a page with unprocessed URLs caused by an item
  cap cannot falsely report full coverage.

## Real source and UAT evidence

- The current sitemap exposed 1,775 public rental URLs during validation.
- Four bounded one-item Jobs (including parser and browser reruns) completed
  with `coverage_complete=false` and
  `coverage_termination=bounded_or_partial`.
- Review preserved listing `VMVCQVxm4`: SGD 800, 518 Woodlands Drive 14,
  Singapore 730518, available immediately, Common Room/HDB, one-year preferred
  lease, utilities included, single-occupant requirement, 242 characters of
  non-contact description, and five media objects.
- Parser v2 removed the trailing “Contact me for more info” prompt while
  retaining all factual description text. No acquisition contact row was
  created. The item remains `pending_review`; the pre-existing 213 core
  listings are unchanged.
- The initial UAT Job's stale full-coverage checkpoint was transactionally
  corrected and a `coverage.corrected` audit event records the reason.

## Automated and browser gates

- Backend: 391/391 tests; Ruff passed.
- Web: 83/83 regression tests; ESLint had zero errors and four pre-existing
  image warnings; Next.js 16.3.5 production build passed.
- Framework: 89/89 tests; qualification: 42/42; SPEC-001 dry-run passed.
- Migration round trip: `0032 -> 0033 -> 0032 -> 0033`.
- Chrome 153 created a bounded one-item parser-v2 Job from Admin, opened its
  Review evidence and rendered all five staged images. Desktop and 390px
  layouts had no horizontal overflow; the fresh tab had zero console errors
  and zero page errors.

## Rollback

Deploy the previous application revision and downgrade to `0032`. Downgrade
removes only an unused seeded source; if evidence exists it preserves the source
and immutable Job/Review history. Reject Review items through the product rather
than deleting audit evidence.
