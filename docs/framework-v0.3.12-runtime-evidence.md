# Framework v0.3.12 Runtime Evidence

Status: Framework remediation complete; SPEC-011 was not retried.

## Result

- Framework implementation commit: `0cdd887c0fd142fea78891388136abbbd9f8321d`
- Framework PR: #52 (`framework/provider-runtime-qualification-v0.3.12`)
- PR implementation commit: `20859da` (evidence commit: `d42d6b7`)
- Framework version: `0.3.12`
- Framework semantic digest: `18eeed32ce8ca7ab737ddd2c4ed0d20f72c2fe358ddfdc87dca5ea6a7592e411`
- SPEC-011 semantic digest: unchanged at `732fbe12c73c45170a8d4cf143d669dec4cad5f0f90bb8482be37b0099c56175`
- SPEC-011 state/counters: unchanged from evidence commit `3dc1334`; no provider counters were reset and no semantic repair cycle was added.

## Files changed

- `.ai/config.yaml` — v0.3.12 qualification policy and failure classifications.
- `.ai/framework-freeze.json` — v0.3.12 semantic freeze and digest.
- `.ai/orchestrator/runtime-qualification.mjs` — disposable workspace gate, telemetry, classification, and amplification guard.
- `.ai/orchestrator/adapters.mjs` — Qwen yolo runtime and telemetry binding.
- `.ai/orchestrator/lean-runner.mjs` — pre-dispatch gate and classified evidence.
- `.ai/orchestrator/lean-framework.mjs` — runtime classification/state accounting helpers.
- `.ai/providers.yaml` — Qwen implementation approval mode `yolo`.
- `.ai/schemas/lean-state.schema.json` — classified runtime blockers and telemetry shape.
- `.ai/orchestrator/devctl.mjs` — v0.3.12 and yolo validation.
- `.ai/tests/framework.test.mjs` — runtime gate, classification, budget, candidate, and amplification regressions.
- `docs/ai-development-framework.md` — runtime gate and telemetry documentation.

## Validation

- `npm run framework:test`: PASS, 87/87.
- `npm run framework:qualify`: PASS, 41/41.
- `npm run framework:validate`: PASS, v0.3.12.
- `git diff --check`: PASS.

## Real Qwen runtime qualification

- CLI: `@qwen-code/qwen-code 0.21.15`.
- Resolved implementation settings: `--approval-mode yolo`, `--max-session-turns 30`, `--max-tool-calls 70`, bounded wall time.
- Workspace: disposable temporary git repository with a seed commit; no product or SPEC files.
- PASS operations: inspect/pwd, read `input.txt`, create `output.txt`, shell execution, `git status --short`, and `git diff -- output.txt`.
- stdin/approval: no interactive stdin; yolo auto-approved shell/write/edit; process completed successfully.
- Telemetry: session/tool usage is marked provider-unreported for the provider run; the harness maintains a smoke-operation counter and records the last smoke operation.

## Resume decision

The Framework is safe to resume SPEC-011 only after this Framework commit is Human-merged and fetched into the SPEC branch. The runtime gate must pass again immediately before the next billable BUILD dispatch. SPEC-011 remains `BUILDING / BLOCKED_PIPELINE_EXECUTION`; this remediation did not start SPEC-012 or retry SPEC-011.
