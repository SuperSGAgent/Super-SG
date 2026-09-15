# SPEC-031 — Hozuko local acquisition

## Goal

Add a review-gated Hozuko rental source for local learning, using only the
publisher's public rental sitemap and server-rendered public listing evidence.

## Source contract

- Origin: `https://www.hozuko.com` only.
- Discovery: `/rental/sitemap/0.xml` only.
- Details: public `/rental/<slug>-<listing-id>` pages published by that sitemap.
- Media: exact Cloudflare Images delivery account and `/public` variant found
  in the listing JSON-LD; no arbitrary CDN URL is accepted.
- Never access search, API, monitoring, ingest, login, registration, profile,
  account, contact actions, or another host.
- Network collection is hard-disabled outside local/development/test.
- Runs are manual, incremental, exactly one sitemap page, at most 20 listing
  details, and have a server-enforced minimum two-second request interval.
- Scheduling, inventory reconciliation, and disappearance decisions are
  disabled. A bounded run always reports partial coverage.

## Data and privacy contract

- Preserve title, non-contact description, rent/currency, street and postal
  address, category, room/property type, availability, preferred lease, source
  tags, amenity/tenant codes, and filtered media.
- Coordinates from source JSON-LD remain labeled source evidence; they do not
  bypass the M06 authoritative geo revision path.
- Phone, WhatsApp, email, and contact-oriented description lines are excluded.
  Structured contact fields remain empty.
- Raw evidence remains in protected acquisition storage. Every item stays in
  Review until an administrator explicitly approves it.

## Provenance and access review

- Reviewed Hozuko Terms, robots policy, and the published rental sitemap on
  2026-09-15.
- The robots policy publishes the sitemap and blocks API/search/account-like
  surfaces; the adapter enforces a stricter subset of those boundaries.
- 99.co and Ohmyhome were not selected because their published terms expressly
  prohibit automated scraping/data harvesting without authorization.

## Failure semantics

- Selector/JSON-LD drift, forbidden URLs, production use, too-fast requests,
  unbounded parameters, and cross-source snapshot mismatches fail closed with
  stable errors.
- A missing field remains unknown. It is never inferred from page layout or
  replaced with a fabricated default.
- An item-limited sitemap run cannot claim source exhaustion or full coverage,
  even when all selected details complete successfully.
