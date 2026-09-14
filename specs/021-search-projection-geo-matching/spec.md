# SPEC-021 — Search projection, geography, and deterministic matching

Status: COMPLETE

## Purpose

Make renter search complete, deterministic, explainable, and queryable without
using the language model as a database or ranking authority.

## Authoritative boundaries

- Listing, property, unit, current observation, publication, and media tables
  remain authoritative facts.
- `listing_search_documents` is a disposable current-fact projection. Triggers
  refresh it and the operator command can rebuild it completely.
- Search eligibility and score use versioned backend rules. The browser renders
  these values and does not recompute production recommendations.
- Missing evidence remains unknown. It is never converted into a pass, a failure,
  or a zero-minute commute.

## Query contract

- Published and active visibility is mandatory and pushed into SQL.
- Supported hard facts (budget, bedrooms, bathrooms, floor area, furnishing,
  availability, occupancy, property type) are pushed into SQL when present.
- A missing hard fact remains a `needs_confirmation` candidate and can be
  included or excluded explicitly.
- Candidate evaluation occurs before pagination. No pre-filter limit may truncate
  recall.
- Cursors bind to the normalized request and projection revision. Changed facts
  return a stale-cursor conflict instead of silently shifting pages.

## Geography

- Exact coordinates use PostGIS geography and `ST_DWithin` in metres.
- Text locations use a controlled Singapore alias catalog or a normalized,
  explicit address fragment.
- Ambiguous region names return an explicit ambiguous resolution and do not
  select an area automatically.
- External geocoding, POI, and route enrichment belong to M06/M07.

## Ranking and explanation

- `m05-score-v1` deterministically combines hard eligibility, supported criterion
  results, and fact completeness.
- A bounded diversity bonus interleaves identical-score candidates across address
  and rent bands without changing eligibility.
- Every result returns matching reasons, missing fields, eligibility, score
  version, and screening evidence. Aggregate hard-failure counts are returned
  separately.

## Acceptance

- A qualifying candidate beyond the legacy limit is recalled.
- Archived or unavailable listings are never returned.
- Stable facts and rules produce the same ordered IDs and scores.
- Cursor pages have no duplicates; a changed catalog invalidates the cursor.
- A known PostGIS radius includes the nearby fixture and excludes the distant one.
