# Lean Framework V0.3.17

Lean Framework V0.3.17 is the active repository-first development baseline. The source of truth is `.ai/config.yaml` with `version: 0.3.17`, together with the merged runtime under `.ai/orchestrator/`. Existing SPEC-001–011 artifacts remain readable as immutable historical evidence.

An accepted independent review may be reused only when both its ledger record and payload bind to the current exact candidate SHA. A successor candidate always requires new review evidence. The Grok call limit is four to permit one bounded successor re-review; no unbounded retry is allowed.

If an exact-candidate review returns `BLOCKED_UNVERIFIABLE`, the same candidate and reviewer may receive exactly one additional evidence-only attempt after explicit Human authorization. The authorization is recorded only in the post-freeze immutable ledger, and the bounded extra attempt does not mutate tracked candidate state.

Qwen implementation BUILD tasks use `max_tool_calls: 70`, `max_session_turns: 30`, and verified non-interactive `--approval-mode yolo` by default. A frozen task may provide explicit legal overrides from 1 through the hard limits of 100 tool calls and 60 session turns; wall-timeout, fail-closed, and runtime-failure accounting remain unchanged.

Frozen-candidate reviewer resume is idempotent: an existing reviewer-substitution record is reused only when its task, original reviewer, actual implementer, reason, and resolved reviewer exactly match the executable resolution. Resume never rewrites tracked state after freeze; missing or conflicting substitution evidence fails closed.

After a primary implementation provider has dispatched and failed, the runner may use one bounded fallback only when the primary session is terminated, no candidate remains, the disposable worktree is clean or safely reset, failure evidence is persisted, the fallback is present in frozen routing, and a Human provides explicit authorization with actor and reason. This includes recovery from a persisted prior pipeline failure. The path is fail-closed and cannot be used for reviewer tasks or retried indefinitely.

If a bounded fallback makes the normal reviewer the candidate implementer, the runner automatically resolves the configured escalation reviewer as the independent reviewer and records the original route, actual implementer, substitution reason, and resolved provider. Normal Codex BUILD and Qwen bounded fallback remain fail-closed and Grok is the normal independent reviewer.

Independent review uses an immutable, provider-agnostic Review Evidence Package bound to the exact candidate SHA. It contains the base SHA, changed files, exact diff, candidate file contents, frozen invariants and scenarios, validation results, and exact-candidate CI results, plus an independent package digest. Review outcomes are `PASS`, substantive `REJECT`, or `BLOCKED_UNVERIFIABLE` when required evidence cannot be accessed or verified. A historical evidence-only block may receive exactly one Human-authorized re-review by the same resolved independent reviewer if the candidate SHA is unchanged; substantive rejection, a changed candidate, or a second retry remains fail-closed.

Before remote reviewer dispatch, the runner re-reads the read-only package, verifies its embedded and recorded digest and canonical candidate SHA, serializes the complete package as inline provider-readable JSON, and enforces the configured byte limit. Reviewers never receive or depend on a local path. A writable, corrupt, mismatched, inaccessible, or oversized package fails closed as `BLOCKED_EVIDENCE_TRANSPORT`; required evidence is never truncated.

Substantive review findings are regression-gated. Before any semantic repair, the exact rejected candidate must produce deterministic `RED` regression evidence for every identified invariant/scenario defect. Provider timeout, approval deadlock, or session-turn exhaustion without a candidate is recorded as runtime recovery and does not consume a semantic repair cycle. The counters `provider_attempts`, `runtime_recoveries`, and `semantic_repair_cycles` remain separate; a RED gate is a prerequisite for bounded repair.

## Provider Runtime Qualification

Before any billable BUILD dispatch, the gate runs a bounded smoke task in a disposable temporary git workspace. It verifies CLI/version, resolved configuration, non-interactive shell/file/git operations, and accepted runtime limits. Failures are classified as PRE_DISPATCH_CONFIG_ERROR, PROVIDER_RUNTIME_INCOMPATIBLE, or PROVIDER_BUDGET_EXHAUSTED and do not consume semantic repair cycles. IMPLEMENTATION_FAILURE requires a valid implementation candidate.

Runtime telemetry records provider/version, configured and measurable session/tool usage, last tool call, termination reason, approval mode, and qualification result. A bounded amplification guard fails closed after three repeated no-progress fingerprints rather than silently raising the tool budget.

