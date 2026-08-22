# Lean Framework V0.2

Lean Framework V0.2 is the active repository-first development baseline. The source of truth is `.ai/config.yaml` with `version: 0.2.0`, together with the merged runtime under `.ai/orchestrator/`.

## Lifecycle

V0.2 has exactly four primary states:

```text
PLANNING → BUILDING → REVIEW → DONE
```

Blockers, repair reasons, CI waits, and Human readiness are fields and append-only events in `state.json`; they are not additional lifecycle states.

The only Human gates are:

1. **Human Contract Freeze** — approves the Product Contract and binds the decision to exact spec, plan, and task hashes, actor, authority, timestamp, and semantic-input digest.
2. **Human GitHub PR Review + Merge** — the final approval authority. OpenClaw prepares the review package and stops at `READY_FOR_HUMAN_REVIEW`; OpenClaw never merges `main`.

There is no standalone change-approval or approved-for-merge gate.

## Persistent SPEC artifacts

Future SPECs persist only five files in their SPEC directory:

- `spec.md` — Product Contract, invariants, scenarios, scope, and explicit non-goals.
- `plan.md` — implementation/architecture plan and material decisions.
- `tasks.yaml` — executable DAG, scope, roles, risk, and deterministic validation commands.
- `state.json` — lifecycle, Human evidence, evidence bindings, minimal provider-call events, blockers, and event history.
- `review.md` — current GitHub Human Review package.

Temporary diffs, raw provider responses, parser intermediates, worktrees, and transient diagnostics are ephemeral. Repository-root review diff files are not part of the V0.2 workflow.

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

Normal independent review uses one reviewer:

- Qwen: default independent reviewer.
- Grok: escalation only for architecture conflict, configured high risk, repair-limit failure, or explicit Human request.
- Codex: implementation roles.

Routine Qwen and Grok dual review is not part of V0.2.

CI and AI review evidence is bound to exact HEAD SHA, semantic-input digest, and task/review configuration digest. Evidence is reused only while those bindings remain unchanged. A tracked commit invalidates CI for the previous HEAD and invalidates affected AI review evidence.

Before merge, `review.md` reports:

- PR number and URL;
- exact HEAD SHA;
- required CI results for that HEAD;
- independent reviewer identity, result, and evidence digest;
- material changes since Contract Freeze;
- known risks and deferred items;
- confirmation that OpenClaw will not merge `main`.

The Framework then stops at `READY_FOR_HUMAN_REVIEW`.

## DONE and cleanup

A future SPEC becomes `DONE` only after all of the following are verified:

1. The intended GitHub PR is merged by a Human.
2. The merge SHA is recorded.
3. Required CI passed for the approved HEAD and merged PR.
4. The merge SHA is reachable from current `origin/main`.

The GitHub merge actor and timestamp are recorded as final approval evidence. Branch, worktree, and temporary-file cleanup is tracked separately; cleanup warnings do not block or reverse `DONE`.

## Provider events and resume safety

`state.json` contains a minimal append-only provider-call ledger. Each dispatch records a call ID, SPEC/run/task/role/provider/purpose, attempt, timestamps, semantic-input hash, and billable/transport/parse/accepted outcomes. Raw responses and full prompts are not persistent SPEC artifacts.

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

`framework:qualify` is a deterministic smoke suite. It exercises four-state transitions and repair loops, both Human evidence contracts with fixtures, preflight-before-dispatch, dynamic contract scope, semantic-diff rejection, evidence reuse/invalidation, Qwen/Grok routing, minimal provider events, merge verification, and non-blocking cleanup. It uses simulated providers and makes no paid calls.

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
