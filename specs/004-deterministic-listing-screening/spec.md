# SPEC-004 Product Contract — Deterministic Single-Listing Screening

Status: PLANNING — Human Contract Review required.

# Objective

For Singapore renters with explicit hard and soft rental requirements, evaluate one normalized listing against those requirements and return a deterministic, explainable screening result that clearly separates hard-constraint failures, soft-constraint matches, unknown or missing evidence, and unsupported criteria.

# Scope

## User and outcome

- The caller supplies exactly one persisted canonical Listing/Observation context from SPEC-001/002 and one explicit renter-requirements object.
- The system evaluates only stated criteria; absence of a renter criterion means “not evaluated,” never an inferred preference.
- The result contains one criterion decision per submitted criterion, an overall hard-constraint outcome, a soft-match summary, and rule/evidence provenance.
- Screening is pure and read-only. It creates no Listing, Observation, renter profile, recommendation, message, task, or external side effect.

## Canonical evidence boundary

- Listing evidence comes only from existing SPEC-001 identities/current Observation history and SPEC-002 normalized values, field statuses, issues, and rule provenance.
- The caller selects the Observation/effective canonical snapshot to screen; SPEC-004 does not silently choose a different observation or infer fresher data.
- `PRESENT` normalized evidence may be evaluated. `MISSING`, `AMBIGUOUS`, or `INVALID` evidence produces `UNKNOWN` for a supported criterion and never produces a pass or match.
- Raw listing payloads, title/description interpretation, external enrichment, geocoding, and unstored facts are not evidence.

## First-version supported criteria

The first version supports explicit hard or soft criteria over:

- maximum monthly rent in SGD;
- minimum bedroom count;
- minimum bathroom count;
- minimum floor area in square feet;
- accepted furnished statuses;
- latest acceptable availability date.

Each criterion has a stable criterion identifier, kind (`HARD` or `SOFT`), operator fixed by its type, and typed target value. Criteria outside this closed set are returned as `UNSUPPORTED`; they are not interpreted approximately.

## Decision model

Each submitted hard criterion produces exactly one of:

- `HARD_PASS` — supported criterion and present canonical evidence satisfies the rule;
- `HARD_FAIL` — supported criterion and present canonical evidence contradicts the rule;
- `UNKNOWN` — supported criterion lacks valid, unambiguous canonical evidence;
- `UNSUPPORTED` — criterion type is outside the frozen first-version set.

Each submitted soft criterion produces exactly one of:

- `SOFT_MATCH` — supported criterion and present canonical evidence satisfies the rule;
- `SOFT_MISS` — supported criterion and present canonical evidence does not satisfy the rule;
- `UNKNOWN` — supported criterion lacks valid, unambiguous canonical evidence;
- `UNSUPPORTED` — criterion type is outside the frozen first-version set.

Overall hard outcome is:

- `HARD_FAIL` when at least one hard criterion is `HARD_FAIL`;
- otherwise `UNKNOWN` when at least one hard criterion is `UNKNOWN` or `UNSUPPORTED`;
- otherwise `HARD_PASS` when every submitted hard criterion is `HARD_PASS`;
- `NO_HARD_CRITERIA` when no hard criteria were submitted.

Soft criteria never override a hard failure or convert unknown evidence into a pass. The result reports soft match/miss/unknown/unsupported counts but does not calculate a score or rank.

## Explanation and provenance

Every decision includes:

- criterion ID, kind, type, operator, and target;
- decision status;
- stable screening rule ID and rule-set version;
- canonical Listing and Observation identity;
- evidence field, normalized value when present, SPEC-002 field status, and normalization provenance reference;
- a bounded machine-readable reason code and concise human-readable explanation.

# Invariants

## INV-001 — One listing per evaluation

Each request evaluates exactly one canonical listing snapshot and returns exactly one screening result. Batch or implicit comparison behavior is prohibited.

## INV-002 — Explicit requirements only

Only submitted renter criteria are evaluated. The system does not infer budget, location, size, furnishing, availability, lifestyle, or other preferences.

## INV-003 — Canonical evidence only

Decisions use only persisted SPEC-001/002 canonical identities and normalized evidence. Raw text interpretation, enrichment, scraping, unstored facts, and external data are excluded.

## INV-004 — Missing or ambiguous never passes

`MISSING`, `AMBIGUOUS`, or `INVALID` listing evidence yields `UNKNOWN` for a supported hard or soft criterion and can never yield `HARD_PASS` or `SOFT_MATCH`.

## INV-005 — Hard and soft semantics remain separate

Hard criteria produce hard decisions; soft criteria produce soft decisions. Soft matches cannot offset, score over, or hide a hard failure.

## INV-006 — Deterministic evaluation

Given the same criterion set, canonical listing snapshot, rule-set version, and evaluation context, the ordered decisions, reason codes, explanations, provenance, counts, and overall outcome are identical.

## INV-007 — Closed supported-criteria set

Unknown criterion types are returned as `UNSUPPORTED`. The system does not guess an operator, map them to a similar criterion, or silently ignore them.

## INV-008 — Complete criterion accounting

Every submitted criterion appears exactly once in the result with one permitted decision status. Duplicate criterion IDs or structurally invalid targets reject the evaluation request rather than producing partial output.

## INV-009 — Rule-level explainability

Every decision contains a stable rule ID, bounded reason code, explanation, target, evidence reference, and the canonical identities needed to reproduce the evaluation.

## INV-010 — Provenance continuity

When evidence is present, the screening decision preserves the SPEC-002 normalization field status and provenance reference. SPEC-004 does not replace upstream provenance with an untraceable derived claim.

## INV-011 — Overall hard outcome is conservative

