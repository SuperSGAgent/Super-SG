# SPEC-017 — Listing Evidence Boundary and Auditable Repair

## Status

- Product status: **M01 IMPLEMENTATION**
- Architecture: existing FastAPI acquisition module, immutable raw evidence, staged revisions, explicit Review
- Risk: **R2 — parser changes can alter approved business facts**

## Objective

Prevent content from related/recommended listings from entering the current listing's normalized facts, make inference provenance explicit, and route material changes to already-approved listings through a versioned human Review rather than silently overwriting canonical data.

## Scope

- Shichengzufang detail-page DOM boundary and parser v5.
- Typed provenance for title, description, address, source category, source tag, official lookup, and photo inference.
- Availability time interpretation metadata, policy evidence/conflicts, and visual furnishing metadata.
- Read-only stored-evidence audit and material-change reporting.
- Review of material parser updates to existing core listings.

## Invariants

- **INV-017-001:** When `node-details-card` is present, listing tags are read only from that region. `node-card-tags` in recommendation cards are never listing facts.
- **INV-017-002:** The immutable raw object and its SHA-256 remain the evidence of record. Reparse does not modify raw objects or historical revisions.
- **INV-017-003:** Evidence source is one of the explicit producer classes (`listing_title`, `listing_description`, `listing_address`, `source_category`, `source_tag`, `official_lookup`, `photo_inference`); a generic confidence score cannot erase the source boundary.
- **INV-017-004:** Availability evidence records granularity, earliest/latest supported date, reference date, and reference basis. The legacy `available_from` is only a compatibility anchor.
- **INV-017-005:** Contradictory policies are recorded as conflicts needing Review; they are not collapsed into a permissive fact.
- **INV-017-006:** Photo furnishing inference records local model/provider, detected objects, thresholds, and confidence. Explicit source text remains authoritative over photo inference.
- **INV-017-007:** A new parser revision with no material change for an existing source listing remains read-only. A material change becomes `update_pending` and requires explicit Review.
- **INV-017-008:** Rejecting an existing-listing update does not alter canonical observations. Approving it appends one immutable observation; it does not replace history or reset publication status.
- **INV-017-009:** A repair audit is read-only. It reports field differences and affected core listings but never auto-approves, auto-rejects, or writes a backfill.

## Parser Boundary

The preferred current-listing region is `.node-details-card`. Tags use `.node-tag` descendants of that region. Legacy fixtures without the card may use `.node-tag-row`, but descendants of `.node-card-tags` are excluded. Title, description, address, category, and individual own-listing tags are passed as distinct evidence segments.

## Review Contract

| Situation | Status | UI/API behavior |
|---|---|---|
| New listing, material revision | `pending_review` | Reviewable as a new draft import |
| Existing exact-source listing, unchanged revision | `approved / already_in_database` | Read-only |
| Existing exact-source listing, material revision | `pending_review / material_change` | Reviewable as `update_pending` |
| Material update rejected | `rejected` | Core listing unchanged |
| Material update approved | `approved` | New observation appended to existing listing |
| High-similarity suppressed duplicate | `high_similarity_duplicate` | Not reviewable |

The Review card must show the field diff, raw evidence identity, parser version, and whether approval creates a draft or appends an existing-listing observation.

## Compatibility and Migration

Migration `20260913_0020` changes only the configured parser version from v4 to v5. Downgrade restores v4. It does not rewrite staged revisions or core observations. Historical repair, if authorized later, begins by running the read-only audit and then creating versioned staging revisions through the normal acquisition/Review path.

## Out of Scope

- Automatically applying the 148 observed business-field corrections.
- Deleting historical tags, revisions, raw HTML, or media.
- Changing model configuration, recommendation behavior, PostGIS, POI, or commute services.
- Treating missing evidence as a negative fact.

## Acceptance

1. A negative fixture containing `可煮`, `马上入住`, `限男生`, `可养宠物`, and `带家具` only in recommendations produces none of those facts.
2. Listing 192680 retains own tags including `马上入住` but loses recommendation-only tags.
3. Evidence records source type and field-specific metadata.
4. A read-only audit completes without failures and reports affected counts.
5. Local transaction proof shows rejection adds zero core observations and approval adds exactly one, followed by rollback.
6. Focused and full local API/Web/Framework checks pass.