## V0.3 throughput path

V0.3 prepares the complete `spec.md`, `plan.md`, executable `tasks.yaml`, and DAG before the single Human Contract Freeze. A V0.3 freeze rejects an incomplete or still-PLANNING package; adding the executable DAG after approval therefore cannot create a second semantic freeze.

After BUILD, deterministic checks are scheduled as a parallel group. The candidate is then frozen once, and CI plus the independent review are bound to the same exact SHA. Normal SPECs route BUILD to Codex with Qwen as the bounded fallback, and one final review to Grok. R3 or explicitly escalated work routes the review to Qwen; reviewer/implementer identity is fail-closed.

Provider output is persisted before parsing for reviewer tasks. The immutable raw-response evidence records the provider, model, invocation identifier, timestamp, exact candidate SHA, Review Evidence Package digest, raw-response digest, and a credential-free raw response. Empty transport is recorded as `REVIEW_TRANSPORT_FAILURE` and never reaches the parser; malformed output remains retained for deterministic protocol recovery. Invalid review protocol output receives at most one protocol retry; a second invalid response remains blocked and cannot consume an unbounded review budget. Repair prompts retain the failed check, blocker, relevant scope, candidate SHA, and prior attempt.

Post-merge closure can be run with `devctl candidate-close SPEC-NNN PR_NUMBER`. It verifies merged state, exact candidate HEAD, merge reachability from `origin/main`, appends DONE evidence from a detached candidate worktree, and performs no provider call or additional Human Approval. `devctl qualification-status` reports whether a framework qualification attestation remains reusable for the current framework SHA/config/validator binding.

## Lifecycle

V0.3 has exactly four primary states:

```text
PLANNING → BUILDING → REVIEW → DONE
```

Before final-candidate freeze, blockers, repair reasons, and readiness are fields and append-only events in `state.json`; they are not additional lifecycle states. After freeze, every lifecycle event is recorded in the non-HEAD-mutating evidence ledger and, where applicable, GitHub checks or reviews.

The only Human gates are:

1. **Human Contract Freeze** — approves the Product Contract and binds the decision to exact spec, plan, and task hashes, actor, authority, timestamp, and semantic-input digest.
2. **Human GitHub PR Review + Merge** — the final approval authority. OpenClaw prepares the review package and stops at `READY_FOR_HUMAN_REVIEW`; OpenClaw never merges `main`.

There is no standalone change-approval or approved-for-merge gate.

## Persistent SPEC artifacts

Future SPECs persist only five files in their SPEC directory:

- `spec.md` — Product Contract, invariants, scenarios, scope, and explicit non-goals.
- `plan.md` — implementation/architecture plan and material decisions.
- `tasks.yaml` — executable DAG, scope, roles, risk, and deterministic validation commands.
- `state.json` — tracked lifecycle snapshot, Contract Freeze, pre-candidate provider calls, blockers, and event history.
- `review.md` — tracked final-candidate Human Review package prepared before candidate freeze.

Temporary diffs, parser intermediates, worktrees, and transient diagnostics are ephemeral. Reviewer raw responses are retained only in immutable, credential-checked evidence files outside the candidate tree so a later deterministic protocol recovery can prove provenance. Repository-root review diff files are not part of the V0.2 workflow.

SPEC-001 is immutable V0.1.1 legacy historical evidence. V0.2 does not migrate or rewrite its artifacts or state.

## Contract workflow

Initialize a future SPEC and validate its Product Contract with:

```bash
./devctl lean-init SPEC-NNN feature-slug
./devctl contract-validate SPEC-NNN
```

Contract validation requires explicit Objective, Scope, Invariants, Scenarios, and Out of Scope sections. Invariants use unique `INV-NNN` headings and scenarios use unique `SCN-NNN` headings. Missing or duplicate identifiers block Contract Freeze.

Architecture and billable BUILDING work remain blocked until Human Contract Freeze. QA and independent review scope is derived dynamically from the frozen manifest; hard-coded invariant or scenario ranges are prohibited.

Architect re-review is materiality-gated. A semantic delta outside the approved change is rejected rather than silently replacing frozen decisions.

## Build and review workflow

