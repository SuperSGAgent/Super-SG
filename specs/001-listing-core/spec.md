# SPEC-001 — Rental Listing Intelligence Core

## Status

- Product status: **PRODUCT CONTRACT APPROVED**
- Execution status: **PIPELINE COMPLETE — HUMAN APPROVAL GATE**
- Required gate: **HUMAN REVIEW REQUIRED** — implementation, QA, review, and CI completed; Draft PR #2 remains unmerged
- Risk: **R2 — foundational domain and persistence change**

This document is the approved implementation contract for SPEC-001. The automated ARCH → BE → QA → REVIEW → CI stages have completed, but only a Human may approve or merge Draft PR #2.

## Product Goal

Super SG Agent needs to transform incomplete, inconsistent rental information from different sources into stable domain objects that can preserve provenance, be normalized and compared, support future deduplication, represent unknown information honestly, record change over time, and underpin later decision intelligence. SPEC-001 does not deliver all of those downstream capabilities. It establishes only the **Domain Model + Persistence Foundation + Domain Invariants** they require.

## Problem Statement

Rental platforms publish advertisements, not canonical real-world rental entities. The same rentable unit may appear in multiple advertisements, advertisements change over time, and source data may omit exact unit identity or other facts. A model that treats an advertisement as the property or unit, overwrites every change, or invents missing facts will make future normalization, entity resolution, screening, and decision analysis unreliable.

SPEC-001 must define a minimal stable core that separates real-world identity from advertised claims, retains observation history, and preserves source traceability without attempting a complete real-estate ontology.

## Core Product Principles

1. **Real-world rental entity ≠ platform advertisement.** `Property` and `Unit` are real-world entity representations; `Listing` is a source advertisement. They must not be collapsed into one object.
2. **One Unit may have multiple Listings.** Different platforms, agents, reposts, and external listing identifiers may refer to the same real-world Unit.
3. **A Listing changes over time.** Price, availability, and status changes must be representable through append-oriented `ListingObservation` history rather than destructive overwrites.
4. **Unknown remains unknown.** Exact unit number, floor, stack, bathroom count, availability date, and similar facts may be null. Missing values must not be converted into invented defaults.
5. **External facts retain provenance.** Facts obtained from an external source must remain traceable to their Listing source and observation context. Normalization or later AI extraction must not erase that traceability.

## Domain Definitions

The fields below are candidate contract fields for Architect review, not permission to add fields without a demonstrated use case.

### Property

A relatively stable real-world property entity, such as a condominium development, apartment development, HDB block, or landed property.

Candidate fields:

- `id`
- `name`
- `property_type`
- `address`
- `postal_code`
- `latitude`
- `longitude`
- `created_at`
- `updated_at`

Deferred enrichment includes developer, TOP, tenure, MCST, schools, MRT, facilities, and market transaction statistics.

### Unit

A specific real-world rentable object associated with a Property. Exact unit identity may be incomplete; `unit_number`, `floor`, and similar attributes are nullable. Whether an unresolved advertisement may create a canonical Unit is a Product Owner decision (Q1).

Candidate fields:

- `id`
- `property_id`
- `unit_number` (nullable)
- `floor` (nullable)
- `bedrooms` (nullable)
- `bathrooms` (nullable)
- `area_sqft` (nullable)
- `unit_type` (nullable pending taxonomy decision)
- `created_at`
- `updated_at`

### Listing

One rental advertisement published or supplied by a source. A Listing is not a Unit. It may reference a canonical Unit, but `unit_id` must be nullable while entity resolution is incomplete.

Candidate fields:

- `id`
- `unit_id` (nullable)
- `source_id`
- `external_listing_id` (nullable where a source does not provide one)
- `source_url` (nullable)
- `listing_type`
- `asking_rent` (nullable)
- `currency` (nullable only when the source does not establish it)
- `available_from` (nullable)
- `lease_term` (nullable)
- `furnishing` (nullable)
- `listed_at` (nullable)
- `status`
- `created_at`
- `updated_at`

The Architect must decide which current-state fields belong on Listing versus being derived from the latest Observation. Historical values must never be destroyed.

### ListingSource

The provenance-bearing representation of where a Listing came from. Initial source types may include `manual`, `property_portal`, `user_import`, and `partner_feed`; this SPEC does not implement acquisition or scraping.

Candidate fields or associated provenance data:

- `id`
- `source_type`
- `platform` (nullable)
- `external_reference` (nullable)
- `source_url` (nullable)
- `captured_at`
- `raw_title` (nullable)
- `raw_description` (nullable)
- `raw_payload` or an immutable raw-payload reference (boundary unresolved in Q4)