Any `HARD_FAIL` makes the overall result `HARD_FAIL`. In the absence of failure, any hard `UNKNOWN` or `UNSUPPORTED` makes the overall result `UNKNOWN`. Only all-pass hard evidence produces overall `HARD_PASS`.

## INV-012 — Read-only screening

Evaluation does not create, update, or delete canonical entities, Observations, caches, renter profiles, criteria, or evaluation records in the first version.

## INV-013 — No entity or fact inference

Screening performs no fuzzy entity resolution, address matching, geocoding, unit conversion, currency conversion, temporal guess, or extraction from title/description.

## INV-014 — No ranking or autonomous action

The result is not a recommendation, score, rank, comparison, alert, message, viewing request, negotiation step, or authorization for an autonomous action.

## INV-015 — Numeric and temporal boundaries are exact

Supported numeric comparisons use canonical decimal/integer values without lossy float conversion. Date comparison uses the canonical date and the explicit renter target without timezone or “soon” inference.

# Scenarios

## SCN-001 — All hard constraints pass

Given present canonical evidence satisfying every submitted hard criterion, each decision is `HARD_PASS` and overall hard outcome is `HARD_PASS`.

## SCN-002 — One hard constraint fails

Given rent above an explicit hard maximum while other hard criteria pass, rent is `HARD_FAIL` and overall outcome is `HARD_FAIL`.

## SCN-003 — Missing hard evidence

Given a minimum-bathrooms hard criterion and canonical bathroom status `MISSING`, that decision and the overall hard outcome are `UNKNOWN`, never pass.

## SCN-004 — Ambiguous or invalid evidence

Given a supported criterion whose upstream field is `AMBIGUOUS` or `INVALID`, the decision is `UNKNOWN` and includes the upstream status/provenance and a stable missing-valid-evidence reason.

## SCN-005 — Soft match and miss

Given present evidence and two soft criteria where one is satisfied and one is not, the decisions are `SOFT_MATCH` and `SOFT_MISS`; both are reported without changing the hard outcome.

## SCN-006 — Unsupported hard criterion

Given a hard criterion for commute time, neighborhood vibe, or another unsupported type, it is `UNSUPPORTED`; without a hard fail, overall hard outcome is `UNKNOWN`.

## SCN-007 — Unsupported soft criterion

Given an unsupported soft criterion, it is `UNSUPPORTED`, is counted separately, and is not dropped or converted into `SOFT_MISS`.

## SCN-008 — No hard criteria

Given only soft criteria, overall hard outcome is `NO_HARD_CRITERIA` and soft results are still returned individually.

## SCN-009 — Duplicate criterion ID

Given two submitted criteria with the same criterion ID, the request is structurally rejected and no partial screening result is returned.

## SCN-010 — Same input is deterministic

Given identical ordered criteria and canonical snapshot evaluated repeatedly under the same rule-set version, the full result is identical.

## SCN-011 — Observation provenance is explicit

Given a Listing with multiple Observations, the result identifies the selected Observation and evidence provenance; it does not silently substitute another snapshot.

## SCN-012 — Exact boundary values

Given rent exactly equal to a hard maximum or bedrooms exactly equal to a minimum, the inclusive comparison passes and the explanation names the exact operator and values.

## SCN-013 — Furnishing accepted set

Given present canonical furnishing evidence, membership in an explicit accepted set yields pass/match; non-membership yields fail/miss without synonym inference.

## SCN-014 — Availability deadline

Given a present canonical availability date on or before the explicit latest acceptable date, the criterion passes/matches; a later date fails/misses; missing date is `UNKNOWN`.

## SCN-015 — Read-only behavior

Given any successful evaluation, canonical database state and Observation history are unchanged.

## SCN-016 — Hard failure plus unknown

Given one `HARD_FAIL` and another hard `UNKNOWN`, both remain visible and overall outcome is `HARD_FAIL`; the unknown is not hidden.

# Traceability

| Requirement | Covered scenarios |
|---|---|
| INV-001 | SCN-001, SCN-008 |
| INV-002 | SCN-005, SCN-006, SCN-007 |
| INV-003 | SCN-004, SCN-011, SCN-015 |
| INV-004 | SCN-003, SCN-004, SCN-014 |
| INV-005 | SCN-005, SCN-016 |
| INV-006 | SCN-010, SCN-012 |
| INV-007 | SCN-006, SCN-007 |
| INV-008 | SCN-009 |
| INV-009 | SCN-001, SCN-002, SCN-012 |
| INV-010 | SCN-003, SCN-004, SCN-011 |
| INV-011 | SCN-001, SCN-002, SCN-003, SCN-006, SCN-016 |
| INV-012 | SCN-015 |
| INV-013 | SCN-006, SCN-013 |
| INV-014 | SCN-005, SCN-008 |
| INV-015 | SCN-012, SCN-014 |

# Out of Scope

- Multi-listing input, comparison, ranking, scoring, recommendation, shortlist ordering, or “best match” selection.
- Search, filtering across a collection, saved searches, alerts, or notifications.
- Scraping, crawling, browser automation, feed ingestion, OCR, image/document processing, or enrichment.
- Messaging, viewing scheduling, agent contact, negotiation, payment, or any autonomous/external action.
- Fuzzy Property/Unit/Listing resolution, address matching, geocoding, deduplication, or cross-source linkage.
- Inference from title, description, images, neighborhood reputation, market data, or unstated renter behavior.
- Currency, area, or date conversion when canonical evidence is absent or ambiguous.
- Commute time, school distance, amenity distance, neighborhood quality, floor level interpretation, lease clauses, pet policy, or other criteria outside the frozen supported set.
- Persisted renter profiles, saved criteria, screening history, analytics, model training, or feedback learning.
- Changes to SPEC-001 identities/history, SPEC-002 normalization, or SPEC-003 intake authentication/authorization.