Before a billable provider dispatch, preflight verifies the provider route, authentication, budget, isolated worktree, dependencies, required services, expected branch/HEAD, output contract, shared environment contract, and absence of reusable evidence. A failed preflight performs no dispatch and consumes no provider-call budget.

Model allocation is configuration-driven in `.ai/models.yaml` and `.ai/config.yaml`:

- ChatGPT/Codex: OpenClaw orchestration, frozen-contract interpretation, architecture/planning, task decomposition, risk decisions, and concise final governance verification.
- Codex: normal SPEC BUILD, orchestration, architecture, and final verification.
- Qwen: bounded secondary BUILD, QA, regression, bounded repair support, and escalation review.
- Grok: normal independent review through the restricted evidence transport.
- Qwen: escalation reviewer for R3 or explicitly escalated risk.

The BUILD provider implements only the frozen task scope in an isolated worktree. The selected independent reviewer receives the immutable Review Evidence Package and returns `PASS`, substantive `REJECT`, or `BLOCKED_UNVERIFIABLE`, with blocking findings separated from optional suggestions. The runner rejects a reviewer provider that also performed candidate implementation.

If the independent reviewer returns substantive `REJECT`, OpenClaw fail-closes; implementation repair and a new candidate require a separately authorized pipeline. `BLOCKED_UNVERIFIABLE` is reserved for insufficient or inaccessible evidence. Any tracked change invalidates the previous review. Unchanged exact-candidate evidence is reused instead of repeating calls.

After reviewer `PASS`, ChatGPT/Codex performs a concise final governance verification from summarized evidence and targeted diffs. This is not a second full review and is not a new lifecycle state, Human Gate, or mandatory duplicate provider dispatch. It checks frozen-contract scope, material architecture/security risks, resolved findings, exact-SHA CI/review binding, post-review immutability, and Human Review package completeness.

Immediately before independent review, the runner commits every tracked candidate artifact, transitions the tracked snapshot to `REVIEW`, verifies a clean feature branch, and freezes the resulting commit as the immutable final candidate. From that point through Human Approval, merge readiness, and post-merge closure, tracked mutation and feature-branch commits are forbidden.

CI, independent Grok review, Human Approval, timestamps, post-freeze lifecycle events, and provider-call records are appended to a hash-chained ledger under the repository's Git common directory. This ledger is local runtime evidence, is not part of the candidate tree, and complements durable GitHub check/review evidence. Each append fails closed unless current PR HEAD still equals the frozen candidate SHA. CI and AI review evidence remains bound to exact HEAD SHA, semantic-input digest, and task/review configuration digest; exact-HEAD validation is not weakened.

Before freeze, `review.md` establishes the tracked review-package contract. The post-freeze evidence view reports:

- PR number and URL;
- exact HEAD SHA;
- required CI results for that HEAD;
- independent reviewer identity, result, and evidence digest;
- material changes since Contract Freeze;
- known risks and deferred items;
- confirmation that OpenClaw will not merge `main`.

The Framework verifies `current PR HEAD == candidate SHA`, `CI SHA == candidate SHA`, and `independent review SHA == candidate SHA`, then stops at `READY_FOR_HUMAN_REVIEW`. Human Approval is appended outside Git history and cannot create a new candidate. `READY_FOR_MERGE` is evidence within the `REVIEW` lifecycle, not a fifth lifecycle state.

The non-mutating lifecycle commands are:

```bash
./devctl candidate-ci SPEC-NNN CANDIDATE_SHA PASS CHECK_URL
./devctl candidate-status SPEC-NNN CANDIDATE_SHA
./devctl candidate-approve SPEC-NNN ACTOR AUTHORITY GITHUB_REVIEW_ID
./devctl candidate-ready SPEC-NNN PR_NUMBER
./devctl candidate-done SPEC-NNN MERGED_CANDIDATE_SHA MERGE_SHA PR_NUMBER ACTOR
```

These commands append evidence only; they never stage files or commit. GitHub check/review identifiers remain the durable remote references.

## Standard PR descriptions

Every PR description created or updated by the Framework is rendered through the shared formatter:

```bash
./devctl pr-render framework path/to/input.json
./devctl pr-render spec path/to/input.json
```

