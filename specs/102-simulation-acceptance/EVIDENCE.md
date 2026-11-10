# SPEC102 acceptance evidence — 2026-11-10

The three original simulation failures were reproduced and fixed through the
existing assessment, feedback writer and owned-goal continuation paths.

- Real SMU scenario: 10 turns. Budget, occupancy, commute mode, 30-minute limit
  and cooking were clarified before a provisional source comparison. Chat rejection
  of the S$980 small room persisted with its exact reason; subsequent executed
  searches excluded that listing while preserving all requirements. Refusing gender
  disclosure resumed discovery and did not repeat the question. Further actual
  source restrictions led to smoking, then visitor clarification.
- Real family scenario: 2 turns. The commercial stall and four-person-room bedspace
  no longer entered personal results despite their erroneous whole-unit labels.
  Three occupants, whole unit, two bedrooms, S$1800 hard maximum and 30-minute
  commute were retained. Explicitly dropping furniture changed only that soft need.
- Real feedback controls: 3 turns plus API operations. Reject/read/replay/rematch/
  restore passed. The model explained the stored photo-related rejection without
  turning it into an area prohibition or changing needs. Explicit pause persisted.
- Every recorded chat response was independently checked against its persisted
  cold reply and preference state. All final scenario responses HTTP 200.

Read-only business assertions and redacted result:
`/Users/rookie/.local/share/super-sg-acceptance-102/evaluate.py`
`/Users/rookie/.local/share/super-sg-acceptance-102/results.json`

Synthetic regression: 1,051 passed in 84.41 seconds (`simulation102-regression-v4`).
Final targeted delta: 96 passed in 16.82 seconds (`simulation102-final-delta-v2`).
API source/tests Ruff and git diff whitespace checks passed. No frontend or schema
change; existing web build and migration 20261110_0055 remain applicable.
Test logs/argv/exit/hash under:
`/Users/rookie/.local/share/super-sg-system-repair-20261101/codex-system-096-v1`.

These are incremental actual-provider replays, not one frozen initial build:
retained failed family-v1/v2, smu-v1 and feedback-v2 evidence exposed household
apposition binding, private parser field loss, displayed-reference mismatch and
model-input budget issues. They were not overwritten or counted as passes.
Final accepted scenarios are family-v3, smu-v2 and feedback-v3.

Limits: the tested family inventory did not yield a source-verified complete match.
Some SMU source facts/door-to-door routes remain unverified; provisional examples
are not certified suitable homes. Route references are actual OneMap measurements,
not live vacancy, agreed rental terms or complete door-to-door guarantees. No claim
that this inventory is the entire market. No original user task, acquisition job,
account memory or external contact was changed by the simulations.
