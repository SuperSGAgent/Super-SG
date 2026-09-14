# SPEC-018 — Model Adapter and Immutable Agent Release

## Status

- Product status: **M02 COMPLETE**
- Architecture: FastAPI modular monolith with one controlled model runtime
- Risk: **R2 — model/config drift can change a live user's task**

## Objective

Make conversation models replaceable without giving the browser provider credentials or allowing model choice to change business permissions, confirmed task state, or tool authority. Publish model, behavior and policy as an immutable `AgentRelease`; bind new tasks to the current default release and keep existing tasks pinned.

## Invariants

- **INV-018-001:** Routes never construct provider URLs, authorization headers, response formats, or provider-specific request parameters.
- **INV-018-002:** Structured and text generation use a narrow internal contract with classified errors and normalized usage.
- **INV-018-003:** A published release snapshots model, behavior and policy. Later draft edits cannot mutate its execution contract.
- **INV-018-004:** A default release change affects newly created tasks only. Existing tasks keep `agent_release_id` until an audited explicit migration.
- **INV-018-005:** One HTTP turn resolves its release once. Primary and fallback execution use that same release.
- **INV-018-006:** A fallback is attempted only for configured retryable errors and only when primary and fallback share the same data-egress policy.
- **INV-018-007:** Model capabilities never grant business roles or tools. Policy `allowed_roles` is independently enforced by the runtime.
- **INV-018-008:** Remote endpoints must be on `LLM_ALLOWED_HOSTS`; `local_only` profiles must use loopback. Credentials remain environment references and are never returned in API responses.
- **INV-018-009:** Publishing requires explicit qualification evidence and structured-output capability.
- **INV-018-010:** The environment model remains a compatibility fallback only when no managed default release exists.

## Runtime Contract

`AgentRuntime.generate_structured` accepts a role, business messages, a Pydantic response model, bounded temperature and output tokens. It returns validated business output, actual provider model, normalized token usage and whether fallback was used.

Errors are stable codes: `NOT_CONFIGURED`, `CAPABILITY_UNSUPPORTED`, `AUTHENTICATION_FAILED`, `RATE_LIMITED`, `TIMEOUT`, `MALFORMED_RESPONSE`, and `UPSTREAM_FAILED`.

## Release Model

- `LLMProviderConfig`: administrator draft describing endpoint, model, secret reference, capabilities and egress policy.
- `LLMBehaviorProfile`: immutable named/versioned prompt, language, tone and knowledge configuration.
- `LLMPolicyProfile`: immutable named/versioned role allowlist, budgets, egress and fallback conditions.
- `AgentRelease`: immutable snapshots of the three components plus protocol and evaluation evidence.
- `AgentReleaseAudit`: activation and task-migration evidence.
- `UserTask.agent_release_id`: authoritative task pin.

The legacy profile activation endpoint remains temporarily for compatibility, but the Admin UI labels it as legacy. Managed operation uses publish + activate Agent Release.

## Acceptance

1. OpenAI and Grok model endpoints pass the same structured adapter contract.
2. Provider auth, rate limit, timeout, malformed output and upstream failures remain distinguishable.
3. Editing a source draft does not change a resolved published snapshot.
4. Runtime role permission is independent of model tool capability.
5. Retryable fallback follows release policy; non-retryable errors do not fallback.
6. Real local Admin API can create behavior, policy and release, activate it, and pin a new task.
7. Switching the default release leaves an existing task pinned and assigns the new release only to a new task.
8. Migration upgrades and downgrades `0020 ↔ 0021` cleanly on the active local UAT database.

## Rollback

Activate the prior published release for new tasks. Existing tasks already pinned to that or another release continue unchanged. If application rollback is required, stop API/Worker, downgrade `0021` to `0020`, deploy the previous revision, and restart. The downgrade is only appropriate after ensuring no task still references a managed release.