The Architect must keep provider identity/configuration distinct from per-capture raw provenance and avoid putting every raw payload on the primary Listing row.

### ListingObservation

An append-oriented historical record of a Listing as observed at a point in time. It must make price, availability, and status changes representable without erasing prior observations.

Candidate fields:

- `id`
- `listing_id`
- `observed_at`
- `asking_rent` (nullable)
- `available_from` (nullable)
- `status` (nullable only if the source does not establish it)
- `raw_snapshot` or immutable source reference (boundary unresolved in Q4)
- `created_at`

Whether observations store full snapshots, selected source claims, or immutable references is an Architect decision after Q4. Append-oriented history is mandatory.

## Domain Relationships

```text
Property 1 ── N Unit
Unit 1 ── N Listing
Listing 1 ── N ListingObservation
ListingSource 1 ── N Listing
```

A Listing may exist with `unit_id = NULL` until entity resolution is performed. Sharing a Property does not imply two Listings identify the same Unit.

## Domain Invariants

- **INV-001:** A Listing is never equivalent to a Unit.
- **INV-002:** Updating or removing current Listing state must not automatically destroy ListingObservation history.
- **INV-003:** A fact originating outside the system must remain traceable to its ListingSource and relevant Listing/Observation context.
- **INV-004:** Unknown data remains unknown. The system must not invent defaults such as setting an unknown bathroom count to `1`.
- **INV-005:** One Unit may be associated with multiple distinct Listings.
- **INV-006:** A Listing may exist without a canonical Unit association while entity resolution is incomplete.
- **INV-007:** Every database schema change is delivered through an Alembic migration using the repository's approved migration location and process.
- **INV-008:** Business and domain logic must not live directly in FastAPI route handlers.
- **INV-009:** Any cached current-state fact on Listing must be updated only in the same transaction that appends the corresponding ListingObservation. ListingObservation remains the historical authority.
- **INV-010:** Deleting, unlinking, or reassigning a Listing or Unit must not erase or orphan ListingObservation history or its provenance. A Listing with observations cannot be physically deleted in SPEC-001.
- **INV-011:** ListingObservation history is append-oriented. Recording a later capture, including an unchanged capture, creates a distinct Observation and never updates an existing Observation in place.
- **INV-012:** Property, Unit, and Listing each have independent internal identity. No identifier or uniqueness rule for one may substitute for the identity of another.

## Identity and Deduplication Boundary

SPEC-001 defines identity representation, not a deduplication algorithm:

- Listing has a stable internal identifier.
- Listing may carry a source/platform plus `external_listing_id` when available.
- Unit has an independent stable internal identifier.
- The model must allow multiple Listings to associate with one Unit in the future.

Determining whether Listing A and Listing B represent the same Unit belongs to a later Entity Resolution / Deduplication SPEC. SPEC-001 must not implement fuzzy matching, confidence scoring, similarity thresholds, or automatic merges.

## Functional Requirements

- **FR-001:** Persist Property, Unit, Listing, ListingSource, and ListingObservation as distinct domain concepts.
- **FR-002:** Associate Unit with Property and support multiple Units per Property.
- **FR-003:** Associate Listing with ListingSource and optionally with Unit.
- **FR-004:** Support multiple Listings per Unit without conflating Listing identities.
- **FR-005:** Append multiple observations for a Listing and retain historical values.
- **FR-006:** Preserve null/unknown semantics for facts not established by source data.
- **FR-007:** Preserve provenance sufficient to answer where an externally sourced fact came from.
- **FR-008:** Provide persistence/domain boundaries that later normalization and entity-resolution work can extend without changing the core identity distinction.
- **FR-009:** Validate the model primarily through domain, repository, migration, constraint, and history tests; a broad CRUD API is not required.

## Data Requirements

The approved implementation plan must explicitly define:

- Tables, foreign keys, relationship ownership, and nullable semantics.
- Uniqueness rules that do not accidentally claim unresolved records are identical.
- Indexes driven by known access and integrity needs rather than speculative optimization.
- Cascade and deletion behavior that protects provenance and observation history.
- Timestamp ownership and timezone strategy.
- Enum/check-constraint strategy with an evolution path.
- Decimal/money representation and currency semantics.
- Append behavior and immutability expectations for ListingObservation.
- Raw payload storage/reference boundary and retention considerations.
- Alembic migration and rollback/forward-fix safety.

No schema choice is approved merely because a candidate field appears in this Draft.

## Acceptance Scenarios

### Scenario A — Multiple Listings for One Unit

