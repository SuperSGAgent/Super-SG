# SPEC-002 Product Contract — Single Listing Normalization

Status: DRAFT — re-freeze required after executable plan/DAG addition

# Objective

For Singapore renters facing inconsistent and incomplete rental listing data, convert one raw rental-listing input from an approved or user-provided source into validated, source-traceable canonical SPEC-001 Property, Unit, Listing, and Observation records. Missing and ambiguous fields must be explicit so the deterministic normalized result is safe for later screening and comparison.

# Scope

## Users and outcome

- The caller submits exactly one raw Singapore residential rental listing per request.
- The caller identifies an existing approved `ListingSource` or an explicitly user-provided source.
- The caller may supply existing Property, Unit, or Listing UUIDs when those identities are already known.
- The system validates the input envelope, normalizes supported fields, classifies each supported field, and atomically records the canonical entities and a new Observation.
- The result returns canonical identifiers, normalized values, field-level status and provenance, validation issues, and an overall outcome.

## Input contract

The input contains:

- source identity;
- optional `external_listing_id`;
- observation timestamp;
- raw field/value pairs for supported first-version fields;
- optional existing Property, Unit, and Listing UUID references;
- request-level provenance identifying whether the source is approved or user-provided.

The first-version supported normalization surface is:

- property address text;
- optional unit text;
- monthly asking rent in SGD;
- bedroom count;
- bathroom count;
- floor area in square feet;
- furnished status;
- availability date;
- listing URL;
- title and description text.

## Field result model

Every supported field has exactly one status:

- `PRESENT` — a valid normalized value was produced from explicit input;
- `MISSING` — no usable value was supplied;
- `AMBIGUOUS` — the input supports more than one reasonable interpretation or cannot be normalized without an unapproved assumption;
- `INVALID` — a supplied value violates the accepted type, range, or format.

`MISSING` and `AMBIGUOUS` are valid explicit outcomes. `INVALID` contributes a validation issue and may block persistence when the field is required for the canonical operation.

## Overall outcomes

- `RECORDED` — the canonical records and Observation were committed.
- `REJECTED` — structural, source, identity, or required-field validation prevented any persistence.

The response must distinguish field-level issues from request-level rejection.

# Invariants

## INV-001 — One input, one normalization result

Each request processes exactly one raw listing input and returns exactly one normalization result. Batch behavior is not implicit.

## INV-002 — Source authorization and traceability

Every recorded Listing and Observation references the caller-selected ListingSource. The result identifies whether the input came from an approved source or a user-provided source. Unknown or unauthorized source identifiers are rejected.

## INV-003 — No silent inference

A normalized value may be emitted only from an explicit raw value through a declared deterministic rule. The system must not guess missing address components, unit identity, rent period, currency, bedroom count, or other facts.

## INV-004 — Explicit field status

Every supported field is classified as exactly one of `PRESENT`, `MISSING`, `AMBIGUOUS`, or `INVALID`. A null value alone is not a substitute for that classification.

## INV-005 — Deterministic normalization

Given the same raw field values, source context, caller-supplied identity references, rule-set version, and observation timestamp, normalization produces the same normalized values, field statuses, issue codes, and identity-selection decision. Generated UUIDs and persistence timestamps are excluded from byte-for-byte equality.

## INV-006 — Rule-set provenance

Every recorded normalization identifies the normalization rule-set version. Each normalized `PRESENT` value remains traceable to its source field or fields and applied rule identifier.

## INV-007 — Independent canonical identities

Property, Unit, Listing, and Observation retain the independent UUID identities frozen by SPEC-001. Normalization must not collapse Property, Unit, and Listing into one identity.

## INV-008 — No implicit entity resolution

When the caller does not provide an existing Property or Unit UUID, the first version may create new identities but must not claim that a raw address or unit text matches an existing entity. Cross-listing deduplication and fuzzy entity resolution require a later contract.

## INV-009 — Source-scoped Listing identity

When `external_listing_id` is present, Listing lookup or creation is scoped by `(source_id, external_listing_id)`. The same external identifier may exist under different ListingSource records. When it is absent, the system must not infer Listing identity from URL, title, address, or description.

## INV-010 — Observation is append-oriented

Every successfully recorded input creates a new Observation, including a repeated input whose normalized content is unchanged. Existing Observations are never updated or deleted by normalization.

## INV-011 — Atomic canonical write

Property/Unit creation or selection, Listing creation or selection, Observation insertion, and Listing latest-cache update succeed or roll back as one transaction.

## INV-012 — Canonical cache consistency

After a successful write, the Listing latest cache reflects the newly appended Observation according to SPEC-001 ordering `(observed_at, created_at, id)`. Historical Observation values remain authoritative history.

## INV-013 — Rejection has no side effects

A `REJECTED` request creates or changes no Property, Unit, Listing, Observation, or Listing cache state.

## INV-014 — Raw input boundary

