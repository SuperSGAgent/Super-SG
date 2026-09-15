# SPEC-032 — 99.co Authorized Snapshot Import

## Goal

Replace the retired PropertyGuru RSS path with a local-only, administrator-uploaded 99.co CSV/JSON import that requires documented data rights and always stages evidence for Review.

## Contract

- The application never sends a request to 99.co and never executes this adapter in a Worker.
- Import is enabled only in `local`, `development`, and `test`.
- Every request requires `acknowledge_authorized=true` and a non-secret authorization reference.
- Accepted files are UTF-8 CSV or JSON, at most 5 MB and 500 listings.
- `listing_url`, `title`, and `address` are required; listing URLs must use the `99.co` or `www.99.co` HTTPS origin.
- Unknown columns and contact, agent, image, photo, or media fields fail closed.
- Contact-oriented description lines are removed before any object or database write.
- Sanitized row evidence is content-addressed; contacts and media are never created.
- Every item remains `pending_review`; imports are partial snapshots and cannot drive disappearance decisions.
- Duplicate external IDs within one file fail the entire import. Re-imports use the existing material-diff/idempotency rules.
- Scheduled collection and network jobs are unavailable for this source.

## Supported normalized fields

Required: `listing_url`, `title`, `address`.

Optional: `external_id`, `asking_rent`, `currency`, `property_type`, `listing_type`, `room_type`, `bedrooms`, `bathrooms`, `area_sqft`, `furnishing`, `available_from`, `availability_text`, `max_occupants`, `lease_term`, `description`, `postal_code`, `source_updated_at`, `source_published_at`, `tags`, `features`, and `tenant_requirements`.

## Non-goals

- Scraping, browser simulation, Cloudflare bypass, login, API discovery, or image download.
- Treating a synthetic fixture as evidence that real 99.co exports are complete.
- Automatic approval, publication, or core-database mutation.

## Source policy

99.co currently prohibits extraction, scraping, systematic access/storage, and automated queries without prior written consent. This feature is therefore useful only when the administrator possesses separate written permission or contractual data rights: <https://www.99.co/terms>.
