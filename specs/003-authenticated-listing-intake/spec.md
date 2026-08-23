# SPEC-003 Product Contract — Authenticated Listing Intake API

Status: PLANNING — Human Contract Freeze required.

# Objective

Provide an authenticated backend intake API that allows an approved client to submit one rental listing payload and receive the deterministic SPEC-002 normalization/validation result together with the persisted SPEC-001 identities and observation outcome, without introducing scraping, entity resolution, recommendation, or batch-processing capabilities.

# Scope

## Client outcome

- An approved client sends exactly one JSON listing-intake request to a versioned FastAPI endpoint.
- The request is authenticated before normalization or database work begins.
- Authorization policy determines whether the authenticated principal may use listing intake; authentication alone is not sufficient approval.
- A successful response exposes the SPEC-002 deterministic field results and the canonical SPEC-001 Property, Unit, Listing, and Observation identifiers/outcome.
- A rejected normalization request returns the deterministic SPEC-002 rejection result without persistence.

## API contract

- The first endpoint accepts only one listing per request; the top-level body is an object, never an array or batch envelope.
- The request model reuses the SPEC-002 `NormalizeListingRequest` contract rather than defining competing normalization rules.
- The success representation reuses the SPEC-002 `NormalizeListingResult`, including overall outcome, field statuses, stable issue codes, rule provenance, identity selection, and persisted identifiers.
- Authentication and authorization failures use stable HTTP error semantics and do not expose normalization or persistence details.
- Structurally malformed HTTP input is distinguished from a valid SPEC-002 request whose deterministic outcome is `REJECTED`.
- The API does not echo or persist an unrestricted raw request body beyond the contract-approved SPEC-002 fields and provenance.

## Authentication and client approval

- The backend validates a bearer access token locally against configured trusted issuer, audience, signature algorithm, and verification key material.
- Expired, malformed, unsigned, wrong-issuer, wrong-audience, or otherwise unverifiable tokens are rejected.
- The authenticated principal must carry or resolve to an explicit intake authorization recognized by backend policy.
- Token material and backend verification secrets are never returned, logged as application payloads, or committed.
- Authentication configuration is environment-driven and fail-closed when incomplete.

## Transaction boundary

- After authentication and request parsing, the endpoint delegates to the existing SPEC-002 application service.
- The endpoint owns the database transaction boundary: `RECORDED` commits once; `REJECTED` and unexpected failures do not commit canonical mutations.
- Domain and persistence exceptions are mapped to bounded API errors without leaking database internals.

# Invariants

## INV-001 — Authentication precedes business processing

No normalization, source lookup, identity lookup, or database mutation occurs before token verification succeeds.

## INV-002 — Authentication is not authorization

A valid token without the configured listing-intake permission is rejected. Only an explicitly approved client principal may invoke intake.

## INV-003 — Fail-closed token verification

The backend accepts only configured issuer, audience, signature algorithm, and verification key material. Missing verification configuration or an unverifiable token never degrades to anonymous or permissive access.

## INV-004 — One request, one listing

Each accepted HTTP request carries exactly one SPEC-002 listing input and returns exactly one normalization result. Arrays and batch envelopes are rejected at the API boundary.

## INV-005 — SPEC-002 remains normalization authority

The API delegates to the existing SPEC-002 request model and service. Route handlers do not duplicate, override, or silently supplement normalization, identity, provenance, or validation rules.

## INV-006 — Deterministic result preservation

For the same authorized principal context and SPEC-002 input, the API preserves SPEC-002 normalized values, field statuses, issue codes, rule IDs, identity-selection decision, and observation outcome without presentation-layer reinterpretation.

## INV-007 — Canonical identity transparency

A `RECORDED` response identifies the persisted SPEC-001 Property, Unit, Listing, and Observation outcomes without collapsing their independent identities or claiming entity resolution.

## INV-008 — Rejection has no persistence side effects

Authentication failure, authorization failure, malformed HTTP input, and SPEC-002 `REJECTED` outcomes create or modify no canonical Property, Unit, Listing, Observation, or latest-cache state.

## INV-009 — Atomic request transaction

A `RECORDED` response is returned only after the SPEC-002 canonical write commits successfully. Any database or serialization failure rolls back the request transaction and does not report a successful observation outcome.

## INV-010 — Stable and bounded error surface

Authentication, authorization, malformed-input, domain-rejection, conflict, and unexpected-server failures have stable API semantics. Responses do not reveal tokens, secrets, SQL, stack traces, or unrestricted raw payloads.

## INV-011 — Raw payload and log boundary

The API does not add long-term raw-body retention. Security and application logs must exclude bearer tokens and must not record the complete submitted listing payload by default.

## INV-012 — No capability expansion

The endpoint cannot initiate scraping, crawling, scheduled ingestion, batch processing, fuzzy matching, cross-source entity resolution, renter scoring, comparison, recommendation, alerts, or external communication.

