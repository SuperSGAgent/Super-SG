# SPEC-005 Product Contract — Authenticated Single-Listing Screening API

Status: PLANNING — Human Contract Review required.

# Objective

Provide an authenticated backend API that allows an explicitly authorized client to evaluate one persisted SPEC-001/002 canonical listing Observation against explicit hard and soft renter criteria and receive the deterministic, explainable SPEC-004 screening result, without allowing caller-supplied evidence, persistence of renter requirements or results, ranking, comparison, recommendation, or autonomous action.

# Scope

## Client outcome

- An approved client submits exactly one listing ID, one Observation ID, and one explicit criteria set to a versioned FastAPI endpoint.
- Authentication and a distinct listing-screening permission are required before canonical lookup or screening begins.
- A successful response preserves the complete SPEC-004 result: per-criterion decision, hard outcome, soft summary, rule IDs, reason codes, canonical identities, evidence status, and normalization provenance.
- Screening remains read-only. The request creates no canonical record, renter profile, saved criteria, screening history, analytics event, message, or external action.

## Request and evidence boundary

- The request reuses the SPEC-004 `ScreenListingRequest` contract rather than defining competing criterion or decision semantics.
- The client identifies the exact persisted Listing and Observation to screen. The server loads the canonical snapshot through the existing SPEC-004 service.
- The API never accepts caller-supplied normalized values, field statuses, provenance, Listing snapshots, or replacement evidence.
- The selected Observation must exist and belong to the selected Listing. The endpoint does not silently select the latest or another Observation.
- Each request evaluates one listing only. Arrays, batch envelopes, multi-listing identifiers, and comparison requests are rejected.

## Authentication and authorization

- The API reuses the trusted bearer-token verification established by SPEC-003: configured issuer, audience, signature algorithm, verification key, and expiry validation remain fail-closed.
- Authentication and authorization remain separate. A valid principal must have an explicit listing-screening permission; listing-intake permission alone is insufficient.
- The endpoint does not issue tokens, administer clients, or introduce a second authentication scheme.
- Tokens, verification secrets, unrestricted criteria payloads, SQL, and stack traces are not returned or logged as application payloads.

## API and failure semantics

- The endpoint delegates to `screen_single_listing` and preserves SPEC-004 output without route-level re-evaluation or reinterpretation.
- Authentication failure, authorization failure, malformed input, duplicate criterion IDs, invalid targets, unsupported rule-set versions, missing Listing, and mismatched/missing Observation have stable bounded HTTP semantics.
- Unsupported criterion types are valid screening inputs and remain explicit `UNSUPPORTED` decisions; they are not confused with malformed requests.
- Read failures or unexpected server failures return bounded errors and never return a fabricated screening result.
- Determinism is defined by the explicit request, selected persisted snapshot, and SPEC-004 rule-set version. Transport metadata and response timing do not alter the result.

# Invariants

## INV-001 — Authentication precedes canonical access

Token verification succeeds before Listing/Observation lookup or SPEC-004 evaluation occurs.

## INV-002 — Screening authorization is explicit

A valid token without the configured listing-screening permission is rejected. Listing-intake permission or authentication alone does not authorize screening.

## INV-003 — Token verification remains fail-closed

Missing verification configuration and malformed, expired, unsigned, wrong-issuer, wrong-audience, wrong-algorithm, or invalid-signature tokens never degrade to anonymous or permissive access.

## INV-004 — One request evaluates one listing snapshot

An accepted request contains exactly one Listing ID, one Observation ID, and one criteria set and returns exactly one SPEC-004 screening result.

## INV-005 — Canonical evidence cannot be supplied by the caller

The API accepts identities and criteria only. Normalized values, statuses, provenance, or snapshot objects supplied by a client are rejected rather than trusted or merged.

## INV-006 — Exact Observation identity is enforced

The selected Observation must exist and belong to the selected Listing. The endpoint never substitutes a latest, nearby, or otherwise inferred snapshot.

## INV-007 — SPEC-004 remains screening authority

