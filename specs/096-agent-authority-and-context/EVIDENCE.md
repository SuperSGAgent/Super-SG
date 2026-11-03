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

## Subsequent candidate and failed fresh Q acceptance

Candidate `33aa539` passed the complete backend regression: **8,935 tests**,
739.20 seconds; all four protected CI checks passed in run `41559126558`.
The immutable exact-match catalog index reduced the measured inventory regression
from 49.035 to 5.464 seconds with equivalent parser outputs on all 921 listings.
Post-observation factual authorship now survives mixed housing/factual goals.

Real browser cohorts F/M/N/O/P produced 41 HTTP responses with owned persistence
and cold-read checks. These are finite known scenarios, not proof of universal
business completion. Some housing facts remain explicitly unresolved; N also
exposed an unbound explanation goal appended to an otherwise useful answer.

Fresh Q was frozen before execution, but is not independently authored blind
evidence. It **failed**: Q1 retained an unresolved profile evidence clause and
exhausted context admission; its next source-only request retried despite no
owned displayed ads. Q2 failed with `RentalNeedArgumentError`/HTTP 500, without a
stored model proposal. Q3 proposed a place lookup but executed only a preference
save. Its follow-up correctly admitted the absence of tool evidence. The first
submission records remain unchanged; future Q reruns are known regressions.

The next candidate contains typed containment for compound context/need errors,
field diagnostics in correction packets, a bounded exact factual-place read
effect shared by compiler and execution gate, and immediate source-gap handling
when no owned listing exists. The Q2 regression is a synthetic reproduction of
the identified exception family, **not a recovered original provider output**.
The Q1 original visible proposals are retained as a fixture; selecting the
actual workplace evidence clause repairs only the profile through the ordinary
writer, without widening the profile grammar. Semantic revision is r12.

Targeted recovery/effect regressions pass (55 tests), and the separate transport,
checkpoint and presentation run passes (22 tests; overlapping counts are not
aggregated). Full regression and real-provider acceptance of this new candidate
are still required. All original rows in core12 were checked after D2 browser
testing: no changes or deletions among the baseline 140 tasks, 921 listings and
their original associated records. The PR remains a draft; no merge/deploy claim.

The first new full regression was deliberately interrupted (exit 2, 3,241
passed, one failed) after a separate negative probe found that a denied query
could be attached to an unrelated valid factual goal. Query arguments now retain
their own clause polarity as well as request provenance. The preserved C36
native failure was input admission at 40,033 versus the unchanged 40,000 bound;
shortening the new field's redundant schema prose restored admission without
changing its validators or budget. The C36 and scoped recovery/transport suite
then passed **63 tests**. An interrupted run is not a full pass.

The next complete run preserved exit 1: **8,955 passed, 3 failed**, 717.49
seconds. The route-resume failure was another input-admission regression, not
an incorrect route-hold reducer: the preceding source request exceeded 40,000,
and the later repair exceeded its remaining bound. Two original schema-cost
assertions also caught the added wire size. They were not weakened. Compact
standard shared-definition names save 522 bytes on V2 understanding, 500 on
legacy understanding and 34 on presentation, with exact inverse equality and
both old/new namespace collision guards. All three failures plus surrounding
transport, correction and factual-effect coverage pass: **72 tests**. Complete
regression and real-provider acceptance remain pending for this latest change.

Candidate 222fbfd completed full backend regression: **8,960 passed**, 738.07
seconds, and all four CI jobs passed. Separate contacts tests passed (7). Fresh
Codex-authored cohort R and known cohort Q then exposed remaining functional
failures despite HTTP 200/cold consistency: numeric examples lost their factual
component; compound save/pause and qualified resume failed binding; explicit
professional status with demographic modifiers repeatedly requested correction.
Q2 no longer returned HTTP 500, but its needs were not saved. Q3 executed its
place lookup but omitted the citation required for delivered status. These are
failed acceptance records; R is now used and must not be relabelled blind.
The post-browser core12 baseline check preserved every original row.

The next bounded slice reuses the answer-only review for an independently
rejected mixed factual component, freezes housing execution, and applies the
compact factual read view to that review. JSON/native/Responses HTTP tests cover
valid and invalid repairs, cold state, exact persisted replies, no tools, and
idempotent replay (19 tests including existing pure-factual cases). Compound
restrictive save/stop and current qualified resume share the original-scope
polarity checks. Professional nominal modifiers now admit country/ethnicity
suffixes while rejecting nested subject/assertion verbs; the original Q1 fixture
is preserved and now accepted on its actual evidence. Related profile/actor
coverage passes 144 tests; control/presentation/assessment coverage passes 234.
Counts overlap and are not aggregated. Semantic assessment revision is r13.
Full regression and new real-provider qualification remain pending for this slice.

