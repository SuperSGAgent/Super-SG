# SPEC-012 Product Contract — Conversational Listing Intake

## Objective

Accept natural-language rental listing information over multiple chat turns, extract only structured claims through a replaceable LLM provider, deterministically validate and merge an application-controlled draft, obtain explicit confirmation, and persist the normalized listing through the existing authenticated intake pipeline so it appears in Rentals.

## Scope

- One authenticated conversation-turn endpoint carrying an opaque conversation id, monotonic client draft revision, user message, current draft, and optional explicit confirmation.
- Structured LLM extraction for the existing listing fields: address/location, rent, bedrooms, bathrooms, sqft, furnishing, available date, listing URL, title, description, source, and external listing ID.
- Deterministic field-state classification (`PRESENT`, `MISSING`, `AMBIGUOUS`, `INVALID`), last-explicit-value-wins merge, useful required-field follow-up, concise confirmation summary, and save through `normalize_single_listing`.
- Required fields for save are a present property address and a present unambiguous monthly SGD rent. Other supported fields are optional enrichment and never block completion indefinitely.
- Saved records use the configured existing manual source and `user_provided` provenance; duplicate, auth, validation, provider, and persistence errors remain bounded API outcomes.
- The existing Rentals UI gains a chat intake surface and renders loading, follow-up, confirmation, success, duplicate, unauthorized, provider, validation, and backend failure states.

## Responsibility boundary

The LLM provider proposes a versioned structured extraction envelope only. It never receives database access and never writes application state. Schema validation, field validation, merge/revision rules, required-field selection, normalization, authorization, and persistence remain deterministic application responsibilities.

## Invariants

## INV-001 — Monotonic conversation turns
Every accepted turn has one conversation id and strictly increases the supplied draft revision.

## INV-002 — Untrusted model output
LLM output is untrusted; malformed, extra-field, unsupported, or missing-schema output fails closed without mutating the prior draft.

## INV-003 — Explicit claims only
Only claims grounded in the current user message may be proposed; no defaults or inferred listing facts are accepted.

## INV-004 — Explicit field states
Each supported field has exactly one explicit state and values are never silently converted from `AMBIGUOUS` or `INVALID` to `PRESENT`.

## INV-005 — Deterministic correction
A later explicit valid value replaces an earlier value for the same field; the returned revision and field source turn make the correction visible.

## INV-006 — Bounded required fields
Required save fields are address and monthly SGD rent; optional missing fields do not block confirmation forever.

## INV-007 — Targeted clarification
The server returns a targeted follow-up for the highest-priority unresolved required field and does not ask for already-present fields.

## INV-008 — Explicit persistence boundary
Persistence requires explicit confirmation and always uses the existing normalization/domain/intake transaction path.

## INV-009 — Existing security and invariants
Auth, duplicate handling, database invariants, and source ownership remain enforced by existing mechanisms.

## INV-010 — Replaceable configured provider
The provider is replaceable and configured only through environment/config; missing configuration fails closed without invented credentials.

## INV-011 — Draft identity and privacy
Conversation drafts are not canonical Listing/Property/Unit identities and contain no secrets or unbounded transcript.

## INV-012 — Regression and Framework preservation
Existing SPEC-001–011 behavior, Framework files, routing/DAG semantics, and audit ledgers remain unchanged.

## INV-013 — No external action
No scraping, crawling, ranking, negotiation, scheduling, messaging, or autonomous external action is introduced.

## Scenarios

## SCN-001 — First-turn extraction
First turn extracts known fields and asks for the missing address or rent.

## SCN-002 — Multi-turn merge
A second turn merges new fields without losing previous values.

## SCN-003 — Ambiguity handling
Ambiguous rent/date/furnishing remains ambiguous and produces a targeted question.

## SCN-004 — Invalid values
Invalid values remain invalid and are not persisted.

## SCN-005 — Correction
A later explicit value corrects the prior field.

## SCN-006 — Confirmation summary
A concise structured summary precedes save.

## SCN-007 — Successful persistence
Explicit “保存”/confirm persists a real listing through the existing intake path.

## SCN-008 — Safe failures
Duplicate, unauthorized, validation, persistence, provider timeout, and malformed output fail safely.

## SCN-009 — Rentals visibility
Persisted listing is available to the existing Rentals/search UI.

## SCN-010 — Regression
Existing completed SPEC regressions remain green.

## Out of scope

Durable transcript storage, user profiles, external listing ingestion, crawling, OCR, enrichment, negotiation, viewing scheduling, autonomous messaging, new listing identity semantics, destructive migrations, and Framework/DAG redesign.
