# SPEC-001 Framework Retrospective

## Status

Retrospective Human Review decision: **APPROVE WITH CHANGES**

Lean Framework V0.2 design status: **HUMAN REVIEW REQUIRED**

Framework implementation is not yet authorized. SPEC-002 remains blocked pending approval and implementation of the Lean Framework V0.2 design.

This retrospective analyzes the complete SPEC-001 lifecycle from Product Contract drafting through PR #2 merge. It proposes Framework changes only; it does not authorize or implement any change.

## Evidence Reviewed

- `specs/001-listing-core/spec.md`
- `specs/001-listing-core/plan.md`
- `.ai/features/SPEC-001/tasks.yaml`
- `.ai/artifacts/architecture/ARCH-001-review.json`
- `.ai/artifacts/qa/QA-001-report.json`
- `.ai/artifacts/reviews/REVIEW-001-review.json`
- `.ai/state/SPEC-001/pipeline.json`
- `.ai/logs/SPEC-001/*.json`
- SPEC-001 implementation, migration, tests, ADR, and CI workflow
- Git history for SPEC-001 and Framework fixes
- GitHub PRs #2 through #12 and GitHub Actions run `32558850182`
- PR #2 merge commit `d9c01e10a886fb2408d30fc5b4fa0c70149d841f`

## Executive Assessment

SPEC-001 ultimately produced a coherent domain and persistence foundation with real PostgreSQL integration coverage, independent QA and review, successful required CI, Human approval, and a protected PR merge. The product outcome is credible.