## INV-013 — Source authorization remains independent

An approved API client does not automatically authorize every `ListingSource`. SPEC-002 source authorization still applies to the submitted source identity and provenance.

## INV-014 — Concurrency preserves SPEC-001/002 constraints

Concurrent requests rely on the frozen source-scoped Listing identity, append-only Observation, ordering, and transaction constraints. The API must not implement an in-memory identity or deduplication shortcut.

# Scenarios

## SCN-001 — Approved client records a valid listing

Given a valid token with intake permission and a valid approved-source payload, the endpoint returns a successful HTTP response with `RECORDED`, deterministic field results, canonical identities, and the new Observation outcome; the transaction is committed once.

## SCN-002 — Valid user-provided source

Given an approved client and a caller-authorized user-provided source, the endpoint preserves user-provided provenance and applies the same SPEC-002 validation and persistence rules.

## SCN-003 — Missing bearer token

Given no bearer token, the endpoint rejects the request before request-specific normalization or database access and returns no canonical details.

## SCN-004 — Invalid or expired token

Given a malformed, expired, unsigned, wrong-issuer, wrong-audience, or invalid-signature token, the endpoint rejects the request fail-closed and persists nothing.

## SCN-005 — Authenticated but unapproved client

Given a valid token whose principal lacks intake permission, the endpoint returns an authorization failure and persists nothing.

## SCN-006 — Malformed HTTP body

Given invalid JSON, a top-level array, missing structural request fields, or incompatible field types, the API reports a bounded request-validation error and does not invoke persistence.

## SCN-007 — Deterministic domain rejection

Given an authenticated, structurally valid request that SPEC-002 rejects, the API returns the `REJECTED` normalization result with stable issues and commits no canonical mutation.

## SCN-008 — Unauthorized ListingSource

Given an approved client but an unknown or unauthorized submitted source, SPEC-002 source authorization rejects the request; API client approval does not bypass that decision.

## SCN-009 — Existing identities

Given valid caller-supplied SPEC-001 identities consistent with the source, the response returns those identities and a newly appended Observation without creating replacements.

## SCN-010 — Transaction failure

Given a database failure during canonical persistence, the API rolls back the transaction, returns a bounded server failure, and never returns `RECORDED`.

## SCN-011 — Repeated and concurrent intake

Given repeated or concurrent authorized submissions, each successful request appends its own Observation while source-scoped Listing identity and deterministic latest ordering remain enforced by SPEC-001/002 persistence rules.

## SCN-012 — Sensitive data is not exposed

Given any success or failure path, responses and application logs contain no bearer token, signing secret, SQL detail, stack trace, or unrestricted complete raw body.

## SCN-013 — Batch attempt

Given an array or batch wrapper containing multiple listings, the endpoint rejects the request and processes none of them.

## SCN-014 — Verification configuration missing

Given incomplete trusted issuer, audience, algorithm, or key configuration, the endpoint remains unavailable for intake rather than accepting tokens without full verification.

# Traceability

| Requirement | Covered scenarios |
|---|---|
| INV-001 | SCN-003, SCN-004, SCN-005 |
| INV-002 | SCN-001, SCN-005 |
| INV-003 | SCN-004, SCN-014 |
| INV-004 | SCN-001, SCN-006, SCN-013 |
| INV-005 | SCN-001, SCN-007, SCN-008 |
| INV-006 | SCN-001, SCN-002, SCN-007 |
| INV-007 | SCN-001, SCN-009 |
| INV-008 | SCN-003, SCN-004, SCN-005, SCN-006, SCN-007, SCN-008, SCN-010, SCN-013 |
| INV-009 | SCN-001, SCN-010 |
| INV-010 | SCN-003, SCN-005, SCN-006, SCN-010, SCN-012 |
| INV-011 | SCN-001, SCN-012 |
| INV-012 | SCN-013 |
| INV-013 | SCN-002, SCN-008 |
| INV-014 | SCN-009, SCN-011 |

# Out of Scope

- Scraping, crawling, browser automation, feed polling, email ingestion, scheduled ingestion, or connector work.
- Batch or bulk intake, asynchronous jobs, queues, retries across multiple listings, or file import.
- Property/Unit fuzzy matching, geocoding, deduplication, cross-source linkage, or any new entity-resolution claim.
- Search, filtering, comparison, ranking, renter preference matching, recommendation, alerts, or notifications.
- Frontend forms, admin UI, end-user editing, or public anonymous submission.
- OAuth login UI, user registration, token issuance, password flows, or identity-provider administration.
- API keys as a second authentication scheme unless separately approved.
- Changes to SPEC-001 identity/history contracts or SPEC-002 normalization rules.
- Long-term storage of unrestricted raw request bodies.
- Rate-limiting infrastructure, billing, usage analytics, webhooks, or external communication.
- Image, document, OCR, video, floor-plan, or enrichment processing.
