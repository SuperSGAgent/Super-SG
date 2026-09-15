# SPEC-025 — Unified administrator governance and evaluation

## Scope

Provide one server-authoritative administrator surface for model configuration, immutable Agent Release lifecycle, evaluation evidence, runtime/budget controls, and privacy-bounded run audit. M10 owns shadow/canary rollout and production launch; M09 only builds and proves the governance gates.

## Invariants

- Release lifecycle is `draft → evaluated → staged → active → retired`. A transition cannot be skipped and every transition records actor, reason and immutable details.
- Release snapshots are immutable after creation. Editing model, behavior or policy creates another source version or another release.
- A client cannot declare a release qualified. The server computes pass/fail from a persisted evaluation run using versioned thresholds and requires the latest run to pass before staging.
- Activation requires a staged release, configured credentials, enabled completion/provider controls and remaining monthly token/cost budget. Re-activating a prior staged release rolls back runtime selection without changing task or user data.
- Model configuration, release/evaluation, data editing and operations audit are separate permissions. UI visibility never replaces API enforcement.
- Emergency controls are closed, server-registered keys. Every change requires a reason and is audited. Disabled completion/provider controls prevent outbound model calls.
- Run audit exposes canonical preference field changes, deterministic query/tool outcomes, release/model, latency, token usage and estimated cost. It excludes API keys, raw prompts, raw user messages, provider-private state and hidden reasoning.
- Replay is read-only. Re-run creates a new workflow run and cannot replay consequential write tools.
- Prompt and knowledge configuration cannot grant permissions, tools or bypass lifecycle, budget, egress or tenant checks.

## Evaluation gate v1

The dataset identifier and artifact SHA-256 are required. At least 10 scenarios must be reported. The server passes only when requirement retention is at least 98%, structured protocol success at least 98%, tool success at least 95%, hard-condition violations and unsupported-claim rate are both zero, P95 latency is no more than 15 seconds, and estimated evaluation cost is within the submitted bounded budget.

## Rollback

Stop API/Web, deploy the previous application revision and downgrade only the verified active chain from `20260915_0028` to `20260915_0027`. Existing active releases are migrated back to legacy `published`; evaluation/control/audit rows are removed without changing user tasks, preferences, listings or acquisition evidence.