The system can represent a Parc Esta Unit X with Listing A from Platform A at SGD 4,500 and Listing B from Platform B at SGD 4,480 as two distinct Listings that may later resolve to the same Unit.

### Scenario B — Different Units in the Same Property

The system can represent Parc Esta Unit X (2BR, SGD 4,500) and Unit Y (3BR, SGD 5,500) as different Units. Sharing a Property must not merge them.

### Scenario C — Unknown Exact Unit

A Listing known only as Parc Esta, 2BR, SGD 4,500 can be stored with `unit_id = NULL` without inventing a canonical Unit, unit number, floor, or stack.

### Scenario D — Listing Price Change

One Listing can retain Observation 1 at SGD 4,500 and Observation 2 at SGD 4,300. Both observations remain queryable; the earlier price is not overwritten.

### Scenario E — Listing Becomes Unavailable

One Listing can retain an active observation followed by an unavailable observation. The active historical state remains represented.

### Scenario F — Provenance

For an asking-rent fact, the persistence model can identify the relevant Listing, ListingSource, and ListingObservation or immutable raw source reference that established it.

### Scenario G — Unknown Facts Remain Unknown

A source Listing with no established bathroom count, availability date, furnishing, or currency for a missing rent can be persisted with those facts null. No database default, repository, or domain service converts them to invented values such as `1`, `available now`, `unfurnished`, or `SGD`.

### Scenario H — Current-State Consistency and History Protection

Appending a newer Observation may update only the approved Listing current-state cache in the same transaction. The earlier Observation remains queryable, and attempts to physically delete a Listing with observations are rejected rather than cascading or orphaning its history and provenance.

### Scenario I — External Listing IDs Are Source-Scoped

Two different ListingSources may each use the same `external_listing_id`. They remain distinct Listings because uniqueness applies only to `(source_id, external_listing_id)`, while each ListingSource retains its own UUID identity.

### Scenario J — Re-observing Unchanged Content

When the same Listing is observed again with unchanged source claims, the system appends a new ListingObservation for the new capture context. Existing observations remain immutable, and any Listing current-state cache remains semantically unchanged.

## Non-Goals

SPEC-001 must not implement:

- Web scraping, browser automation, or crawlers for PropertyGuru, 99.co, Carousell, or any other portal.
- Automated agent contact, WhatsApp automation, negotiation, viewing booking, or payment.
- Market-rent estimation, commute calculation, CEA verification, LLM extraction, embeddings, or a vector database.
- Search ranking, recommendation, matching, user preferences, accounts, favorites, production UI, maps, or PWA functionality.
- A complete deduplication/entity-resolution algorithm.
- A complete real-estate ontology or speculative enrichment model.
- A broad generated CRUD API unless a narrowly scoped endpoint is justified by an acceptance test and approved in review.
- Redis, Kafka, Celery, Elasticsearch, MongoDB, LangChain, CrewAI, or AutoGen.

## Risks

- **R2 — Foundational schema risk:** incorrect entity boundaries will cause high rework across ingestion, normalization, deduplication, screening, and intelligence features.
- **History loss risk:** careless current-state updates or cascades could destroy observations.
- **False identity risk:** premature uniqueness rules could merge distinct units/listings or prevent legitimate duplicates.
- **Provenance risk:** raw-source and normalized data could become indistinguishable.
- **Ontology creep risk:** adding speculative property fields could turn a minimal foundation into an unmaintainable taxonomy.
- **Privacy/retention risk:** raw payloads may contain data that requires retention and minimization decisions.

## Open Questions

### Q1 — Canonical Unit creation with unknown exact identity

- **Question:** May the system create a canonical Unit when exact unit number/stack is unknown, or must the Listing remain unassociated until entity resolution establishes a Unit?
- **Why it matters:** This determines nullable foreign-key flow, uniqueness, provisional identity, and the risk of accidentally merging different 2BR units in one Property.
- **Default options:** (A) Listing remains `unit_id = NULL`; (B) create an explicitly provisional Unit with lifecycle/status; (C) create a canonical Unit from partial attributes.
- **Recommended option:** A for SPEC-001; it is the safest minimal model and avoids manufacturing identity. A later resolution SPEC may introduce provisional entities if justified.
- **Product Owner Decision:** APPROVED — use option A; unresolved Listings keep `unit_id = NULL` and no canonical Unit is invented.
- **Requires Product Owner Decision:** NO — resolved 2026-08-22

### Q2 — Rental granularity and room taxonomy

