# SPEC070: GPT-only local rental adviser

User4392 explicitly requests removal of Qwen and retention of GPT only. This amends
SPEC069's unchanged-model assumption and the former single-task local trial: the
existing named local owner may use the existing GPT connection for their active
tasks, including new tasks and authenticated task-free intent classification. No other owner may share that credential.
Production membership routing, public release activation, account-role elevation,
new API-key billing or a paid vendor are NOT authorized.

Keep the modular single adviser controller from SPEC069. Model access is independent
of the dialogue engine. Add a typed local scope (default preserves task allowlist),
opt-in owner_account only for the named owner and local/development/test environments.
Preserve durable release pins, original task ownership and immutable release snapshots.

Remove Qwen from active environment/default/fallback configuration. Add configurable
GPT-only runtime admission and model-administration checks; historical snapshots,
labels, fixtures and audit evidence remain readable. Generic provider adapters remain
extensible and do not imply any non-GPT model is active. Reject a forbidden primary
or fallback before making a provider request. Do not silently fall back to Qwen.

GPT text reuses the existing authenticated connection and tested model. API-key-only
media/audio functions have no active Qwen fallback; without separately configured GPT
API credentials they must report unavailable, not reuse personal text credentials or
claim unverified support. No new endpoint/schema implementation beyond this scope.

Acceptance: targeted scope/policy tests, complete backend/contacts/Web/lint/build;
fresh owner tasks use GPT, hypothetical budgets do not mutate saved needs, factual
interruptions do not change destinations, explicit updates/cancellations match state
and search. Preserve first failures and unused independent input until candidate-ready.
Check actual owner isolation, production denial, replay and pre-existing history/data.
Only after exact-head CI and protected merge, data-preserving formal delivery. Existing
failed development conversations remain auditable; no invented automatic repair.

Owner-account scope also covers authenticated task-free intent classification and
owned active listing tasks. Task-free selection still requires the exact named
owner, local environment and a staged non-default personal release; no anonymous
endpoint or production use is enabled. Durable task pins remain authoritative and
must be migrated explicitly rather than overwritten by the personal override.