The rendered output is supplied as the GitHub PR body. Do not hand-build a parallel pipeline/log summary. Inputs contain short bullet arrays, one status, compact validation results, optional audit links or relevant SHAs/digests, and provider-call counts. Bullets are whitespace-normalized and limited to 300 characters. Provider-call counts appear exactly once under Validation.

Framework PRs use exactly:

```markdown
## Why
## What Changed
## Validation
## Scope
## Status
```

The Scope section must explicitly say whether application or SPEC implementation was touched.

SPEC/Feature PRs use exactly:

```markdown
## Objective
## What Changed
## Contract Coverage
## Validation
## Scope / Non-Goals
## Status
```

Scope / Non-Goals must name the major excluded capabilities so scope creep remains visible. Status is exactly one of `DRAFT`, `READY FOR HUMAN REVIEW`, `READY FOR MERGE`, or `BLOCKED`. A blocked PR includes one concise blocker statement under Status. Test evidence uses compact PASS/FAIL summaries; raw command output and pipeline logs do not belong in the PR body.

## DONE and cleanup

A future SPEC becomes `DONE` only after all of the following are verified:

1. The intended GitHub PR is merged by a Human.
2. The PR merged the exact frozen candidate SHA; a later feature HEAD is rejected.
3. The merge SHA is recorded.
4. Required CI passed for that candidate SHA and merged PR.
5. The merge SHA is reachable from current `origin/main`.

The GitHub merge actor and timestamp are recorded as final approval evidence. Branch, worktree, and temporary-file cleanup is tracked separately; cleanup warnings do not block or reverse `DONE`.

## Provider events and resume safety

Before candidate freeze, `state.json` contains the minimal append-only provider-call ledger. After freeze, the same event shape and accounting continue in the external hash-chained ledger so recording a billable dispatch or accepted result cannot move HEAD. Each dispatch records a call ID, SPEC/run/task/role/provider/purpose, attempt, timestamps, semantic-input hash, and billable/transport/parse/accepted outcomes. Raw responses and full prompts are not persistent SPEC artifacts.

Provider failure text persisted in tracked state is bounded to 4096 bytes. Oversized text retains its beginning and end plus the original byte count and SHA-256 digest; complete reviewer responses remain in the immutable raw-response evidence store. This keeps review packages complete and auditable without embedding full prompts or raw provider output in `state.json`.

Side effects use stable idempotency keys. Resume proceeds from the next incomplete side effect without repeating accepted provider calls, duplicating commits, incrementing budget before dispatch, or reusing invalid evidence. Successful recovery clears the active blocker while preserving the failure in event history.

## Shared environment

Runner and CI expectations are defined by `.ai/environment.test.yaml`. Local executions may override the database URL with `TEST_DATABASE_URL`; the remaining test semantics stay aligned with CI.

## Validation and deterministic qualification

```bash
npm ci
./devctl validate
npm run framework:test
npm run framework:qualify
./devctl doctor
./devctl worktree-check
```

`framework:qualify` is a deterministic smoke suite. It exercises four-state transitions and repair loops, single-package freeze, parallel-check planning, provider protocol retry bounds, risk-based Grok/Qwen review routing, qualification attestation reuse, Human evidence contracts, immutable candidate freeze, tracked-mutation rejection, exact-candidate CI/review/approval/merge verification, preflight-before-dispatch, dynamic contract scope, semantic-diff rejection, role independence, provider accounting across freeze, and non-blocking cleanup. It uses simulated providers and makes no paid calls.

## Provider authentication

Provider credentials remain local and uncommitted.

Codex uses ChatGPT subscription login by default:

```bash
npx codex login
npx codex login status
```

Grok uses local `XAI_API_KEY`, `XAI_BASE_URL`, and `XAI_MODEL` values. Qwen Code uses the locally configured Alibaba ModelStudio Token Plan, Coding Plan, or supported API credential. Never commit provider credentials.

## Git and PR safety

- Start future SPEC work from current `main`.
- Avoid unnecessary main-to-feature merges.
- Do not rewrite published history automatically.
- Providers do not commit, push, or merge.
- OpenClaw may commit and push scoped feature work and prepare a PR.
- OpenClaw never merges `main`; Human GitHub merge is final authority.

Retrospectives are triggered only for significant rework, Framework/provider/state/CI failure, escaped defects, material process deviation, or explicit Human request.