- **Question:** Should whole-unit, HDB room, co-living room, shared room, common room, and master room share one Unit abstraction in SPEC-001?
- **Why it matters:** The answer affects the meaning of Unit, listing type constraints, parent/child rentable spaces, and future matching.
- **Default options:** (A) SPEC-001 supports whole-unit only; (B) one Unit abstraction with a minimal rental-granularity discriminator; (C) model rentable spaces/rooms as separate entities now.
- **Recommended option:** A unless room-rental is an immediate MVP requirement; avoid a room hierarchy without a confirmed use case.
- **Product Owner Decision:** APPROVED — SPEC-001 covers whole-unit rentals only; room and co-living taxonomy is deferred.
- **Requires Product Owner Decision:** NO — resolved 2026-08-22

### Q3 — Minimum Property identity and address requirements

- **Question:** Are exact address and postal code mandatory to create Property, particularly for incomplete manual/imported sources?
- **Why it matters:** Mandatory address fields improve identity quality but may reject useful incomplete Listings; nullable fields increase duplicate Property risk.
- **Default options:** (A) exact address/postal code required; (B) name plus partial address allowed; (C) source-only Listing allowed until Property resolution.
- **Recommended option:** C for incomplete intake, with Property creation requiring an approved minimum identity contract from Architect review.
- **Product Owner Decision:** APPROVED — incomplete intake may remain an unresolved source Listing. A canonical Property requires `name` plus at least one of `postal_code` or `address`, as frozen by Architect and accepted by Product Owner.
- **Requires Product Owner Decision:** NO — resolved 2026-08-22

### Q4 — Raw provenance storage boundary

- **Question:** Should raw source content live as immutable JSON snapshots in PostgreSQL, as references to Supabase Storage, or as a hybrid based on size/type?
- **Why it matters:** This affects traceability, transactional consistency, payload size, retention, privacy, and replayability.
- **Default options:** (A) PostgreSQL JSONB; (B) immutable Storage object plus database metadata/hash; (C) size-based hybrid.
- **Recommended option:** C in principle, but the threshold and retention policy require Architect/security review before implementation.
- **Product Owner Decision:** APPROVED — use hybrid provenance storage. JSON/text payloads up to 256 KiB may be inline JSONB; larger or non-JSON payloads use immutable Storage with persisted key/hash/type/size. Product Owner accepted the Architect threshold on 2026-08-22.
- **Requires Product Owner Decision:** NO — resolved 2026-08-22

### Q5 — Listing current state versus observation-derived state

- **Question:** Which mutable/current fields, if any, should be duplicated on Listing rather than derived from the latest Observation?
- **Why it matters:** Duplication can improve querying but risks divergence and history bugs.
- **Default options:** (A) observations are authoritative and Listing stores identity only; (B) Listing caches selected current state transactionally; (C) Listing stores all current fields plus history.
- **Recommended option:** B only for fields with a proven access need and a single transactional update rule; otherwise A.
- **Product Owner Decision:** APPROVED — Observations are authoritative; cache only proven current-state fields with atomic consistency rules.
- **Requires Product Owner Decision:** NO — resolved 2026-08-22

## Product Owner Decisions

The Product Owner approved the SPEC-001 Product Contract on 2026-08-22. Human Review subsequently restored the explicit append-oriented and independent-identity invariants and the source-scoped/exact-repeat scenarios without removing any existing invariant or scenario. The resulting contract includes Q1–Q5, INV-001–INV-012, Scenarios A–J, the 256 KiB inline provenance threshold, and the Property minimum identity contract. The automated pipeline has completed and Draft PR #2 is at the Human Approval Gate.

## Definition of Done

SPEC-001 is complete only when:

- Product Owner resolves the blocking product questions.
- Grok Architect reviews and freezes entity boundaries, null semantics, provenance, observation history, constraints, indexes, cascade behavior, timestamps, enums, and migration strategy.
- Approved SQLAlchemy/domain organization and Alembic migration implement only the frozen contract.
- Domain/repository/migration tests demonstrate Scenarios A–J and invariants INV-001–INV-012.
- Qwen independently derives acceptance expectations from the approved SPEC and reports structured QA results without modifying implementation.
- Grok Reviewer returns `APPROVE`; any `REQUEST_CHANGES`, `NEEDS_PRODUCT_DECISION`, or `NEEDS_ARCHITECTURE_DECISION` is resolved through the formal gate.
- CI framework, backend, frontend, and security checks pass.
- A human approves Feature-to-main merge.

Implementation, independent QA/review, and CI have completed. SPEC-001 does not satisfy Definition of Done until Human merge approval completes; Draft PR #2 remains unmerged.
