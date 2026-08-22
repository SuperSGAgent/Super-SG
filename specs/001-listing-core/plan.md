# SPEC-001 — Rental Listing Intelligence Core: Approved Implementation Plan

## Status

- Product status: **PRODUCT CONTRACT APPROVED**
- Execution readiness: **READY FOR EXECUTION — PIPELINE NOT STARTED**
- Purpose: Execute only through the approved ARCH → BE → QA → REVIEW → CI → HUMAN pipeline

The Product Owner approved this plan and the frozen Architect contract on 2026-08-22. This readiness transition does not itself start providers, create business code, merge PR #2, or bypass any task or Human gate.

## Risk Assessment

SPEC-001 is **R2** because it changes the database schema, establishes identity and history semantics used by multiple later SPECs, and would cause significant cross-feature rework if its domain boundaries are wrong. It is not R3 because the system has no production data or external consumers yet, the migration has not been created, and execution remains gated.

## Proposed Architecture Boundary

Keep the existing modular monolith and `apps/api/src/api` layout. Introduce a focused rental-listing domain module only after contract approval. Domain behavior must remain separate from FastAPI route handlers and persistence-specific SQLAlchemy concerns.

A review candidate—not a frozen directory contract—is:

```text
apps/api/src/api/
├── domain/          # entities/value semantics/invariants without HTTP concerns
├── persistence/     # SQLAlchemy models, mappings, repositories
├── services/        # application/domain orchestration when behavior requires it
└── main.py          # composition and HTTP only
```

The Architect must prefer the smallest organization that keeps domain rules out of route handlers. Do not create empty layers or generic base abstractions merely to match this sketch.

## Review and Delivery Sequence

### 1. Product Owner Decision Gate

Resolve Q1–Q5 in `spec.md`. If any answer changes entity meaning, nullability, provenance, or acceptance behavior, the pipeline state must be `NEEDS_PRODUCT_DECISION`.

### 2. Architect Contract Freeze — ARCH-001 / Grok

The Architect reviews:

- Property/Unit/Listing/ListingSource/ListingObservation boundaries.
- Whether unresolved Listings can create provisional or canonical Units.
- Rental granularity and near-term room-rental scope.
- Current Listing state versus observation-derived state.
- Append/history and cascade guarantees.
- Provenance/raw-payload boundary and retention implications.
- Null versus unknown semantics.
- Future deduplication compatibility without implementing deduplication.
- Candidate constraints, indexes, timestamps, enum evolution, and money representation.

Output must be structured artifact operations only. The Architect may update SPEC/plan/ADR artifacts within scope and cannot modify business source code. If a durable architectural choice is required, create an ADR under the existing `docs/adr/` convention during the future ARCH task; no ADR is created by this Draft preparation.

### 3. SQLAlchemy Model Organization — BE-001 / Codex

After approval, implement separate persistence representations for the five domain concepts. Avoid a single oversized Listing table and avoid speculative enrichment tables. Decide explicitly whether domain objects are mapped directly or separated from ORM rows; choose the simplest approach that preserves invariant testability.

No implementation occurs in this Draft round.

### 4. Migration Approach

- Use Alembic through the existing Python/uv project.
- Place migration artifacts only in the repository's approved existing migration scope: `supabase/migrations/**` if the Architect confirms Alembic integration there, or document an approved Alembic location before implementation.
- Do not guess or create a second migration system during Draft preparation.
- Define upgrade behavior, constraint creation order, and rollback/forward-fix strategy before generating migration code.
- Validate migration on an empty database and, once seed/fixtures exist, against representative pre-migration state.

Open architecture concern: the repository has Alembic installed but no committed Alembic configuration. ARCH-001 must decide how Alembic-generated revisions and Supabase migration ownership coexist so PostgreSQL has one authoritative ordered migration history.

### 5. Repository and Domain-Service Boundary

- Repositories encapsulate persistence queries and transaction-facing storage operations.
- Domain/application services enforce cross-entity behavior such as appending an observation without deleting history.
- FastAPI handlers, if any are justified later, translate typed requests/responses and delegate behavior.
- No broad CRUD surface is planned. Prefer domain/repository/migration tests for SPEC acceptance.