Candidate f6025b0 completed **8,979 backend tests** in 744.92 seconds and the
seven isolated contacts tests. Its 1,297-file source manifest remained unchanged.
D4 captured 16 HTTP responses (Q 7, R 5, S 4), all unique owned runs with exact
cold-response equality. Business acceptance still failed. R2 now delivered the
independent factual explanation through a bounded third model call, but review
status incorrectly followed the pending housing sibling. S1 exposed exclusive
singular residence rejection and the nominal character 别 being treated as a
prohibition in 区别. Q2's legacy save flag again made a visitor-field error atomic;
Q3 cited a preference receipt instead of its actual place observation. Q1's
“不必计算通勤” was not recognized as a route hold, performed unwanted route work,
and its factual review timed out. All failures are preserved, including original
S/Q2 proposals in the new regression fixture. S is now a known cohort.

The next slice gives V2 control one owner in the live schema and decoder while
retaining historical compatibility readers, adds explicit place-handle/type
context, and records factual-review outcome independently of housing completion.
Current evidence parsing retains complete predicate/actor/modality scope for
exclusive residence and closed negative lists; route negative necessity is a
restriction. Disclosed-source modifiers remain bounded to existing owned IDs.
A smaller schema exposed a previously budget-blocked source read: its SQL helper
was incorrectly counted as catalog discovery by a test spy. Captured workflow
shows only listings.detail; the test now distinguishes exact-ID revalidation,
asserts the actual authorized tool and verifies the selected original price.
No execution guard was relaxed. Related suites pass 297 and 124 tests (overlap;
not aggregated), including JSON/native/Responses place-source mapping and wrong
receipt counterexamples. Full and real-provider qualification remain pending.

Candidate 5a20cd6 passed **9,018 backend tests** in 747.39 seconds and seven
isolated contacts tests; its 1,299-file source manifest remained unchanged.
D5 captured Q 7, S 4 and T 5 responses with owned-run and cold-response equality,
and original core12 preservation. Business acceptance failed: Q3 executed a
listing search despite an explicit turn-only prohibition, Q1 factual review
timed out, and Q2/T1 hypothetical arithmetic was rejected. Actual budgets remained
unchanged. S now delivered saving, resumption and independent explanation; place
source citations were corrected. T is now a known Codex-authored cohort.

The next slice moves current-turn discovery restrictions into the shared effect
policy without persisting a global pause, and supplies the existing arithmetic
contract before generation. A proposed freshness optimization was rejected by
regression tests because a promise could be mistaken for an answer; it was
withdrawn without weakening delivery assertions. The original D5 Q3 proposal
is preserved as a fixture. Full and real-provider qualification remain pending.

Full v10 was deliberately interrupted after 2,985 passes and one failure:
legacy A08 expected an explicitly turn-limited prohibition to persist as global
pause. SPEC096 now documents the lifetime change; its original input and all
zero-model, zero-tool and replay assertions remain, with an explicit temporary
hold assertion. This interrupted run is not a passing full regression.

## Verified candidate cd415f6 (D6)

Full v11 passed **9,037 tests** in 762.94 seconds (actual process exit 0;
765.049 seconds elapsed). Log SHA256:
`1130d30c861ed552b775c22a703661efd2883ed54045ca3349234ed655cf52f7`.
All 1,302 frozen source files remained unchanged throughout regression and
browser execution. The separate seven contacts tests passed and their database
was removed. API Ruff and git diff checks passed. The immutable 255-file Web
runtime and raw-parser fingerprint remained unchanged; no new derived writes.

Known Q/R/S/T browser regressions produced **21 HTTP 200 responses**, each with
a unique owned run and exact cold-response equality. Tool-event sequences were
audited: no forbidden searches or routes; resumed searches used the actual
2400/1700/2100/2000/1800 budgets. Hypothetical 800 and 900 calculations delivered
1600 and 1800 respectively without modifying the saved 1900/1800 budgets.
Mixed independent cost and room-type explanations were delivered, and explicit
public-place queries cited actual lookup evidence without inventing employer
entrances. Original core12 rows, including 140 tasks and 921 listings, remained
unchanged. The shadow API was stopped after evidence capture; formal instances
were not deployed or changed.

**Limits:** 20 responses passed final-answer validation. R3 had no previous
advertisement source; the first proposal incorrectly represented the temporary
hold as durable pause and was rejected, then one correction terminated on the
missing source. It performed zero I/O and retained a pending source obligation,
but final_answer_valid was false and completion unknown. This is bounded failure
containment, not successful comparison. Q1 source followup provided bounded
original excerpts and a generic unknown-fee disclaimer, not exhaustive fee
extraction. Inventory gaps and existing budgets still leave some housing goals
partial. Do not claim overall product acceptance or independent blind evaluation.

Remote CI 41574861131 at the last check: frontend, framework and security passed;
backend still running. Superseded 41571942357 and 41574575990 were cancelled,
not passed. Draft PR 173 remains unmerged. These observations support the targeted
system repair, with the remaining product/CI limits explicitly open.
