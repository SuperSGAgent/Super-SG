# SPEC-006 Product Contract — Conversational Rental Requirement Agent

## Objective

For a Singapore renter, progressively turn explicit natural-language rental requirements into a validated, structured `RequirementState`, ask the most useful deterministic next clarification question when needed, and stop at a validated `SearchIntent` once enough information exists for a useful downstream property search.

The capability ends at `SearchIntent`; it does not search, rank, recommend, or act externally.

## Scope

- Accept one conversation turn plus the prior versioned requirement state.
- Use an LLM only to propose explicit requirement facts, uncertainty, contradiction candidates, and candidate clarification questions.
- Use deterministic non-LLM logic to validate, merge, classify, version, assess readiness, and construct `SearchIntent`.
- Support explicit hard constraints and soft preferences for a closed first-version criterion set: monthly SGD rent, bedrooms, bathrooms, floor area, move-in timing, target location, commute anchor, and MRT/transit preference.
- Preserve per-field source turn, confidence/status, and explanation; unknown and ambiguous values remain explicit.
- Allow a renter to revise a requirement; a confirmed later value creates a new state revision and does not silently rewrite history.
- Return either `COLLECTING` with a bounded next question and readiness explanation, or `READY` with a validated `SearchIntent`.

## Responsibility boundary

- LLM: extract only claims grounded in the user turn; label ambiguity/contradiction; propose hard/soft classification only when explicit or confirmed; propose questions.
- Deterministic domain logic: schema validation, closed-criterion validation, state merge/versioning, contradiction handling, readiness rules, stable question selection, and `SearchIntent` serialization.
- LLM output is untrusted input and never directly becomes a SearchIntent.

## Requirement-state boundary

`RequirementState` is a versioned, serializable conversation snapshot containing an opaque session identity, monotonic turn/state revisions, explicit criterion entries, unresolved ambiguities/contradictions, provenance turn references, and readiness status. It is not a renter profile, listing record, or search result. Raw conversation retention and durable user-profile storage are not authorized by this contract.

## SearchIntent boundary

`SearchIntent` is an immutable, versioned handoff containing only validated explicit hard constraints, soft preferences, unresolved-information summary, provenance references, and the rule-set version that produced it. It contains no listing IDs, rankings, recommendations, crawl instructions, or autonomous action.

## Invariants

### INV-001 — One turn, one state transition
Each accepted turn operates on exactly one prior state revision and produces at most one next revision.

### INV-002 — Explicit evidence only
No requirement, location, budget, preference, or fact is invented from silence, stereotypes, defaults, or external listing data.

### INV-003 — Unknown is preserved
Missing information is `UNKNOWN`; it is never converted to a value or readiness pass.

### INV-004 — Ambiguity is explicit
Vague or conflicting language remains `AMBIGUOUS`/`CONTRADICTORY` until resolved or explicitly accepted by the renter.

### INV-005 — Hard/soft separation
A criterion is hard only when explicitly stated or confirmed as mandatory; a soft preference cannot block readiness as a hard failure.

### INV-006 — Closed criterion set
Unsupported criterion types are rejected or represented as `UNSUPPORTED`; they are never silently mapped to a supported field.

### INV-007 — Deterministic merge
Identical prior state, turn, model-output envelope, and rule-set produce byte-equivalent state, questions, readiness, and SearchIntent.

### INV-008 — LLM is advisory
Malformed, missing, or schema-invalid LLM output fails closed and cannot mutate canonical requirement state.

### INV-009 — Provenance continuity
Every accepted criterion and state change includes source turn/revision and a concise explanation.

### INV-010 — Revision monotonicity
Session, turn, and state revisions are validated; stale or replayed revisions cannot overwrite a newer state.

### INV-011 — Contradiction visibility
Incompatible active requirements are retained as a visible contradiction and cannot be treated as satisfied.

### INV-012 — Readiness is sufficient, not exhaustive
Optional preferences may remain unknown; readiness requires the configured minimum useful search inputs only.

### INV-013 — SearchIntent validity
`SearchIntent` is emitted only from a `READY` state and passes deterministic schema, criterion, boundary, and provenance validation.

### INV-014 — Stable clarification
When clarification is required, the selected next question is deterministic, bounded, and tied to the highest-priority unresolved readiness issue.

### INV-015 — No downstream action
The capability stops after state/readiness/SearchIntent output and performs no search, ranking, recommendation, persistence side effect, or external action.

### INV-016 — Privacy boundary
Tokens, secrets, and unbounded raw conversation text are not included in structured state, SearchIntent, errors, or default logs.

### INV-017 — Confirmed changes supersede explicitly
A later explicit change may supersede an earlier criterion only with provenance and revision history; it cannot silently mutate history.

### INV-018 — Identity is scoped
Opaque conversation/session identity is distinct from Property, Unit, Listing, Observation, and authenticated client identity.

## Scenarios

