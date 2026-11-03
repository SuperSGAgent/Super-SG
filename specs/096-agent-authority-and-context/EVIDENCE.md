# SPEC096 implementation evidence

Status: full backend regression passed on 4bdb3ad (8,918 tests); subsequent
catalog optimization has targeted verification only. Real-model/browser
acceptance remains open. Not merged or deployed to the formal service.

## Follow-up measurements

- The first fresh browser cohort completed 10 HTTP turns with valid final answers,
  matching persisted responses and owned traces, all within 40 seconds. This is
  **not** business acceptance: the mixed location-verification/comparison turn
  omitted its independent factual delivery and timed out in route execution.
- Its final-author reserve was 12 seconds even though the existing initial draft
  suppressed final authoring. The follow-up candidate shares presentation planning
  across reserve/admission, reauthors after new external observations, validates
  factual components separately and preserves canonical housing delivery.
  Real-provider qualification of this correction is still pending.
- Follow-up delivery/price/control/persistence regression: 237 passed. Additional
  context-view coverage and the full suite will run on the final frozen candidate.
  JSON, native and actual Responses transport fixtures verify a second author call,
  no repeated tools, persisted reply equality and replay. A bounded author timeout
  retains housing evidence while marking the factual goal incomplete.
- A full raw tool-history final-author input exceeded the unchanged 40,000-token
  admission bound in controlled regression (49,398 planned). The factual-only
  evidence view passes the same gate; it does not truncate ambiguous/failed place
  results or enlarge the turn budget. Original failure logs remain preserved.
- Protected CI for the preceding 4bdb3ad candidate passed all four jobs; this does
  not substitute for checks on the follow-up candidate.
- Original-data verification after the cohort preserved every baseline row across
  all 12 core tables, including 140 tasks and 921 listings.
- Identical whole-inventory locality regression under cProfile: total measured
  execution 49.035 → 5.464 seconds; `place_key` calls 21,421,812 → 18,019 and
  cumulative time 32.415 → 0.029 seconds. Both runs passed the same search/paging
  assertions. These are local profile measurements, not live provider latency.
- Catalog equivalence, station, registry and locality checks: 33 passed. Static
  indexes retain first-match precedence and normalize only the incoming query.
  The changed parser fingerprint requires derived-projection refresh before
  the next real-browser candidate; no original source data or schema changed.

## Replaced authority paths

- `rental_goal_policy.current_goal_occurrence` is shared by V2 live binding,
  canonical acceptance and retained-goal origin restoration. V1 historical
  semantics remain separate. Original quoted, denied and reported goals remain
  non-authorizing.
- `RentalEffectPolicy` is consumed by planner readiness, tool admission, completion,
  price-example validation and factual presentation review. Existing owner/source,
  readiness, writer, budget and replay checks remain necessary downstream.
- `current_resume_scope` is shared by live and cold control reconstruction. It
  preserves whole original scope and requires an explicit resume atom and exact
  model-proposed request conjuncts; it cannot invent or clip permission.
- `TaskPresentationV2` replaces the mutation-capable final response contract in
  both transports. A separate pre-effect guard rejects mutations even from an
  unexpected internal step. Evidence fields remain intact.
- Shared semantic assessment revision is r11. Old identities remain stale rather
  than being restamped under changed provenance semantics.

## Measurements and controlled verification

Private logs and actual exit receipts are under
`~/.local/share/super-sg-system-repair-20261101/codex-system-096-v1/`.
They are not committed because runtime evidence may include private task data.

| Check | Actual result |
| --- | --- |
| Factored final response schema | 10,372 → 3,466 UTF-8 bytes (6,906 fewer; about 67%) |
| Goal/policy composition unit tests | 251 passed |
| Lifecycle/policy regression | 268 passed |
| Presentation contract regression | 91 passed |
| Delivery/continuation consistency unit regression | 192 passed |
| Database continuation/answer-review integration | 43 passed |
| Mixed-goal HTTP, database, cold restore and replay | 8 passed; native and Responses transports |
| Contact storage in unique disposable database | 7 passed; database removed afterward |
| Web tests | 172 passed; no skipped/cancelled tests |
| Web lint | Exit 0 |
| Isolated configured Web production build | Exit 0; Node 24.22.1; Next webpack; 17 static pages |
| Backend Ruff and diff whitespace check | Passed |

Counts overlap and must not be added together. These controlled model fixtures are
not evidence that a real provider or a fresh acceptance journey passed. The schema
measurement concerns final presentation only; the understanding schema and turn
budgets were not enlarged or claimed smaller.

## Failures preserved during development

- The first goal-origin negative test exposed past self-reported speech. Its
  original failure log is retained; shared occurrence semantics now reject it.
- Initial full-control integration executed tools but cold loading remained paused.
  The duplicate cold control validator was replaced with the shared policy.
- The diagnostic full run was intentionally interrupted to fix two independently
  reproduced policy mismatches (numeric factual delivery and retained-goal origin).
  It ended with exit 2, 4,920 passed and one failed; it is **not a full-suite pass**.
  Its source snapshot remained unchanged during execution.
- The failed comparison-presentation test supplied a `SimpleNamespace` missing the
  required `reason` field. It now uses the existing `ComparisonDeliveryStatus`
  interface; product behavior was not weakened to tolerate an invalid test object.

Original C41 failures and fixture bytes remain preserved. Suspended discovery is
reported pending, independent communication is validated and delivered, and replay
does not repeat requirement writes, provider calls or searches.

## Full-suite contract alignment

The complete second run preserved exit 1 with **8,912 passed and 5 failed** in
797.99 seconds. Production source remained byte-identical during the run. The
five failures were investigated rather than reclassified as passes:

- The final-schema test still expected the old mutation-capable contract. It now
  checks `TaskPresentationV2`, dynamic grounding and unchanged V1 annotations.
- The contradictory resume test now expects rejection at the control boundary;
  the affirmative objective itself remains valid under SPEC096. Accepted pause
  and reducer state are still asserted unchanged.
- Paused browse delivery asserts the explicit pending receipt and
  `execution_suspended` ledger entry instead of requiring a former wording.
- The source-only no-new-search test now follows SPEC095's existing C29/current
  source-only turn-local rule; an additional explicit durable STOP counterexample
  remains mandatory.
- The route test used a provider stub that raised after an explicitly turn-only
  restriction had expired, contradicting its own later policy assertion. It now
  observes bounded synthetic attempts only after expiry; initial, source-only and
  durable-hold turns still assert zero route calls.

All five affected test modules pass: **58 tests**. No production code was changed
for this alignment. A third complete regression is required and remains pending
at this evidence snapshot; real-provider acceptance is still separate.