The route delegates to the existing SPEC-004 request model and service and does not duplicate or override criterion validation, comparison, aggregation, reason, evidence, or provenance rules.

## INV-008 — Screening result is preserved

The response preserves every SPEC-004 decision, status, hard outcome, soft count, rule ID, rule-set version, reason code, explanation, canonical identity, evidence status, and provenance reference without transport-layer reinterpretation.

## INV-009 — Missing and ambiguous evidence never passes

The API cannot convert `UNKNOWN`, `UNSUPPORTED`, upstream `MISSING`, `AMBIGUOUS`, or `INVALID` evidence into a pass, match, omission, or successful recommendation.

## INV-010 — Unsupported differs from malformed

A structurally valid unknown criterion type reaches SPEC-004 and returns `UNSUPPORTED`; duplicate IDs, invalid supported targets, incompatible types, and unsupported rule-set versions reject the request without partial output.

## INV-011 — Read-only end to end

Every success and failure path leaves Property, Unit, Listing, Observation, latest cache, renter data, criteria, and screening history unchanged.

## INV-012 — Deterministic transport

The same authorized request against the same persisted snapshot and rule-set produces the same ordered screening payload; the route adds no clock, random, locale, score, or inferred context.

## INV-013 — Stable bounded error surface

Authentication, authorization, request validation, canonical-not-found/mismatch, and server failures have stable API categories and expose no token, secret, SQL, stack trace, unrestricted payload, or unrelated canonical details.

## INV-014 — No capability expansion

The endpoint performs no multi-listing comparison, ranking, recommendation, search, scraping, entity resolution, saved-profile work, notification, messaging, scheduling, negotiation, or autonomous action.

## INV-015 — No cross-SPEC mutation

SPEC-005 does not change SPEC-001 identity/history, SPEC-002 normalization, SPEC-003 intake, or SPEC-004 screening semantics; it exposes only a bounded authenticated transport over the existing service.

# Scenarios

## SCN-001 — Authorized hard and soft screening

Given a valid token with screening permission, a persisted Listing/Observation pair, and valid explicit criteria, the endpoint returns the exact SPEC-004 per-criterion decisions, hard outcome, soft summary, explanations, evidence, and provenance.

## SCN-002 — Missing token

Given no bearer token, the API rejects the request before canonical lookup or screening and returns no canonical details.

## SCN-003 — Invalid token or verification configuration

Given an expired, unsigned, wrong-issuer, wrong-audience, wrong-algorithm, invalid-signature token, or incomplete trusted verification configuration, the API fails closed and performs no screening.

## SCN-004 — Authenticated but unauthorized principal

Given a valid token without listing-screening permission, including a principal holding only listing-intake permission, the endpoint returns an authorization failure without canonical lookup or evaluation.

## SCN-005 — Exact historical Observation

Given a Listing with multiple Observations and an authorized request naming a non-latest Observation that belongs to it, the endpoint screens exactly that Observation and returns its ID and provenance.

## SCN-006 — Observation does not belong to Listing

Given existing Listing and Observation IDs whose records are unrelated, the endpoint returns a bounded not-found/mismatch response and does not screen another snapshot.

## SCN-007 — Missing canonical identity

Given an unknown Listing ID or Observation ID, the endpoint returns a bounded not-found response without leaking whether unrelated canonical records exist.

## SCN-008 — Caller-supplied evidence attempt

Given a body containing normalized values, field statuses, provenance, or a snapshot object, strict request validation rejects the extra evidence and the server does not use it.

## SCN-009 — Missing or ambiguous canonical evidence

Given a valid criterion whose selected canonical field is `MISSING`, `AMBIGUOUS`, or `INVALID`, the API preserves SPEC-004 `UNKNOWN` and its provenance; it never returns a pass or match.

## SCN-010 — Unsupported criterion

Given a structurally valid unknown criterion type, the response contains exactly one `UNSUPPORTED` decision and conservative hard aggregation where applicable.

## SCN-011 — Invalid criteria request

Given duplicate criterion IDs, an invalid supported target, incompatible field type, or unsupported rule-set version, the request is rejected with no partial screening result.