### 6. Provenance Representation

The implementation contract must make every source-derived claim traceable through ListingSource and Listing/Observation context. Architect review chooses JSONB, immutable Storage references, or a hybrid for raw source material. Normalized values must not overwrite the only copy of raw source evidence.

### 7. Observation and History Strategy

- Treat ListingObservation as append-oriented.
- Establish ordering and duplicate-capture semantics for `observed_at`.
- Prevent Listing deletion/update cascades from silently removing observation history.
- If Listing caches current values, update cache and append observation atomically with a tested single rule.
- Explicitly test multiple prices and active→unavailable history.

### 8. Null and Unknown Semantics

- Nullable means the fact is not established, not zero, false, one, or an inferred default.
- Do not encode unknown through sentinel strings such as `UNKNOWN` unless the Architect demonstrates why null is insufficient.
- Distinguish not supplied, not applicable, and explicitly observed values only where a current acceptance scenario requires it.
- Do not require exact unit number to persist an unresolved Listing.

### 9. Index and Uniqueness Strategy

Architect review must evaluate, not automatically approve:

- Source/platform plus external listing identifier uniqueness, including null and repost behavior.
- Foreign-key indexes for Property→Unit, Unit→Listing, Source→Listing, and Listing→Observation.
- Observation lookup/order index such as Listing plus observation time.
- Property identity candidates such as postal code/address without treating incomplete values as proven identity.
- Partial indexes/constraints only where PostgreSQL semantics are understood and acceptance behavior demands them.

No uniqueness rule may imply that matching partial attributes prove two Units or Listings are the same.

### 10. Future Deduplication Compatibility

Keep stable independent IDs for Unit and Listing, nullable `listing.unit_id`, preserved source identifiers, and historical observations. A future resolution layer may attach/re-attach Listings to Units through an audited process. SPEC-001 must not add fuzzy matching, similarity scoring, automatic merge, or dedupe confidence behavior.

## Test Strategy

### Domain tests

- INV-001 through INV-010.
- Unknown fields remain null and are not defaulted.
- Multiple Listings can refer to one Unit.
- Different Units in one Property remain distinct.
- Listing current-state cache updates are atomic with Observation append.

### Repository and constraint tests

- Nullable Unit association for Listing.
- Foreign-key integrity and approved uniqueness semantics.
- Provenance traversal from observed fact to source.
- Cascade behavior protects history.
- Physical deletion of a Listing with observations is rejected.

### Observation-history tests

- Two prices for one Listing remain as two observations.
- Active then unavailable remains historical.
- Append behavior does not overwrite prior rows.
- Current-state cache and the appended Observation cannot diverge on transaction failure.

### Migration tests

- Upgrade from clean schema.
- Constraint/index presence.
- Approved downgrade or documented forward-fix behavior.
- Repeatable CI setup using ephemeral PostgreSQL/Supabase-compatible infrastructure once implementation begins.

### Independent QA

Qwen derives expectations from the approved SPEC, acceptance scenarios, and frozen contract. QA is read-only for `apps/api/**`, `apps/web/**`, and `supabase/**`; failures produce structured Bug Artifacts for the implementation role.

## API Strategy

No full CRUD API is planned. If the Architect proposes a minimal API solely for an acceptance test, the plan must explain why domain/repository tests are insufficient and obtain scope approval before implementation.

## Validation and Gates

Before implementation may be authorized:

1. Product Owner resolves blocking questions.
2. ARCH-001 freezes the contract or returns a formal blocker state.
3. Task Contract remains valid and routes exactly ARCH → BE → QA → REVIEW.
4. Database-mutating BE-001 remains serialized.
5. Feature-to-main remains human-only after CI.

Before the pipeline is explicitly started, readiness validation is limited to:

```text
devctl validate
devctl run SPEC-001 --dry-run
```

Both commands must make zero paid Provider calls and zero business-code changes. Formal execution is prepared but remains not started until an explicit `devctl run SPEC-001` action.
