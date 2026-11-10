# SPEC101 validation — 2026-11-10

Implementation on codex/rental-followup-task-completion, extending cb01d9f.

- Relevant API/domain/PostgreSQL regression suite: **923 passed** (78.68s).
  External runner evidence: `~/.local/share/super-sg-system-repair-20261101/codex-system-096-v1/feedback-101-v6.terminal.json`.
- API/test/migration Ruff and git diff whitespace checks pass. Web ESLint,
  TypeScript and production build pass; serving build uses the preserved public
  runtime configuration with API 8300, not the development .env.local port8000.
- Migration 20261110_0055 extends the existing feedback audit constraint; no
  new infrastructure, source data rewrites, acquisition or external communication.

## Actual model and inventory, separately from fixtures

Evidence directory: `~/.local/share/super-sg-feedback-20261110/` (private transcripts).
Original user tasks were not edited; isolated `[Codex SPEC101]` tasks were used.

`candidate-2`: actual SMU opening, budget1400, single occupant, public transport,
30-minute limit, then normal cooking. Six HTTP turns and cold persisted replies
agree. Questions progress budget → occupants → mode → time → cooking. The cooking
answer now continues search/route work instead of ending after saving the need.
This is NOT full recommendation acceptance: OneMap returned an authentication
failure, so the final response explicitly withheld suitable-home/commute claims.
No provider minutes or successful matching were fabricated.

`feedback-live`: current advertisement browsing, explicit like with reason,
idempotent replay, independent read, actual-model explanation of that historical
reason, then unlike. The model correctly explained liking this advertisement's
photos without generalizing the preference or modifying saved needs. All HTTP
assertions passed. This validates task feedback, not physical property suitability.

Earlier failed runs remain available: v1 contained old-policy expectations;
v2 exposed model input budget exhaustion and was interrupted after diagnosis;
v4 found nullable legacy evaluation handling. The first real six-turn run exposed
missing continuation after a source restriction answer. These issues were fixed
and regression-tested, including JSON/native transport, cold replay and pause.

## Boundaries

Feedback controls provide explicit, reversible listing identity. Free-form
ambiguous rejection is not silently converted into a listing write; reasons are
historical user context, never current-message preference-write authority.
Task learning does not train model weights or write cross-task memory.
Sensitive eligibility answers without a canonical preference target still use
the existing separate eligibility mechanism; this change adds cold continuation
for cooking, co-residence, pets, occupants and visitors.
Real full commute acceptance requires working provider authentication. Current
inventory/source gaps remain gaps, not negative facts or automatic relaxations.