The delivery path was much more expensive and fragile than it should have been. Nine Framework PRs (#4 through #12) were merged while the first production SPEC was already running. Several provider calls were consumed by runner, adapter, parser, environment, and state-machine defects rather than by useful product work. The Framework correctly stopped rather than fabricating success, but it relied on repeated Human intervention to repair its own execution path.

The most important conclusion is that the safety philosophy was sound, while execution maturity and audit durability were insufficient. The next SPEC should not begin until the P0 Framework findings are reviewed and explicitly dispositioned.

## Lifecycle Metrics

- Product PRs: 1 (`#2`)
- Framework hardening/live-execution PRs associated with the lifecycle: 10 (`#3` through `#12`)
- Framework PRs merged after live execution preparation began: 9 (`#4` through `#12`)
- Final backend result: 25 passed, 0 skipped
- PostgreSQL history/integration tests: 7 passed
- Final required GitHub checks: framework, backend, frontend, security all passed
- Codex calls recorded by pipeline state: 5
- Qwen calls recorded by pipeline state: 6
- Grok independent-review calls recorded by pipeline state: 2
- Known Grok calls across architecture and independent review: 7
- Major rework loops: 5

### Major Rework Loop Definition

A major rework loop is a failure or review result that stopped the intended lifecycle, required a new Framework or product commit/PR, and then required the pipeline to resume or revalidate.

1. **Runner enablement loop** — live execution did not exist; PR #4 implemented it.
2. **Implementation execution loop** — Codex sandbox and runner test-environment defects required PRs #5 and #6 before BE-001 could integrate.
3. **Qwen transport/parser loop** — transcript truncation and fenced JSON handling required PRs #7 and #8.
4. **QA repair/state-machine loop** — real PostgreSQL test gaps plus provider-budget and resume defects required product repair and PRs #9, #10, and #11.
5. **Human-review contract loop** — late contract restoration changed schema/tests, an Architect re-review drifted from the frozen contract, Qwen rejected the drift, and the contract had to be restored and revalidated.

## Defect Detection Map

| Defect | First detected by | Effect |
|---|---|---|
| Live runner was disabled | Formal run preflight | Pipeline could not start |
| Codex worktree was read-only | Runner after first Codex call | No implementation changes produced |
| Runner test environment differed from CI | Runner backend validation | Valid Codex draft was discarded |
| Qwen JSON mode returned oversized transcript | Runner strict output parser | Final QA JSON was truncated |
| Qwen returned fenced JSON | Runner strict output parser | Semantically useful review was rejected |
| Core PostgreSQL history tests were missing | Qwen formal QA | QA returned `REQUEST_CHANGES` |
| First PostgreSQL repair draft failed Ruff | Runner validation | Repair was rolled back |
| Provider budget incremented before accepted call | Provider-budget gate | Counters overstated attempted execution |
| Pending repair resumed in the wrong task order | Provider-budget gate | Incorrect Qwen path was blocked |
| QA resume used an illegal state transition | State machine | Verification could not proceed |
| Original contract lacked/restored invariants and scenarios | Human Review | Contract, schema, tests, and reviews were reopened |
| Architect re-review changed unrelated frozen semantics | Qwen revalidation | False implementation mismatch and extra QA call |
| GitHub checks were queried before registration | Finalization gate | Pipeline temporarily reported `BLOCKED_CI` despite later success |
| Final Human approval was not a native GitHub approval | Retrospective audit | Approval evidence is weaker than merge/CI evidence |
| Provider logs overwrite same task-attempt path across reruns | Retrospective audit | Earlier Grok/Qwen evidence is not fully reconstructable |

## Provider Call Analysis

### Qwen — 6 Calls

1. **Transport attempt:** CLI JSON mode returned the full tool transcript; output was truncated before the final QA object.
2. **Parser attempt:** text output contained a valid fenced JSON object; the then-current parser rejected the wrapper.
3. **Formal QA:** produced a valid `REQUEST_CHANGES` report for missing real PostgreSQL integration tests.
4. **Repair verification:** produced `PASS` after the successful PostgreSQL acceptance repair.
5. **Human-review revalidation:** correctly produced `REQUEST_CHANGES` because the newly generated Architect artifact had drifted from the previously frozen contract.
6. **Final contract verification:** produced `PASS` after the frozen contract was restored and aligned with Human Review changes.

Useful semantic reviews: calls 3, 4, 5, and 6. Calls 1 and 2 were avoidable Framework integration costs. Call 5 was useful in detecting a real artifact inconsistency, although that inconsistency was created by an avoidable architecture-review process defect.

### Grok — 7 Known Calls

1. Architect request, non-streaming transport failure.
2. Architect retry, same transport failure.
3. Architect review after streaming/structured-output fixes, `APPROVE`.
4. Architect re-review after the Product Contract was completed, `APPROVE`.
5. Initial independent implementation review, `APPROVE`.
6. Architect re-review after Human Review changes; result was syntactically approved but introduced unrelated frozen-contract drift.
7. Final independent implementation review after contract restoration, `APPROVE`.

Only the two independent review calls are represented in the final pipeline `provider_calls.grok = 2`. Architect calls occurred outside the durable pipeline counter. The single final `REVIEW-001-attempt-0.json` path also does not preserve both independent-review executions. This prevents a complete audit from state/logs alone.

## Findings

### KEEP-01 — Explicit Product Invariants and Acceptance Scenarios

**Classification:** KEEP

INV-001 through INV-012 and Scenarios A through J made domain semantics reviewable and testable. Unknown-value semantics, entity separation, append-oriented observations, source-scoped external identifiers, and deterministic ordering materially improved correctness.

### KEEP-02 — Property, Unit, Listing, Source, and Observation Separation

**Classification:** KEEP

The five-entity boundary is the central domain success. It preserves real-world identity independently from advertisements and history.

### KEEP-03 — Alembic Ownership ADR

**Classification:** KEEP

The ADR clearly assigns SQLAlchemy as ORM, Alembic as the application-schema migration authority, and Supabase Local as runtime. Prohibiting dual ownership avoids divergent DDL histories.

### KEEP-04 — Fail-Closed Scope and State Gates

**Classification:** KEEP

The runner repeatedly stopped on missing changes, invalid output, failed lint/tests, exhausted budgets, illegal transitions, and missing CI rather than inventing a PASS. This behavior protected main and prevented unreviewed integration.

### KEEP-05 — Isolated Worktrees and Runner-Owned Integration

**Classification:** KEEP

Provider work was isolated, scope-checked, validated, committed by the runner, and integrated only after gates passed. Failed worktrees were cleaned without contaminating the feature branch.

### KEEP-06 — Real PostgreSQL Required CI

**Classification:** KEEP

The final backend CI used PostgreSQL and reported 25 passed / 0 skipped. Core migration/history tests fail when PostgreSQL is unavailable instead of silently skipping.

### KEEP-07 — Independent QA and Architecture Review Roles

**Classification:** KEEP

Qwen detected real missing integration coverage and later detected Architect artifact drift. Grok independently evaluated architecture and implementation. Separate providers reduced single-model confirmation bias.

### KEEP-08 — Human-Only Merge and Branch Protection

**Classification:** KEEP

The runner never merged PR #2. Required checks completed before the Human merge. The merged feature branch was safely cleaned locally and remotely afterward.

### KEEP-09 — Separate Framework Fix PRs

**Classification:** KEEP

Framework changes were separated from the product diff and merged through their own CI-reviewed PRs. This preserved reviewability of PR #2.

### CHANGE-01 — Contract Completeness Gate Before Architecture Freeze

**Classification:** CHANGE

- **Observed problem:** Append-oriented history, independent identity, cross-source external IDs, and unchanged recapture behavior were restored only during late Human Review.
- **Root cause:** Draft completeness was evaluated incrementally without a mandatory traceability check from Product Goal to invariants and acceptance scenarios before architecture freeze.
- **Proposed framework change:** Add a pre-architecture contract-lint gate requiring numbered invariants, numbered acceptance scenarios, identity boundaries, unknown/null behavior, history semantics, non-goals, and an explicit invariant-to-scenario matrix. Require Product Owner approval of that matrix before ARCH-001.
- **Expected benefit:** Reduces late schema/test changes and prevents architecture from freezing an incomplete contract.
- **Risk:** More up-front review time and potential over-specification for small features.
- **Priority:** P0

### CHANGE-02 — Certify the Live Runner Before Production SPEC Execution

**Classification:** CHANGE

- **Observed problem:** The first formal run discovered that live execution was disabled, followed by nine Framework PRs during the product lifecycle.
- **Root cause:** Framework readiness was based on unit/dry-run confidence rather than an end-to-end, provider-simulated release qualification covering worktrees, resume, repair, budgets, artifacts, CI registration, and Human gates.
- **Proposed framework change:** Introduce a versioned Framework release qualification suite and require a signed `FRAMEWORK_LIVE_READY` artifact before any production SPEC may move to READY. Include fault-injection tests for each resumable state.
- **Expected benefit:** Keeps Framework development out of product execution and makes provider budgets predictable.
- **Risk:** Higher cost to release Framework changes; simulated providers may still miss provider-specific behavior.
- **Priority:** P0

### CHANGE-03 — Durable, Append-Only Provider Call Ledger

**Classification:** CHANGE

- **Observed problem:** Pipeline state records Grok=2, while seven Grok calls are known across architecture and review. Repeated `REVIEW-001-attempt-0.json` executions overwrite the same log path. Architect calls are outside the central ledger.
- **Root cause:** Counters and log filenames are task-local, mutable, and split between commands; there is no globally unique call ID or append-only event journal.
- **Proposed framework change:** Record every provider request before dispatch in an append-only JSONL/event store with call UUID, role, task, attempt, purpose, prompt/artifact hashes, provider request ID, timestamps, billable/accepted outcome, and parent run ID. Never overwrite logs.
- **Expected benefit:** Exact cost accounting, complete replayable audit, and reliable incident analysis.
- **Risk:** Logs may contain sensitive prompts; retention, access control, and redaction are required.
- **Priority:** P0

### CHANGE-04 — Separate Billable Calls From Accepted Semantic Attempts

**Classification:** CHANGE

- **Observed problem:** Qwen calls consumed by transcript truncation and parser rejection exhausted the same budget used for meaningful QA.
- **Root cause:** A single counter represents provider dispatch, transport success, parse success, and accepted semantic review.
- **Proposed framework change:** Track `billable_calls`, `transport_failures`, `parse_failures`, and `accepted_reviews` separately. Keep a hard billable ceiling, but allow policy-controlled replay/reparse without a new provider call. Surface all counters to Human approval.
- **Expected benefit:** Maintains cost safety while preventing parser bugs from masquerading as exhausted QA capacity.
- **Risk:** More policy complexity; automatic retries can still increase spend if boundaries are unclear.
- **Priority:** P0

### CHANGE-05 — Preserve and Replay Raw Provider Responses

**Classification:** CHANGE

- **Observed problem:** A valid fenced Qwen response required another provider call after the parser was fixed.
- **Root cause:** The Framework treated parsing failure as terminal and lacked a supported reparse path using the original response.
- **Proposed framework change:** Persist raw response bytes separately from parsed artifacts and provide `devctl provider-reparse CALL_ID` that never invokes the provider. Validate provenance from raw response hash to accepted artifact.
- **Expected benefit:** Eliminates duplicate paid calls for parser-only fixes and improves forensic reproducibility.
- **Risk:** Raw response storage increases security and retention obligations.
- **Priority:** P1

### CHANGE-06 — Contract Semantic-Diff Gate for Architect Re-review

**Classification:** CHANGE

- **Observed problem:** A later Grok Architect review replaced unrelated frozen fields/enums and created false implementation mismatches.
- **Root cause:** Architect output was schema-valid but not semantically constrained to the approved delta; artifact replacement had no field-level freeze comparison.
- **Proposed framework change:** Hash the frozen contract, compute a semantic diff for every re-review, and reject changes outside explicitly Human-approved contract deltas. Require a `preserved_decisions` section and Human approval for any unrelated change.
- **Expected benefit:** Prevents silent contract drift and unnecessary implementation/QA churn.
- **Risk:** Semantic diffing is difficult for free-form text and may produce false positives.
- **Priority:** P0

### CHANGE-07 — Generate QA/Review Scope From the Current Contract

**Classification:** CHANGE

- **Observed problem:** Runner prompts originally named INV-001–010 and Scenarios A–H even after the contract expanded to INV-001–12 and A–J.
- **Root cause:** Acceptance ranges were hard-coded in prompt construction instead of derived from the approved SPEC.
- **Proposed framework change:** Parse invariant/scenario identifiers from the approved contract, fail on gaps/duplicates, and inject the resulting manifest into Qwen and Grok prompts and report schemas.
- **Expected benefit:** Prevents reviews from silently omitting newly approved requirements.
- **Risk:** Contract parser rules add format constraints to product documents.
- **Priority:** P0

### CHANGE-08 — Acceptance Traceability Matrix With Explicit Test Evidence

**Classification:** CHANGE

- **Observed problem:** Final Qwen PASS noted that Scenarios A, B, D, E, and F were structurally supported but not all had explicit end-to-end named tests.
- **Root cause:** QA assessed general schema behavior without requiring one evidence link per scenario and invariant.
- **Proposed framework change:** Require QA artifacts to map every invariant/scenario to one or more test node IDs, constraint names, or a justified manual review. Block PASS on unaccounted identifiers.
- **Expected benefit:** Makes coverage claims auditable and reduces reliance on inference.
- **Risk:** Encourages superficial one-test-per-requirement naming unless quality is also reviewed.
- **Priority:** P1

### CHANGE-09 — Environment Parity Preflight

**Classification:** CHANGE

- **Observed problem:** Codex produced a plausible implementation draft, but runner validation failed because required CI environment variables were not injected; the worktree was discarded.
- **Root cause:** Runner, provider worktree, and GitHub CI did not share a single test-environment definition.
- **Proposed framework change:** Define test environment once in a machine-readable contract and use it for local runner, provider instructions, and CI generation. Preflight database reachability and dependencies before spending a provider call.
- **Expected benefit:** Avoids paid implementation attempts that cannot pass the runner for environmental reasons.
- **Risk:** Local/CI platform differences cannot be eliminated completely.
- **Priority:** P0

### CHANGE-10 — State-Machine Resume and Idempotency Model

**Classification:** CHANGE

- **Observed problem:** Pending repair resumed Qwen before Codex; another resume attempted an illegal `PENDING -> RUNNING` transition; completed repairs risked repetition.
- **Root cause:** Resume behavior was encoded as imperative special cases rather than derived from a durable event/state model with idempotency keys.
- **Proposed framework change:** Define recovery transitions declaratively, add event-sourced idempotency keys for every task attempt, and model-test every state/interruption pair. A resume should calculate the next action without mutating counters until dispatch succeeds.
- **Expected benefit:** Reliable crash recovery and fewer Human-authored state repairs.
- **Risk:** State migration complexity for existing runs.
- **Priority:** P0

### CHANGE-11 — GitHub Check Registration Retry

**Classification:** CHANGE

- **Observed problem:** Finalization reported `BLOCKED_CI` because `gh pr checks` ran immediately after push, before GitHub registered checks; all checks later passed.
- **Root cause:** Absence of checks was treated as failure rather than a transient registration state.
- **Proposed framework change:** Add bounded polling with separate `WAITING_FOR_CI_REGISTRATION` status, then watch the exact head SHA/run ID. Fail only after a registration timeout or an explicit failed conclusion.
- **Expected benefit:** Removes false CI blockers while retaining fail-closed behavior.
- **Risk:** Genuine missing workflow triggers take longer to surface.
- **Priority:** P1

### CHANGE-12 — Repository-Backed Human Approval Evidence

**Classification:** CHANGE

- **Observed problem:** Final Human Approval and pipeline `DONE` were primarily recorded in gitignored local state; GitHub reviews shown for PR #2 were `COMMENTED`, not native `APPROVED` reviews.
- **Root cause:** Human approval was accepted from conversation and manually written to local state, with no repository/GitHub identity-bound approval event required by the Framework.
- **Proposed framework change:** Require either a GitHub `APPROVED` review from an allowed Human identity or a signed, non-secret approval attestation stored in GitHub/immutable release metadata. Derive `DONE` from that evidence plus merge SHA.
- **Expected benefit:** Durable, independently verifiable Human gate evidence.
- **Risk:** Bot/owner review restrictions and identity mapping may complicate single-owner repositories.
- **Priority:** P0

### CHANGE-13 — Make `DONE` a Verified Post-Merge Transition

**Classification:** CHANGE

- **Observed problem:** Pipeline state was moved to `DONE` before PR #2 merged, then manually amended with merge metadata afterward.
- **Root cause:** Human approval completion and feature completion were conflated; no formal post-merge finalizer owned the transition.
- **Proposed framework change:** Use distinct states: `HUMAN_APPROVED`, `MERGE_PENDING`, `MERGED`, `CLEANUP_PENDING`, `DONE`. Permit `DONE` only after verifying the PR merge commit is reachable from `origin/main`, required checks match the approved head, and cleanup policy is satisfied.
- **Expected benefit:** Pipeline status accurately represents repository reality.
- **Risk:** More states and recovery paths.
- **Priority:** P0

### CHANGE-14 — Explicit Draft-to-Ready Workflow

**Classification:** CHANGE

- **Observed problem:** PR #2 remained Draft through most of the lifecycle, and the transition to non-Draft/merge was not a first-class pipeline event with recorded criteria.
- **Root cause:** Framework gates modeled merge approval but did not own or audit GitHub Draft-to-Ready state.
- **Proposed framework change:** Add a Human-controlled `mark-ready` command that verifies Product/Architect/QA/Grok/CI evidence, records the head SHA, and changes only the PR readiness state. Merge remains Human-only.
- **Expected benefit:** Clear separation between “review package complete” and “approved to merge.”
- **Risk:** Additional ceremony for small changes.
- **Priority:** P1

### CHANGE-15 — Human Review Earlier and With a Standard Checklist

**Classification:** CHANGE

- **Observed problem:** The strongest Product Contract gaps were found after implementation, QA, Grok review, and CI had already passed.
- **Root cause:** Early Product approval focused on open questions, while the final Human Review used a broader completeness lens that was not represented as an earlier checklist.
- **Proposed framework change:** Introduce two explicit Human reviews: Contract Completeness Review before ARCH freeze and Merge Review after CI. Use the same invariant/scenario/identity/history/migration checklist at both stages.
- **Expected benefit:** Moves contract defects left and reduces expensive revalidation.
- **Risk:** Review fatigue and duplicated Human effort if checklists are not concise.
- **Priority:** P0

### CHANGE-16 — Automatic PR Metadata Synchronization

**Classification:** CHANGE

- **Observed problem:** PR #2 description remained stale (INV-001–10, A–H, no implementation, pipeline not started) until manual finalization.
- **Root cause:** PR description was manually maintained and not generated from state/artifact hashes.
- **Proposed framework change:** Generate a bounded status section in the PR body from authoritative artifacts after each integrated gate; preserve Human-authored text outside that section.
- **Expected benefit:** Reviewers see current scope, checks, and gate state without relying on chat history.
- **Risk:** Frequent PR body edits can create noise and API-rate usage.
- **Priority:** P1

### CHANGE-17 — Provider Output Size and Diagnostic Limits

**Classification:** CHANGE

- **Observed problem:** Codex logs contained very large stderr payloads, and Qwen transcript mode exceeded the output capture limit.
- **Root cause:** Adapters did not separate final answer, tool transcript, diagnostics, and bounded summaries.
- **Proposed framework change:** Stream to files, retain bounded console summaries, store final structured output separately, and record truncation metadata rather than silently cutting the only useful tail.
- **Expected benefit:** Better diagnostics without losing final artifacts or flooding state/tool output.
- **Risk:** Larger local storage and log-redaction requirements.
- **Priority:** P1

### CHANGE-18 — Version and Pin the Framework Per Pipeline Run

**Classification:** CHANGE

- **Observed problem:** Repeated Framework PR merges were pulled into the feature branch throughout execution, producing many merge commits and changing runner behavior mid-run.
- **Root cause:** The pipeline had no immutable Framework version boundary and depended on fixes landing in main during an active run.
- **Proposed framework change:** Record Framework commit/version at run start. Allow upgrades only through an explicit `pipeline-upgrade-framework` transition that runs migration checks against durable state and records old/new versions.
- **Expected benefit:** Reproducibility and clearer attribution of behavior changes.
- **Risk:** Emergency fixes require a controlled upgrade procedure rather than a simple merge.
- **Priority:** P1

### CHANGE-19 — Post-Merge Closure Command

**Classification:** CHANGE

- **Observed problem:** Main synchronization, merge-SHA verification, state amendment, local/remote feature deletion, and final status checks were performed manually across multiple instructions.
- **Root cause:** Framework did not provide a guarded post-merge close operation.
- **Proposed framework change:** Add `devctl close FEATURE --pr NUMBER` that verifies merge/check/head ancestry, records merge evidence, preserves declared temporary artifacts, safely removes merged branches, and transitions `CLEANUP_PENDING -> DONE`.
- **Expected benefit:** Consistent and auditable closure with fewer manual Git operations.
- **Risk:** Branch deletion is destructive and must remain explicit, target-validated, and Human-authorized.
- **Priority:** P1

### REMOVE-01 — Repository-Root Human Review Diff

**Classification:** REMOVE/SIMPLIFY

`SPEC-001-human-review.diff` duplicated GitHub's PR diff and remained as a persistent untracked file that prevented a literally clean working tree. Prefer a temporary directory outside the repository, a generated artifact under an ignored review-output directory, or the GitHub PR diff. Generate only when a Human explicitly needs an offline snapshot.

### REMOVE-02 — Unconditional Architect Re-review

**Classification:** REMOVE/SIMPLIFY

Do not rerun Architect solely because documentation wording changed. First compute contract materiality. For a material delta, constrain the review to that delta; for a non-material delta, retain the existing frozen artifact and record that no architecture re-review was required.

### REMOVE-03 — Duplicate Semantic Reviews Without Changed Inputs

**Classification:** REMOVE/SIMPLIFY

Cache reviews by hashes of SPEC, plan, frozen contract, implementation diff, tests, and reviewer prompt. If none changed and the prior artifact is valid, reuse it rather than spending another provider call. Never reuse after a relevant input hash changes.

### REMOVE-04 — Repeated Main-to-Feature Merge Noise

**Classification:** REMOVE/SIMPLIFY

Avoid merging main into the active feature after every Framework fix. Prefer a certified Framework before run; if an upgrade is unavoidable, batch compatible fixes and record one explicit framework-upgrade merge. Do not rewrite published history.

### REMOVE-05 — Stale Error Fields After Successful Recovery

**Classification:** REMOVE/SIMPLIFY

The pipeline retained an old GitHub-check race error after authoritative state advanced. Move historical errors into append-only events and keep `current_blocker` empty when recovered, rather than leaving stale error text beside a successful state.

## Unnecessary or Duplicated Work

- Two Qwen calls were spent on adapter/parser failures rather than semantic QA.
- Two initial Grok Architect calls failed because the adapter used a long non-streaming request.
- The Human-review Architect re-review introduced drift and caused one additional Qwen rejection and another final verification.
- Multiple Framework fixes were individually merged into main and then repeatedly merged into the feature branch.
- PR body/status updates and pipeline merge metadata were manually synchronized after the evidence already existed elsewhere.
- `SPEC-001-human-review.diff` duplicated the canonical GitHub diff.
- CI was locally revalidated and then GitHub CI was run repeatedly; some duplication is appropriate, but full frontend/security validation inside every resume was more expensive than targeted pre-provider validation plus final full CI.

## Recommended Priority Order

### P0 — Before SPEC-002

1. Contract completeness and traceability gate.
2. Framework live-release certification.
3. Append-only provider call ledger and accepted-vs-billable accounting.
4. Architect semantic-diff/freeze enforcement.
5. Dynamic invariant/scenario review manifest.
6. Shared runner/CI environment preflight.
7. Resume/idempotency state model.
8. Repository-backed Human approval evidence.
9. Post-merge-only `DONE` semantics.
10. Early Contract Completeness Human Review.

### P1 — Next Framework Hardening Cycle

1. Raw response replay/reparse.
2. Acceptance-to-test traceability matrix.
3. CI registration waiting state.
4. Explicit Draft-to-Ready command.
5. PR metadata synchronization.
6. Bounded provider output/log architecture.
7. Framework version pinning/upgrades.
8. Guarded post-merge closure command.

### P2 — Operational Polish

1. Standardize retrospective metrics and cost reporting.
2. Add dashboards for task durations, retries, provider-call acceptance rate, and rework causes.
3. Move optional offline review exports out of the repository root.

## Final Verdict

The SPEC-001 product result is acceptable and well tested. The Framework's fail-closed behavior should be retained. However, the lifecycle demonstrated that the live runner, provider audit trail, contract-freeze enforcement, Human approval evidence, and post-merge state model require P0 hardening before the same process is treated as a repeatable production pipeline.

## Human Review Decision and Disposition

### Decision

**APPROVE WITH CHANGES**

The Human reviewer accepts the retrospective analysis subject to the proposal modifications and scope decisions below. This decision approves planning the Framework changes; it does not authorize implementation.

### Proposed Framework Change IDs

| ID | Proposed change | Disposition | Source findings | Priority |
|---|---|---|---|---|
| FCHG-001 | Contract Freeze Gate | Accepted before SPEC-002 | CHANGE-01 + CHANGE-15 | P0 |
| FCHG-002 | Frozen-contract semantic diff enforcement | Accepted before SPEC-002 | CHANGE-06 | P0 |
| FCHG-003 | Dynamic QA/provider review scope from frozen contract | Accepted before SPEC-002 | CHANGE-07 | P0 |
| FCHG-004 | Runner/environment preflight and shared runner/CI environment contract | Accepted before SPEC-002 | CHANGE-09 | P0 |
| FCHG-005 | Resume/idempotency state refactor | Accepted before SPEC-002 | CHANGE-10 | P0 |
| FCHG-006 | Durable Human Approval evidence bound to approved HEAD | Accepted before SPEC-002 | CHANGE-12 | P0 |
| FCHG-007 | Verified SPEC completion and separate cleanup tracking | Accepted before SPEC-002 | CHANGE-13 + part of CHANGE-19 | P0 |
| FCHG-008 | Append-only Provider Call Ledger | Conditionally accepted before SPEC-002 if scoped reasonably | CHANGE-03 + selected parts of CHANGE-04 | P0, conditional |
| FCHG-009 | Remove repository-root review diff workflow | Accepted simplification | REMOVE-01 | P1 |
| FCHG-010 | Materiality-gated Architect re-review | Accepted simplification | REMOVE-02 | P0 |
| FCHG-011 | Semantic-input hash reuse for provider reviews | Accepted simplification | REMOVE-03 | P1 |
| FCHG-012 | Avoid unnecessary main-to-feature merges | Accepted simplification | REMOVE-04 | P1 |
| FCHG-013 | Clear recovered active errors and retain immutable history | Accepted simplification | REMOVE-05 | P1 |

### Accepted Changes and Modified Proposals

#### FCHG-001 — Contract Freeze Gate

This replaces two separate proposals: the automated Contract Completeness Gate and the early Contract Human Review. They must be one gate, not two consecutive gates.

The gate must:

- validate required Product Contract structure and identifier completeness;
- produce the invariant/scenario/identity/history/migration traceability manifest;
- require explicit Human approval of the exact contract HEAD or contract content hash;
- freeze the Product Contract only after both automated validation and Human decision pass;
- block Architecture and all billable implementation/review calls until frozen.

The gate should avoid duplicated Human review while preserving a final merge-focused Human Review later in the lifecycle.

#### FCHG-002 — Frozen-Contract Semantic Diff Enforcement

Architect re-review must compare the proposed contract artifact against the previous frozen artifact and the Human-approved Product Contract delta. Changes outside the approved delta must fail closed.

The semantic diff must distinguish:

- unchanged frozen decisions;
- approved additions/removals/modifications;
- unauthorized drift;
- formatting-only changes.

An Architect re-review is allowed only when the semantic input delta is material under FCHG-010.

#### FCHG-003 — Dynamic Review Scope

Qwen QA and Grok review scope must be generated from the current frozen Product Contract, not from hard-coded invariant or scenario ranges.

The generated scope must include all declared invariants, acceptance scenarios, non-goals, frozen architecture decisions, and migration ownership rules. Missing, duplicate, or malformed identifiers must block dispatch before a provider call.

#### FCHG-004 — Runner and Environment Preflight

Before any billable provider call, the Framework must verify:

- provider CLI/auth/route health;
- isolated worktree creation and required write capability;
- dependency availability or locked offline installation path;
- required database reachability;
- runner/CI environment parity;
- task scope and output path validity;
- sufficient provider budget.

Runner and GitHub CI must consume one shared machine-readable test-environment definition rather than independently duplicated variables.

#### FCHG-005 — Resume and Idempotency Refactor

Resume behavior must be derived from durable task events and idempotency keys. It must not rely on ad hoc manual state edits or task-specific imperative recovery branches.

The design must cover interruption before dispatch, during provider execution, after raw response receipt, after artifact validation, after commit, after integration, while waiting for CI, and while waiting for Human action.

Provider counters must increment only at the defined dispatch event and must never be incremented by rejected preflight.

#### FCHG-006 — Durable Human Approval Evidence

Human Approval evidence must be bound to:

- feature/SPEC ID;
- exact approved HEAD SHA;
- approval authority and actor identity;
- timestamp;
- decision;
- relevant contract/review/CI evidence hashes.

GitHub `APPROVED` review may be recorded as supplementary evidence, but it is not the sole authority. The Framework must support an explicit Product Owner approval mechanism with durable, independently verifiable evidence.

Approval of one HEAD must not silently authorize a later HEAD.

#### FCHG-007 — SPEC DONE Semantics

`SPEC DONE` is defined only when all of the following are true:

1. The approved PR is merged.
2. The merge SHA is recorded.
3. All required CI checks passed for the approved head/merge relationship.
4. The merge SHA is verified as reachable from the current protected main branch.

Post-merge local/remote branch cleanup and temporary-file cleanup must be tracked separately. Cleanup failure may produce a cleanup warning or pending maintenance state, but it must not prevent a correctly merged SPEC from being `DONE`.

The previous proposal's `CLEANUP_PENDING -> DONE` dependency is therefore rejected. Cleanup is post-DONE operational tracking.

#### FCHG-008 — Append-Only Provider Call Ledger

This change is accepted only if implementation scope remains reasonable and does not become a generalized event-sourcing platform.

Minimum accepted ledger scope:

- append-only record per provider dispatch;
- unique call ID and pipeline run ID;
- feature, task, role, provider, purpose, and attempt;
- timestamps and provider request ID when available;
- prompt/input hashes, not mandatory full prompt duplication;
- billable dispatch outcome, transport outcome, parse outcome, and accepted semantic outcome;
- artifact/raw-response references and hashes;
- no overwrite of earlier attempts.

Full raw-response replay, dashboards, long-term analytics, and generalized event sourcing are not required by this accepted change.

#### FCHG-009 through FCHG-013 — Accepted Simplifications

- **FCHG-009:** Stop creating a persistent untracked review diff in the repository root. Use GitHub's canonical diff or an explicitly requested temporary export outside the repository.
- **FCHG-010:** Do not rerun Architect unconditionally. Use semantic materiality and FCHG-002 delta constraints.
- **FCHG-011:** Do not repeat Qwen/Grok review when all semantic input hashes are unchanged and a valid prior result exists. Any relevant input change invalidates reuse.
- **FCHG-012:** Avoid repeated main-to-feature merges. Prefer a certified Framework before pipeline start; perform an explicit, recorded Framework upgrade only when required.
- **FCHG-013:** Clear `current_error`/`current_blocker` after successful recovery while retaining the original failure in append-only history.

### Deferred Items

The following retrospective proposals are not accepted for the pre-SPEC-002 implementation scope unless separately approved:

- Full Framework live-release certification artifact beyond the preflight and test work required by accepted changes (CHANGE-02).
- Raw provider response replay/reparse command and full raw-response retention policy (CHANGE-05).
- Mandatory one-test-per-invariant/scenario traceability beyond the Contract Freeze manifest and dynamic review scope (CHANGE-08).
- Dedicated GitHub `WAITING_FOR_CI_REGISTRATION` state and retry redesign (CHANGE-11).
- Automated Draft-to-Ready command (CHANGE-14).
- Automatic PR-body synchronization (CHANGE-16).
- General provider output/log streaming redesign (CHANGE-17).
- Framework version pin/upgrade subsystem (CHANGE-18), except the simplified merge policy in FCHG-012.
- Automated destructive post-merge branch cleanup command (CHANGE-19); only DONE semantics and separate cleanup tracking are accepted now.
- Retrospective dashboards, duration/cost analytics, and other P2 operational polish.

Deferred does not mean rejected. Each item requires separate scope and approval.

## Proposed Framework Implementation Plan

### Phase 0 — Design and Contract Tests

1. Produce state-transition, evidence, and artifact schemas for FCHG-001 through FCHG-008.
2. Define exact semantic hashes and approval bindings.
3. Define migration behavior for existing pipeline state.
4. Add failing contract tests before changing runtime behavior.
5. Confirm FCHG-008 remains within its minimum ledger scope; otherwise defer it.

No provider calls are required for this phase.

### Phase 1 — Contract and Review Integrity

Implement together:

1. FCHG-001 Contract Freeze Gate.
2. FCHG-002 frozen-contract semantic diff.
3. FCHG-003 dynamic QA/Grok scope.
4. FCHG-010 materiality-gated Architect re-review.
5. FCHG-011 semantic-input review reuse.

Required verification:

- incomplete contracts are blocked before Architecture;
- added/removed invariant and scenario IDs are detected;
- unauthorized Architect drift is rejected;
- unchanged semantic inputs reuse an existing valid review;
- changed relevant inputs require fresh review.

### Phase 2 — Execution Reliability

Implement together:

1. FCHG-004 shared environment/preflight.
2. FCHG-005 resume/idempotency refactor.
3. FCHG-008 minimum Provider Call Ledger if scope is accepted.
4. FCHG-013 recovered-error history behavior.

Required verification:

- fault-injection coverage for every interruption boundary;
- no billable dispatch after failed preflight;
- no duplicate task commit/provider dispatch on resume;
- runner and CI use the same environment definition;
- earlier provider-call records cannot be overwritten.

### Phase 3 — Human Governance and Completion

Implement together:

1. FCHG-006 durable approval evidence.
2. FCHG-007 verified DONE transition.
3. FCHG-009 removal of repo-root diff workflow.
4. FCHG-012 main-to-feature merge simplification.

Required verification:

- approval is rejected for a different HEAD SHA;
- DONE is impossible before merge, required CI, and main ancestry verification;
- cleanup status is visible but does not block DONE;
- Human-only merge remains enforced;
- no automatic branch deletion occurs.

### Phase 4 — End-to-End Framework Qualification

1. Run unit, schema, state-machine model, fault-injection, and simulated-provider tests.
2. Run an end-to-end non-product smoke feature through Contract Freeze, Architecture, implementation simulation, QA simulation, review simulation, Human approval evidence, CI simulation, merge verification, and DONE.
3. Confirm no paid provider calls are needed for Framework qualification unless separately approved.
4. Create separate Framework PRs with clear dependency order; do not mix changes into a product SPEC PR.
5. Require Human Review and merge of all accepted Framework changes before SPEC-002 can start.

### Superseded Implementation Packaging

The earlier PR A/B/C/D grouping is superseded by the Lean Framework V0.2 decision below. The accepted problem statements remain useful, but their implementation must be consolidated into one refactor branch and one PR unless a concrete technical dependency is demonstrated and separately approved.

## Lean Framework V0.2 Final Design

### Design Goals

Lean Framework V0.2 must retain the successful safety properties from SPEC-001 while removing lifecycle ceremony, duplicate review, mutable audit ambiguity, and Framework subsystems that do not directly protect product delivery.

The design has four primary lifecycle states, two Human gates, one default independent reviewer, one refactor PR, minimal persistent per-SPEC artifacts, and deterministic qualification tests.

### Lean Change IDs

| ID | Lean Framework V0.2 change | Incorporates/supersedes |
|---|---|---|
| LFW-001 | Four-state lifecycle and transition rules | FCHG-005, parts of FCHG-007/FCHG-013 |
| LFW-002 | Human Contract Freeze gate | FCHG-001 |
| LFW-003 | Frozen-contract semantic diff and materiality | FCHG-002, FCHG-010 |
| LFW-004 | Dynamic contract-derived task/review scope | FCHG-003 |
| LFW-005 | Shared environment and pre-billable-call preflight | FCHG-004 |
| LFW-006 | HEAD/semantic-input evidence validity and reuse | FCHG-011, CI reuse rules |
| LFW-007 | One-reviewer default with Grok escalation | Simplifies Qwen/Grok overlap |
| LFW-008 | Human GitHub PR Review + Merge gate and review package | FCHG-006, simplified |
| LFW-009 | Verified merge-based DONE | FCHG-007 |
| LFW-010 | Minimal provider-call event ledger | FCHG-008, reduced scope |
| LFW-011 | Minimal persistent artifact model | FCHG-009 and temporary-artifact simplification |
| LFW-012 | Resume/idempotency and recovered-error event history | FCHG-005, FCHG-013 |
| LFW-013 | One refactor branch/PR and minimal main synchronization | FCHG-012 |
| LFW-014 | Deterministic Framework smoke qualification | Reduced replacement for release certification proposals |
| LFW-015 | Conditional retrospective trigger | Replaces mandatory retrospective assumptions |

### 1. Primary Lifecycle States

Lean Framework V0.2 has exactly four primary lifecycle states:

1. `PLANNING`
2. `BUILDING`
3. `REVIEW`
4. `DONE`

Wait conditions, blockers, repair reasons, provider failures, CI waiting, and Human gate readiness are not additional primary states. They are represented as fields and append-only events within the current state.

Minimum state shape:

```json
{
  "lifecycle": "PLANNING | BUILDING | REVIEW | DONE",
  "gate": "CONTRACT_FREEZE_REQUIRED | READY_FOR_HUMAN_REVIEW | null",
  "current_blocker": null,
  "head_sha": "...",
  "semantic_input_digest": "...",
  "evidence": {},
  "events": []
}
```

Permitted high-level transitions:

```text
PLANNING --Human Contract Freeze--> BUILDING
BUILDING --implementation complete--> REVIEW
REVIEW --changes required--> BUILDING
REVIEW --material contract change--> PLANNING
REVIEW --evidence complete--> REVIEW / READY_FOR_HUMAN_REVIEW
REVIEW --Human GitHub PR Merge + verification--> DONE
```

`READY_FOR_HUMAN_REVIEW` is a gate/readiness value within `REVIEW`, not a fifth lifecycle state.

### 2. Human Gates

Lean Framework V0.2 has exactly two Human gates.

#### Gate 1 — Human Contract Freeze

This gate combines automated contract completeness validation and Human Product Contract approval.

It must bind the Human decision to:

- SPEC ID;
- exact spec, plan, and tasks content hashes;
- actor and authority;
- timestamp;
- decision;
- frozen semantic-input digest.

Architecture and billable BUILDING work are blocked until this gate passes.

If a material Product Contract change occurs later, the lifecycle returns to `PLANNING`, previous downstream semantic evidence is invalidated, and Human Contract Freeze must run again.

#### Gate 2 — Human GitHub PR Review + Merge

There is no standalone Human Change Approval or `APPROVED_FOR_MERGE` gate.

Human GitHub merge is the final approval authority. GitHub `APPROVED` reviews may be supplementary evidence but are not a required third gate.

OpenClaw must never merge main. It must stop in `REVIEW` with:

```text
READY_FOR_HUMAN_REVIEW
```

and report:

- PR number and URL;
- exact HEAD SHA;
- required CI results for that HEAD;
- independent review result and evidence digest for that HEAD;
- material changes since Contract Freeze;
- known risks and deferred issues.

After a Human merges, OpenClaw may verify the merge and transition the SPEC to `DONE`; it may not perform the merge itself.

### 3. Contract and Architecture Integrity

The Human Contract Freeze manifest is the authoritative Product Contract input for Architecture, QA, and independent review.

Architect re-review is not automatic. It runs only when semantic materiality rules identify an architecture-relevant delta or a Human explicitly requests escalation.

When Architect re-review runs:

- compare the previous frozen architecture contract, current Product Contract, and approved delta;
- reject any change outside the approved/material delta;
- preserve unchanged frozen decisions;
- record formatting-only changes separately;
- invalidate only affected downstream evidence.

The Framework must not build a generalized natural-language diff engine. It should use structured contract identifiers, normalized sections, hashes, and explicit delta declarations.

### 4. Dynamic Review Scope

QA and provider review prompts must derive scope from the frozen Product Contract manifest.

The manifest must enumerate:

- invariants;
- acceptance scenarios;
- non-goals;
- frozen architecture decisions;
- migration/data ownership rules;
- task-specific allowed/forbidden paths.

Hard-coded ranges such as `INV-001 through INV-010` are prohibited. Missing, duplicate, or malformed contract identifiers block provider dispatch during preflight.

### 5. Runner and Environment Preflight

Before every billable provider call, the Framework checks:

- provider route, CLI, auth, and configured budget;
- task scope and expected output contract;
- isolated worktree creation and required write/read mode;
- dependency and lockfile availability;
- required service/database reachability;
- clean and expected branch/HEAD;
- shared runner/CI environment definition;
- absence of an already reusable valid result.

Runner and GitHub CI consume the same machine-readable environment definition. Failed preflight performs no provider dispatch and consumes no provider-call budget.

### 6. Evidence Validity and Reuse

Every CI or AI review result is bound to:

- exact HEAD SHA;
- semantic-input digest;
- task/review configuration digest;
- result and timestamp.

Rules:

- Do not run duplicate final CI when HEAD is unchanged and the required successful CI evidence for that HEAD is still valid.
- Do not repeat independent provider review when HEAD and semantic inputs are unchanged and the previous result remains valid.
- Any tracked commit changes HEAD and invalidates CI evidence for the previous HEAD.
- Any tracked commit invalidates AI evidence whose semantic inputs or reviewed diff are affected.
- A tracked commit that cannot be proven irrelevant to a review invalidates that review fail-closed.
- Ephemeral/untracked files do not invalidate evidence unless they are declared semantic inputs.

Evidence reuse is exact and hash-based, not a model judgment.

### 7. Reviewer Routing

Normal review uses one independent reviewer.

- Default reviewer: Qwen.
- Grok: escalation only.

Grok escalation triggers are limited to:

- Qwen returns `NEEDS_ARCHITECTURE_DECISION` or cannot resolve a frozen-contract conflict;
- architecture materiality requires Architect re-review;
- repeated Qwen review failure after an implementation repair limit;
- configured high-risk task policy;
- explicit Human request.

Qwen and Grok must not both perform routine final review of unchanged inputs.

### 8. Human Review Package

Before stopping at `READY_FOR_HUMAN_REVIEW`, OpenClaw generates or updates the minimal `review.md` with:

- PR and exact HEAD SHA;
- Contract Freeze evidence reference;
- material change summary;
- deterministic tests and required CI results for the exact HEAD;
- independent reviewer identity, result, and evidence digest;
- known risks, deferred items, and unresolved blockers;
- statement that OpenClaw will not merge main.

The package is regenerated only when its bound evidence changes.

### 9. DONE Semantics

A future SPEC transitions to `DONE` only when all are verified:

1. The intended GitHub PR is merged.
2. The merge SHA is recorded.
3. Required CI passed for the approved HEAD and is associated with the merged PR.
4. The merge SHA is reachable from current `origin/main`.

The merge actor and timestamp are recorded from GitHub as final approval evidence.

Branch deletion, worktree cleanup, and temporary-file cleanup are separate post-merge operational events. Cleanup warnings do not block or reverse `DONE`.

### 10. Provider Call Ledger

Use a minimal append-only provider-call event ledger inside `state.json`; do not create a general event-sourcing or analytics subsystem.

Each dispatch event records only:

- unique call ID;
- SPEC/run/task/role/provider/purpose;
- attempt;
- timestamps;
- prompt/semantic-input hash;
- provider request ID when available;
- billable dispatch, transport, parse, and accepted-result outcomes;
- reference/hash for the accepted persistent review evidence.

Raw responses, full prompts, parser intermediates, and diagnostic transcripts are ephemeral and excluded from persistent per-SPEC artifacts. A bounded failure summary may be retained in state events.

### 11. Minimal Persistent Per-SPEC Artifacts

Future SPECs persist only:

```text
spec.md
plan.md
tasks.yaml
state.json
review.md
```

Responsibilities:

- `spec.md`: Product Contract and acceptance semantics.
- `plan.md`: implementation/architecture plan and material decisions.
- `tasks.yaml`: executable DAG, scope, roles, risk, and deterministic validation commands.
- `state.json`: four-state lifecycle, Human gate evidence, HEAD/semantic hashes, minimal append-only events, CI/review evidence references, and provider call ledger.
- `review.md`: current Human GitHub PR Review package and independent reviewer conclusion.

Temporary diffs, provider raw responses, parser artifacts, worktrees, and transient diagnostics are ephemeral and live outside tracked SPEC artifacts.

SPEC-001 remains immutable legacy historical evidence. Do not migrate or rewrite its artifact/state layout. Lean V0.2 applies only to future SPECs.

### 12. Resume and Idempotency

Every side effect uses a stable idempotency key derived from run, task, attempt, action, and relevant HEAD/semantic hashes.

Resume must determine the next incomplete side effect from `state.json` events without:

- repeating an accepted provider call;
- duplicating a commit or artifact;
- incrementing a budget before dispatch;
- skipping an invalidated review;
- requiring manual state edits.

Successful recovery clears `current_blocker`; the original failure remains in bounded append-only event history.

### 13. Git and PR Workflow

The Lean Framework V0.2 refactor itself uses one branch and one PR.

Do not split it into multiple PRs unless implementation exposes a concrete technical dependency that cannot be safely reviewed or merged together. Any split requires a documented reason and Human approval.

For future SPECs:

- start from current main;
- avoid unnecessary main-to-feature merges;
- update from main only when required by a real dependency/conflict/security fix;
- do not rewrite published history automatically;
- never auto-merge main.

### 14. Framework Qualification

Framework qualification is a deterministic smoke-test suite, not a lifecycle, artifact system, certification system, or release subsystem.

The suite must exercise:

- the four primary states and permitted repair loops;
- both Human gate evidence contracts using fixtures;
- preflight failure before provider dispatch;
- dynamic contract scope generation;
- Architect semantic-diff rejection;
- evidence reuse and invalidation on HEAD/semantic changes;
- Qwen default review and Grok escalation routing;
- resume/idempotency at interruption boundaries;
- merge/CI/main-ancestry verification for DONE;
- cleanup warnings that do not block DONE.

Use simulated providers, temporary Git repositories, and fixture CI/GitHub responses. No paid provider call is required for qualification.

### 15. Retrospective Trigger

A retrospective is not mandatory for every SPEC.

Trigger a retrospective only when at least one applies:

- significant rework or repeated repair loops;
- Framework, provider, state-machine, or CI failure;
- escaped defect or post-merge incident;
- material process/governance deviation;
- explicit Human request.

Normal successful SPECs close at `DONE` without creating a retrospective artifact.

## Lean Framework V0.2 Implementation Plan

### Scope

Implement LFW-001 through LFW-015 on one Framework refactor branch and one PR. Preserve SPEC-001 unchanged. Do not introduce a generic legacy migration/versioning subsystem.

### Step 1 — Contract and State Schemas

- Define the four-state `state.json` schema.
- Define Contract Freeze evidence and semantic manifest.
- Define review/CI evidence binding and invalidation rules.
- Define minimal provider-call events and Human merge evidence.
- Define `review.md` template.

### Step 2 — Core Runtime

- Implement Contract Freeze validation/gate.
- Implement dynamic task/review scope.
- Implement semantic materiality and Architect delta enforcement.
- Implement shared environment/preflight.
- Implement idempotent resume and blocker/event handling.

### Step 3 — Review and Evidence Reuse

- Implement Qwen default routing and Grok escalation.
- Implement exact HEAD/semantic evidence cache checks.
- Implement tracked-commit invalidation.
- Generate the `READY_FOR_HUMAN_REVIEW` package.

### Step 4 — Human Merge and DONE

- Record GitHub Human merge evidence.
- Verify intended PR, merge SHA, required CI, and `origin/main` ancestry.
- Transition `REVIEW -> DONE` only after verification.
- Track cleanup separately without blocking DONE.

### Step 5 — Simplification and Cleanup

- Remove repo-root review diff workflow.
- Remove unconditional Architect re-review.
- Remove routine dual Qwen/Grok review.
- Remove stale active errors after recovery while retaining bounded events.
- Avoid unnecessary main-to-feature synchronization in runner behavior.

### Step 6 — Deterministic Qualification

- Add/update deterministic smoke fixtures for all Lean V0.2 behaviors.
- Run Framework, backend, frontend, and security checks.
- Confirm the refactor changes no SPEC-001 product artifact or implementation.
- Open one Human-reviewed Framework PR.

### Explicit Non-Goals

- No SPEC-001 legacy migration.
- No generic version migration subsystem.
- No new certification/release lifecycle.
- No mandatory retrospective pipeline.
- No full raw-response persistence or parser artifact archive.
- No analytics dashboard.
- No automatic main merge.
- No automatic destructive branch cleanup.
- No SPEC-002 work.

## Final Approval Boundary

The retrospective decision remains approved with changes. The Lean Framework V0.2 design above supersedes the earlier multi-state, multi-gate, multi-PR implementation proposal.

No Framework implementation is authorized by this design update.

LEAN FRAMEWORK V0.2 FINAL DESIGN — HUMAN REVIEW REQUIRED
