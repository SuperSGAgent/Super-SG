# SPEC-046 — Candidate-aware dialogue (M2)

Status: implementation. Baseline: c243aac (SPEC-045 merged).
Authority: docs/Super-SG-Phase-A-B-Action-Guide.md A2–A4; all six section-12 defaults accepted by owner 2026-10-19.

## Contract

The canonical task preference remains authoritative. Retrieve after the first valid fact, analyse facets for at most 50 retrieved candidates internally, and disclose at most three total. No new profile store or database migration.

Build bounded candidate facets from verified structured evidence and criterion statuses. Unknown, missing or ambiguous listing facts never become user questions about already confirmed preferences. Choose one useful unresolved question by deterministic eligibility-impact × ranking-impact × user-relevance / answer-cost. Pending ambiguity wins; stable ordering resolves ties. Essential object/affordability/scope gaps remain blockers; optional lifestyle questions require both explicit user relevance and real known candidate differences. All-equal or all-unknown optional facets produce no filler questions.

Persist a bounded semantic question signature in existing consultation JSON: unchanged fact/facet context must not loop, while an actual changed preference or inventory distribution may make the question useful again. Known, flexible and declined fields are skipped, except a new genuine pending ambiguity.

The optional advisor model receives only aggregate counts and closed field/reason codes, never internal candidate IDs, addresses, titles, individual rents or descriptions. Server action, question selection, qualification and card order remain authoritative. A model may not choose candidates. Policy advisor-policy-v5 explicitly separates new results from historical v1 snapshots.

School/work destinations are soft coarse retrieval hints, not hard residential zones or verified commute evidence. Exact geocoding and provider commute remain M4/M5. Existing qualitative cooking requirements stay conservative; Boolean permission aliases must not duplicate or override qualitative constraints without user evidence.

## Acceptance

Different known candidate distributions change question priority. Full confirmed requirements recommend in the same turn without confirmation. Confirmed/flexible/declined facts are not re-asked. Missing listing evidence is labelled for verification. No-stock retains hard constraints. Mixed primary/alternatives total <=3. Hidden identifiers cannot enter advisor model prompts. Replay and ownership/revision fences remain intact. Real provider extraction and Chrome UAT must be separately evidenced from deterministic fixtures.

## Out of scope

M3 weighted ranking/explanations/final Phase-A qualification, M4–M6 provider integration, communication workers, original business-database cutover.

Performance scope: the facet planner consumes a bounded 50-row search page. Existing search evaluates its eligible database pool before paging; bounded retrieval/performance qualification is tracked in M3, not claimed solved by this milestone.
