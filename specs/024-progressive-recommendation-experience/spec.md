# SPEC-024 — Progressive recommendation experience

## Goal

Start useful, evidence-bound rental recommendations after the first validated preference while continuing to ask only questions that can materially change candidate eligibility or ordering.

## Frozen contracts

- Any non-empty authoritative `PreferenceState` starts a backend search. Search does not wait for a complete questionnaire or for a model-provided readiness flag.
- The model may propose preference patches and conversational wording, but it cannot claim inventory, prices, match counts, routes, or eligibility. Those claims come from backend search, screening, and route evidence only.
- Each accepted turn may create one immutable recommendation snapshot bound to task, workflow run, preference revision, catalog revision, rule set, score version, selected observation IDs, and generation time.
- A snapshot contains at most five displayed candidates. Confirmed matches are separated from candidates that lack evidence for a hard condition.
- Each candidate exposes satisfied facts, soft trade-offs, unknown facts, and a route evidence identifier only when a current M07 cache entry exists.
- The next question is selected from unresolved clarifications or from the missing dimension that varies across the most current candidates. It is not a fixed questionnaire.
- Zero-result relaxations are proposals only. They contain an explicit acceptance message and never mutate authoritative preferences without a later user turn.
- The current recommendation endpoint returns only a snapshot whose preference revision equals the task's current revision and enforces task ownership.
- The browser keeps the last complete snapshot while a newer turn is running, then atomically replaces it with the newer revision. Refresh restores the current server snapshot rather than trusting a stale browser copy.

## Failure and truthfulness rules

- Ambiguous locations are disclosed and no candidate is described as a location match.
- Fewer than three available candidates are shown honestly; the service never manufactures candidates to meet a display target.
- Missing route evidence is disclosed and never rendered as a verified commute.
- Unsupported or unavailable inventory dimensions remain unknown, not false or satisfied.
- A failed model/search turn does not create a recommendation snapshot or overwrite the previous accepted state.

## Out of scope

- Automatic application of relaxations.
- Model-authored listing facts or scores.
- M09 administrator evaluation/budget dashboards.
- M10 rollout and cross-model quality evaluation.