The normalizer may use the submitted raw values during processing, but SPEC-002 does not authorize long-term storage of the complete raw payload. Only contract-approved provenance, normalized values, statuses, issues, and rule references may persist.

## INV-015 — Locale and unit safety

Monthly rent is recorded only when SGD and a monthly period are explicit or established by an approved source contract. Floor area is recorded only when square feet are explicit. Otherwise the affected field is `AMBIGUOUS` or `INVALID`; the system must not silently convert currencies, rent periods, or area units.

# Scenarios

## SCN-001 — Complete approved-source listing

Given a structurally valid input from an approved source with explicit supported values, the result is `RECORDED`, all usable fields are `PRESENT`, provenance and rule-set version are returned, and one canonical Observation is appended.

## SCN-002 — Missing optional fields

Given a valid listing with no bathroom count, furnished status, or availability date, the request may be `RECORDED`; those fields are explicitly `MISSING` and are not invented.

## SCN-003 — Ambiguous rent period or currency

Given a price without an explicit or source-contract-backed SGD monthly meaning, rent is `AMBIGUOUS`; no monthly SGD value is fabricated. Persistence occurs only if all request-level required fields remain valid.

## SCN-004 — Invalid supported value

Given a negative bedroom count, malformed date, or unsupported field format, the affected field is `INVALID` with a stable issue code. If the invalid field is required for the operation, the result is `REJECTED` with no side effects.

## SCN-005 — Existing identities supplied

Given valid existing Property, Unit, and Listing UUIDs consistent with the selected source, the system appends an Observation to that Listing without creating replacement canonical identities.

## SCN-006 — No existing Property or Unit identity supplied

Given no caller-approved Property or Unit UUID, the system may create new independent identities and must report that no entity-resolution claim was made.

## SCN-007 — Same external identifier across sources

Given two inputs with the same `external_listing_id` but different ListingSource UUIDs, they resolve to different Listing identities and both may be recorded.

## SCN-008 — Repeated unchanged listing

Given the same normalized content for an existing Listing at a later capture, the system appends a new Observation and updates latest-cache ordering without mutating the earlier Observation.

## SCN-009 — Changed listing content

Given an existing Listing whose asking rent or other observed field changes, the system appends a new Observation; the prior value remains available in history and the latest cache reflects the new Observation.

## SCN-010 — Missing external listing identifier

Given a user-provided or approved-source input without `external_listing_id`, the system does not infer Listing identity from mutable content. It uses an explicitly supplied Listing UUID or creates a new Listing UUID according to the request.

## SCN-011 — Unauthorized source

Given an unknown or unauthorized ListingSource UUID, the result is `REJECTED`, includes a stable source error, and persists nothing.

## SCN-012 — Transaction failure

Given a failure after an Observation insert is attempted but before latest-cache update completes, the entire canonical write rolls back and no partial record is visible.

## SCN-013 — Duplicate observed timestamp

Given multiple Observations for one Listing with the same `observed_at`, latest ordering remains deterministic using `created_at` and then `id` as tie-breakers.

## SCN-014 — User-provided source

Given a caller-authorized user-provided source, the result preserves that provenance and applies the same validation and no-silent-inference rules as an approved external source.

# Traceability

| Requirement | Covered scenarios |
|---|---|
| INV-001 | SCN-001, SCN-014 |
| INV-002 | SCN-001, SCN-011, SCN-014 |
| INV-003 | SCN-002, SCN-003, SCN-010 |
| INV-004 | SCN-001, SCN-002, SCN-003, SCN-004 |
| INV-005 | SCN-001, SCN-008 |
| INV-006 | SCN-001, SCN-014 |
| INV-007 | SCN-005, SCN-006 |
| INV-008 | SCN-006, SCN-010 |
| INV-009 | SCN-007, SCN-010 |
| INV-010 | SCN-008, SCN-009 |
| INV-011 | SCN-001, SCN-012 |
| INV-012 | SCN-008, SCN-009, SCN-013 |
| INV-013 | SCN-004, SCN-011, SCN-012 |
| INV-014 | SCN-001, SCN-014 |
| INV-015 | SCN-003, SCN-004 |

# Out of Scope

- Scraping, crawling, browser automation, feed scheduling, inbox ingestion, or bulk import.
- Processing more than one listing per request.
- Automatic Property/Unit deduplication, fuzzy address matching, geocoding, entity resolution, or cross-source listing linkage.
- Ranking, renter preference matching, screening, comparison, recommendation, alerts, or notifications.
- UI and end-user editing workflows.
- Broad CRUD APIs for SPEC-001 entities.
- Image, floor-plan, video, document, or OCR processing.
- Currency, rent-period, or area-unit conversion when source meaning is not explicit and approved.
- Enrichment from third-party datasets or inferred neighborhood/amenity attributes.
- Long-term retention of complete raw payloads; privacy/legal retention policy requires a separate contract.
- Supabase-specific RLS, database functions, or policies beyond separately approved architecture work.
- Changing SPEC-001 identity, uniqueness, Observation immutability, ordering, or migration ownership contracts.
