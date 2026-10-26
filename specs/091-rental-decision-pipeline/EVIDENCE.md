# SPEC091 implementation and qualification

## Scope and implementation

Rental only. Reuses current screening, advertised offers, ranker, provider and
workflow budgets; no new dependency, migration, model, permission or quota.
Independent travel and secondhand modules are unchanged.

One source-bound decision contract now links normalized advertised amounts,
party/period offers and source restriction spans. Raw recorded amounts remain
visible without being promoted to verified household monthly totals. Automatic
route admission and the full-retrieved-pool shortlist share this contract.
Known hard cooking/occupant conflicts do not spend automatic route work.

Bounded exploration exposes source IDs before measurement, advances only with
original remaining budgets and an answer reserve, records stop reasons and
preserves earlier useful tradeoffs. New-options discovery retains hard-state /
catalog / epoch-fenced coverage across soft edits. Preference omissions are
review diagnostics, not a forced winner or a reason to abort a useful answer.

Explicit pause/resume is separate from housing facts. Paused old-ad consultation
may inspect owned historical source IDs without new discovery or routes. Literal
actual-occupant corrections do not inherit the poster's gender. Public response
contracts are validated before completion is persisted; decision diagnostics
remain internal workflow events. Model views compact duplicates, not evidence.

## Retained failures and demonstrated corrections

All first submissions are private in evidence110; original Audit109 is retained.
No failed cohort is replaced by a retry-selected answer.

- Development eight-turn and three-turn probes exposed missing near tradeoffs.
- An independent ten-turn cohort failed response serialization: an internal
  decision summary was added to the closed public trace. Removed that expansion
  and added pre-persistence validation; those failed records remain intact.
- The next ten-turn cohort exposed an overstrict preference gate. A nearer
  unknown-price lead cannot prove dominance; changed this to a review diagnostic.
- The next ten-turn qualification was format-valid but failed resume / source
  consultation goals. Added typed resume evidence and bounded paused reads,
  with actual PostgreSQL controller, negative-control and replay tests.
- The first full post-contract suite exposed a real token-budget regression
  (40,393 estimated tokens against 40,000). Deduplicated model-only views while
  preserving raw observations; no quota increase. The final complete suite
  below includes that regression, not just an isolated passing rerun.
- Test-fixture mistakes (a wrong answer citation key and a missing negative
  control scope) are retained separately from real-model failures.

## Local gates (runtime source 947f6c9)

- Ruff: `python -m ruff check .` from apps/api, including migrations: pass.
- Complete backend excluding separately isolated Contacts PG: **1,966 passed**.
- Contacts-specific suite: **21 passed** (20 unit cases also occur in backend;
  one separately isolated PostgreSQL case; do not add the counts as disjoint).
- Web: **166 passed**, ESLint and production build passed; Web source unchanged.
- Framework validate, test and qualify passed; framework source unchanged.
- All **915** projected entries equal a direct source parse, **915 hot hits /
  0 misses**. Ten read-only pages cover **914 published** records. Original
  listings, observations and media in main and the UAT copy remain equal.

## Final independent and delivery gates

The fresh ten-turn rental cohort was frozen before submission under
`evidence110/acceptance-control`: **10/10** returned valid answers with **zero
correction rounds**. Paused edits and factual/hypothetical questions did not
search. Explicit resume actually searched. The more-options turn exposed ten
genuinely new detailed/shortlisted IDs and measured four current candidates;
both displayed IDs were measured. Paused source consultation read two owned
ads, distinguished recorded amounts from missing party/period evidence and
did not discover or measure new homes. Actual occupant correction preserved
budget/school; the double-room turn did not reuse a single-person total.

All twelve selected item occurrences across six recommendation turns correspond
to their current measured IDs. Known-conflict automatic route attempts: zero.
All ten exact-message replays preserved replies and task/history/tool/event rows.
Old-row hashes remained unchanged in the full-inventory copy. The complete
read-only source/ranking cursor replay is retained beside the offer ledger.

Final-head four CI, guarded merge receipt and formal3300/browser acceptance are
separate delivery evidence; pending until their terminal receipts are captured.

No global optimality, vacancy, doorstep travel guarantee or production latency
SLA is established by this bounded qualification. Missing price/party/period or
access-leg evidence remains explicitly pending rather than a confirmed match.
