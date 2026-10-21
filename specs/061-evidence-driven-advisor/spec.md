# SPEC-061 — Evidence-driven consultation context and bounded strategy

Authority: Rookie approved sequential implementation and complete testing per step
on 2026-10-22 (message4203). Implements the next bounded planner/context corrections
from SPEC052; does not claim complete human-equivalent intelligence.

## Stage 1: baseline, before edits

Reuse the existing FastAPI/AgentRuntime/PostgreSQL evaluation path, no new agent
framework or paid platform. Six public Q&A sources yield seven authored turn
checkpoints; source answers are not gold and later replies are withheld from early
checkpoints. Use an isolated complete-inventory copy with no workers and a separate
test issuer/key. Preserve original source package and live application database.
Measure actual response, extraction/repair diagnostics, final persisted state and
workflow events separately. No claim of seven independent original transactions.

Observed baseline: all seven requests returned200 using qwen-plus, but multiple
semantic failures survived transport success: invented household count, fees
question converted into a required feature, lost budget range, dropped detail-rich
turn after unknown wire field, and duplicate area operations. Existing candidate
planner, screening, raw turns and fallback already exist; improve rather than replace.

## Stage 2: contextual fidelity, then full tests

- Preserve read-only user context, the current concern and unprojected detail in
  bounded model context. Raw quoted requirements are user reports, not verified
  listing facts. Do not silently map three bathrooms to private-bathroom-required.
- A question about a property's policy/cost is not consent to impose a hard
  preference. Reject that inference in the authoritative validator and fallback.
- Numeric household claims need actual count evidence, not merely any quoted text.
- Reject malformed individual compact operations without discarding independently
  valid operations or allowing unknown fields into canonical state. Diagnostics
  remain static; no provider raw text/credentials in logs.
- Keep uncertainty in unsupported/range/alternative semantics visible. Do not
  invent a strict upper budget or flatten preferred and alternative locations.
- Canonical schema/SQL remain unchanged unless inspection demonstrates a migration
  is required. Raw turn retention does not imply those requirements are screened.

## Stage 3: bounded strategic agency, then full tests

Allow model choice among server-permitted useful questions and grounded evidence
explanations, including answering a user's cost/noise/pet-verification concern
before demanding unrelated slots. Preserve deterministic candidate-aware fallback.
Model choice must actually affect the selected strategy; agreeing with the old
deterministic action is not the acceptance criterion. One question per turn.

Existing owned inventory search is the only synchronous tool in this scope;
search-to-observation-to-decision remains bounded by release calls, tool budget,
deadline, task revision, permission and lease. Do not add autonomous scraping,
contact, viewing, payment, new route calls or arbitrary model tools. Model-generated
prose cannot invent candidate facts or authorize any action. No default-model,
membership-scope or model-call-budget expansion merely to pass evaluations.

## Acceptance and delivery

After every stage: complete backend suite with repository disposable-DB guards,
separate guarded contact PG suite, Web tests, Ruff, lint and production build.
Final: same live scenarios plus separately authored debug variants, persistence/replay/
ownership/budget/fallback tests, actual browser desktop/mobile and network/errors,
exact-final-head four CI checks, protected merge and correct main serving checkout.
All live outcomes and remaining unsupported requirements reported honestly.
No original database migration/reset, no fabricated evaluator or quality flags,
no training on the public material and no claimed broad intelligence improvement
from this tiny development set.
