# SPEC106 evidence — 2026-11-27

Scope: decision-led rental consultation, shared feature valuation, diverse
alternatives and active task-v2 delivery. This is not whole-product sign-off.
Database schema remains 20261110_0055. No external communications were sent.

## Deterministic checks

- `decision106-final-v2`: 1,607 passed across 63 relevant test modules, including
  isolated PostgreSQL lifecycle, goal continuation, restriction/refinement,
  correction, feedback, evidence, portfolio and 180 seeded randomized ranking
  cases. Random cases are invariants, not 180 independent live conversations.
- `decision106-delivery-final`: 160 passed after the final travel-rendering fix,
  covering automatic delivery, canonical replay, ordinary travel validation,
  active-v2 delivery, candidate pool and correction/continuation.
- Frontend Node tests: 173 passed. Ranking contract accepts advisor-ranking-v6.
- Ruff and git whitespace checks passed. OneMap credential scan found no supplied
  token in changed source, tests or documentation.
- Active-v2 integration now observes the real shared portfolio selector in both
  JSON and native transports, checks user count, pause boundaries and cold replay.
- Earlier failures were retained: expanded prompt input allowance (4), incomplete
  route identity fixtures (5), route-hold preview integration (2), and the old
  coarse-locality priority assertion (1). Fixtures now supply destination identity;
  production route proof is not weakened. No quotas were increased.

## Actual provider/catalog scenarios

Private, owner-scoped evidence is in
`~/.local/share/super-sg-acceptance-106`; no credentials or private traces are
committed. Test tasks are labelled `[Codex Simulation]`.

- Expired OneMap token caused an actual authentication failure. User replacement
  was saved only in private backend environment files; live lookup/routes work.
- Initial rich brief triggered pets, smoking and visitors questions consecutively
  because nearby hints preferred restricted leads over compatible candidates.
  This failed journey remains in `researched-tenant-v2`.
- A later wording variation inferred an optional student profile and exhausted
  correction budget; `researched-tenant-final` retains the failure. Prompt now
  explicitly omits inferred roles. General semantic-proof limitations remain.
- `researched-tenant-final-v2` exposed a derived numeric journey delta without an
  exact route reference. The final validator correctly withheld delivery. Fixed
  renderer uses a qualitative comparison next to separately attributed durations;
  ordinary travel validation is included in the portfolio regression.
- Final code, `researched-tenant-final-v3`, first turn: 19.95 seconds, no agent
  errors, two sourced options. S$980 room has window evidence; S$850 alternative
  saves S$130 and has a shorter same-scenario reference journey (20 vs 22 minutes).
  An advertisement's conflicting AC statements remain visible. A nearer lead with
  unqualified monthly price is disclosed as pending, not recommended as suitable.
- Same task follow-up, no bathroom need and price priority: 19.75 seconds, no agent
  errors; S$850 moved ahead of S$980. Original S$1,300 soft target and 30-minute hard
  reference-commute condition remain unchanged. Both turns' stored reply and state
  equal the API output. These are actual provider calls against local inventory,
  not proof of current vacancy or doorstep travel time.

## Limits

This inventory did not provide an evidenced S$1,500 upgrade in the final live
scenario. Premium tradeoffs and hard-cap preservation are covered by controlled
randomized/portfolio tests, not claimed as a live S$1,500 success. Neighbourhood
convenience has no new ranking integration. Source gaps, long caveats, area-only
search and broader semantic-proof coverage remain in REVIEW.md. Build/deployment
receipts are stored separately with exact source SHA after commit.