## SCN-012 — Batch or comparison attempt

Given a top-level array, multiple Listing/Observation pairs, or a comparison/ranking envelope, the API rejects the entire request and evaluates none.

## SCN-013 — Deterministic repeated request

Given repeated authorized requests with identical input against the unchanged selected Observation and rule-set, the complete screening response is identical.

## SCN-014 — Read-only verification

Given any successful or failed request, canonical rows, Observation history, caches, and screening-history storage remain unchanged and no commit is required.

## SCN-015 — Sensitive failure containment

Given validation, lookup, or unexpected server failure, the response and application logs contain no bearer token, verification secret, SQL, stack trace, unrestricted criteria body, or unrelated canonical details.

# Identity, Uniqueness, and Lifecycle Semantics

- SPEC-005 creates no new domain identity. Listing and Observation UUIDs retain their SPEC-001 meaning, and criterion IDs retain their request-scoped SPEC-004 meaning.
- A request does not create a durable screening identity. Repeated identical requests are independent read operations with identical deterministic results while the selected snapshot is unchanged.
- Criterion IDs must be unique within one request. No cross-request uniqueness, idempotency record, saved evaluation, or result lifecycle is introduced.
- The selected Observation is immutable historical evidence. Later Observations do not alter a response for an explicitly selected earlier Observation.
- Request lifecycle is bounded to authenticated request validation, authorized canonical lookup, pure evaluation, response serialization, and completion; there is no queued, scheduled, retry, approval, or autonomous-action state.

# Failure, Missing, and Ambiguous Behavior

- Authentication and authorization failures occur before canonical access.
- Structural request failures return no partial decisions.
- Missing or mismatched canonical identities return no substituted snapshot and no fabricated result.
- Missing, ambiguous, or invalid canonical field evidence remains a successful screening response with the criterion decision `UNKNOWN`, as defined by SPEC-004.
- Unsupported but structurally valid criteria remain explicit `UNSUPPORTED` decisions, not HTTP validation errors.
- Unexpected read or serialization failures are bounded server errors and create no state.

# Traceability

| Requirement | Covered scenarios |
|---|---|
| INV-001 | SCN-002, SCN-003, SCN-004 |
| INV-002 | SCN-001, SCN-004 |
| INV-003 | SCN-003 |
| INV-004 | SCN-001, SCN-012 |
| INV-005 | SCN-008 |
| INV-006 | SCN-005, SCN-006, SCN-007 |
| INV-007 | SCN-001, SCN-009, SCN-010, SCN-011 |
| INV-008 | SCN-001, SCN-005, SCN-009, SCN-010 |
| INV-009 | SCN-009 |
| INV-010 | SCN-010, SCN-011 |
| INV-011 | SCN-002, SCN-004, SCN-014 |
| INV-012 | SCN-013 |
| INV-013 | SCN-002, SCN-003, SCN-004, SCN-006, SCN-007, SCN-011, SCN-015 |
| INV-014 | SCN-012, SCN-014 |
| INV-015 | SCN-001, SCN-014 |

# Out of Scope

- Multi-listing input, comparison, ranking, scoring, recommendation, shortlist ordering, or best-match selection.
- Search, collection filtering, saved searches, alerts, notifications, analytics, or dashboards.
- Scraping, crawling, feeds, file import, OCR, image/document processing, browser automation, or enrichment.
- Fuzzy Property/Unit/Listing resolution, deduplication, geocoding, address matching, or cross-source linkage.
- Renter accounts, persisted profiles, saved criteria, screening history, favorites, feedback, or learning.
- Messaging, agent/landlord contact, viewing scheduling, negotiation, application submission, payment, or autonomous action.
- Public anonymous access, token issuance, OAuth UI, client administration, or a second authentication mechanism.
- Caller-supplied canonical snapshots, raw listing payloads, normalization, currency/area conversion, or inference from title/description.
- Batch processing, queues, background jobs, scheduled retries, webhooks, or external side effects.
- Changes to completed SPEC-001, SPEC-002, SPEC-003, or SPEC-004 contracts or implementation.