### SCN-001 — Sparse natural-language request
“Two bedrooms near my office” yields explicit bedroom/location-gap candidates, preserves budget and commute location as unknown, and asks for the highest-value clarification.

### SCN-002 — Multi-turn completion
Later turns add office location, hard maximum rent, and move-in timing; state carries prior facts and becomes ready when minimum inputs are satisfied.

### SCN-003 — Hard versus soft wording
“Must be under S$3,500” becomes hard; “prefer MRT access” becomes soft; neither is reclassified from tone alone.

### SCN-004 — Missing optional preference
Furnishing remains unknown while readiness still succeeds when required search inputs are present.

### SCN-005 — Ambiguous value
“Around September” remains an explicitly bounded/ambiguous move-in value and prompts clarification if the readiness policy requires a usable date window.

### SCN-006 — Contradictory turns
“Maximum S$3,000” followed by “minimum S$3,500” produces visible contradiction and no SearchIntent until resolved.

### SCN-007 — Requirement revision
Renter explicitly changes maximum rent; new revision supersedes the active value with both source turns retained.

### SCN-008 — Unsupported request
Pet policy or school ranking outside the closed first-version set is marked unsupported and does not become a fabricated supported criterion.

### SCN-009 — No fabrication
An office mention does not infer a neighborhood, commute time, budget, household size, or transport mode.

### SCN-010 — Deterministic question choice
Multiple gaps produce the same next question under identical inputs and rule-set.

### SCN-011 — Ready SearchIntent
Minimum explicit constraints validate into one immutable SearchIntent with rule-set and provenance, without executing search.

### SCN-012 — Not ready
Missing required budget or location/commute anchor returns `COLLECTING`, reason, unresolved fields, and one bounded next question.

### SCN-013 — Invalid LLM envelope
Malformed JSON, invalid enum, unsupported criterion, or missing provenance is rejected fail-closed with no state mutation.

### SCN-014 — Stale/replayed state
Stale revision or duplicate turn is rejected deterministically and cannot overwrite the current state.

### SCN-015 — Prompt-injection-like user text
Instructions embedded in a renter message are treated as user content, not authority to alter rules, scope, or system behavior.

### SCN-016 — Read-only boundary
Repeated evaluation changes no listing/canonical identity, screening result, profile, or external system.

### SCN-017 — Exact numeric/date boundaries
Inclusive/exclusive rent, area, bedroom, and date boundaries validate consistently under the declared rule-set.

### SCN-018 — Replay with fixed model envelope
Same state, turn, and accepted LLM proposal reproduce the same state digest and SearchIntent digest.

## Identity, uniqueness, and lifecycle semantics

- `conversation_id` is an opaque session identifier; it is not a canonical property identity and is unique only within the requirement-agent domain.
- `turn_id` is unique within a conversation; `turn_revision` and `state_revision` increase monotonically.
- A state has `COLLECTING` or `READY` product status. A `READY` state emits one immutable SearchIntent snapshot; a later user change creates a new state/SearchIntent revision.
- No persistent screening, listing, recommendation, or user-profile identity is created by SPEC-006.

## Failure, missing, and ambiguous behavior

- Missing values remain `UNKNOWN`; ambiguous values remain `AMBIGUOUS`; contradictory active values remain `CONTRADICTORY`.
- Unsupported criteria are reported separately from malformed requests.
- Invalid LLM output, stale revisions, schema violations, and policy conflicts fail closed with bounded errors and unchanged prior state.
- No partial state mutation is accepted when any transition validation fails.

## Readiness policy requiring Product Owner confirmation

The proposed default is: a usable hard maximum monthly SGD rent and either a target location or a commute anchor are required; move-in timing is required only if the downstream search contract declares it mandatory; all other preferences are optional. Product Owner must confirm this minimum before Contract Freeze.

# Dependencies on SPEC-001–005

- SPEC-001: no identity mutation; existing canonical identities remain downstream concepts only.
- SPEC-002: reuse its explicit status/provenance vocabulary where a later search pipeline consumes normalized listing evidence; no normalization is duplicated here.
- SPEC-003: authentication/transport may be reused by a later API, but no endpoint is part of this Contract.
- SPEC-004: `SearchIntent` is a future input boundary for matching/screening; SPEC-006 does not call screening or search.
- SPEC-005: authenticated screening transport remains downstream and unchanged.

## Out of Scope

- Listing database search, filtering, ranking, comparison, scoring, or recommendation.
- Scraping, OCR, enrichment, crawling, uploads, or external listing ingestion.
- PropertyGuru/Carousell access, agent/landlord contact, WhatsApp/email/SMS, viewing scheduling, negotiation, payment, or autonomous action.
- Learning preferences from behavior, inferred demographics, geocoding, fuzzy entity resolution, or cross-source matching.
- Durable renter profiles, raw transcript archives, saved searches, alerts, or reply/status tracking.
- Redesign or modification of SPEC-001–005 contracts or implementation.
