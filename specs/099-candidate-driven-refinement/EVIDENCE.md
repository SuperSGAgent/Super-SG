# SPEC099 verification

## Implemented scope

Candidate-driven refinement of cooking, owner co-residence, private bathrooms,
and included utilities. Questions rank actual read, current independent ad
families by distinguishing candidate pairs. Unverified source conditions can
justify a verification-priority question without becoming confirmed facts.
Answers persist through the existing preference writer and resume the owned
pending comparison. No fixed question count, schema migration, new dependency,
frontend change, or architecture replacement.

Fixed an evidence-selection defect: an earlier index receipt previously masked
later full-detail receipts. Also prevent generic provisional card rendering from
replacing the delivered refinement question and breaking answer continuity.

## Automated verification

- Full relevant suite: 737 passed (66.63 seconds), exit 0.
- Includes JSON/native HTTP multi-turn 4 -> 2 -> 1 selection, successive distinct
  questions, persisted answers, replay, pause and damaged-question controls,
  source conflicts, duplicates, unknowns, declined/already-asked preferences,
  and stale/index-vs-detail receipt checks.
- Ruff across backend source/tests and git diff --check passed.
- Existing Starlette/httpx test-client deprecation warning remains.
- No frontend changes; existing built frontend is reused for backend deployment.

Local reproducible runner evidence:
`~/.local/share/super-sg-system-repair-20261101/codex-system-096-v1/refinement-099-v13.terminal.json`
and matching log (SHA256
`b2aba6cf9cd5e6fb248e4f51c491837b591691658394eee4a93016e956e72558`).

## Real-model acceptance and limits

Candidate 6 used two real model turns and the actual local inventory in a
separate acceptance task. It asked about cooking using current source claims,
saved the answer as a hard preference, and resumed the original comparison.
Eligible count changed from 2 to 1; no route call ran while waiting for the
question's answer. Database-restored replies and preferences matched responses.
The user's original task was not modified by this acceptance journey.

Evidence and independent business assertions are local/private under
`~/.local/share/super-sg-refinement-20261105/candidate-6/`.
Earlier candidates are retained as failed experiments, not passing acceptance.

Full rental/commute acceptance is NOT passed: the configured OneMap token
expired at 2026-11-04T23:54:35Z and the actual route request was rejected.
The reply accurately marked the result as provisional, and the original
comparison remained partial. A valid provider token is required to verify
commutes. Current advertising data still contains unknown room applicability
and availability; these are not silently converted to positive matches.
