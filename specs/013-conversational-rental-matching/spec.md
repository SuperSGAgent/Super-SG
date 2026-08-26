# SPEC-013 Conversational Rental Matching

## Objective

Connect the existing conversational requirement state machine to deterministic database-backed rental matching and the existing chat UI.

## Scope

- Accept natural-language rental turns through an authenticated API using only the existing canonical requirement surface.
- Use the existing structured LLM/provider boundary to propose requirement criteria, including the approved canonical furnishing criterion.
- Preserve multi-turn state, provenance, hard/soft distinction, contradictions, and bounded clarification.
- Convert only validated supported requirements into existing screening criteria.
- Search active database listings, apply deterministic screening, and rank hard-passing candidates by deterministic soft-match, soft-location, and target-rent proximity scores.
- Return only stored/derived listing facts and bounded explanations; render results, clarification, loading, empty, provider, backend, and unauthorized states in the existing UI.

## Invariants

### INV-001 — LLM boundary

- INV-001 LLM output is advisory, schema validated, and fail-closed.
- INV-002 The canonical requirement surface is exactly the approved existing surface plus furnishing for this SPEC; no unrelated fields are added.
- INV-003 Hard constraints are never weakened or replaced by soft preferences.
- INV-004 Unknown, ambiguous, contradictory, unsupported, and missing evidence remain explicit.
- INV-005 Search uses existing database records and deterministic screening; LLM never queries or writes the database.
- INV-006 Ranking is deterministic and explanations use only returned facts and screening evidence.
- INV-007 State revisions and turn provenance are monotonic and replay-safe.
- INV-008 Unknown or ambiguous aliases are rejected; provider normalization is explicit allowlist only.
- INV-009 Unauthorized requests remain denied and secrets/tokens never enter responses or logs.
- INV-010 The canonical requirement surface is not expanded; soft location is ranking-only, while only explicit hard location may exclude candidates.

## Scenarios

### SCN-001 — Structured and ranked rental conversation

- SCN-001 Two-bedroom, maximum-rent, and furnishing request yields structured hard/soft requirements; furnishing may be hard or soft, and soft furnishing ranks only.
- SCN-002 A second turn completes a missing location and searches the real database.
- SCN-003 A contradictory or stale turn is rejected without mutating prior state.
- SCN-004 Hard-failing listings are excluded from top matches; soft preferences affect deterministic order.
- SCN-005 Returned rent, bedrooms, furnishing, and title match database observations.
- SCN-006 No matches and provider/backend/unauthorized failures produce bounded UI states.
- SCN-007 Same inputs and database snapshot produce the same ranking and explanations.
- SCN-008 LLM output cannot directly write listings or arbitrary database data.

## Out of Scope

Scraping, external crawling/maps, commute calculation, messaging, negotiation, scheduling, new identity/profile systems, unrelated UI redesign, and weakening canonical schemas.
