# SPEC-018 Completion Review

## Delivered

- Provider-specific HTTP and response handling moved behind `LLMAdapter` and `AgentRuntime`.
- Structured and text generation share bounded inputs, normalized usage, stable errors and one retry policy.
- OpenAI and Grok profiles satisfy the same adapter contract; capabilities are declared independently from business roles.
- Behavior and policy profiles are immutable named versions. `AgentRelease` snapshots model, fallback, behavior, policy, protocol and qualification evidence.
- The active release is resolved once per request. New tasks pin the current default; old tasks do not silently migrate; explicit migration takes effect on the next turn and is audited.
- Fallback occurs only for retryable codes allowed by the release policy and only across matching data-egress policies.
- Remote model endpoints are host-allowlisted, `local_only` requires loopback, and only backend environment-variable references are stored.
- Admin Models now manages model capabilities, behavior versions, policy versions, release publication/default selection, explicit task migration and recent release activity.
- Environment configuration and legacy active profiles remain compatibility paths while no managed release is assigned.

## Local Evidence

- Adapter/error/release contracts: included in the backend suite.
- Backend: `285 passed`; Ruff passed.
- Web: `59 passed`; ESLint `0` errors with four pre-existing `<img>` warnings; production build passed.
- Framework: `89 passed`; qualification `42 passed`; SPEC-001 dry-run passed.
- Migration round trip on the active UAT database: `20260913_0020 -> 20260913_0021 -> 20260913_0020 -> 20260913_0021`.
- Real local Admin API proved profile, behavior, policy and qualified release creation, activation and task pinning.
- Real database switch proof: an existing task stayed on release A after default changed to B, while a newly created task pinned B.
- Temporary model/release/task proof records were removed. Four pre-existing tasks remain; listing and acquisition data remain empty after the user-authorized reset.
- Environment-default Super intent and rental chat remained operational after route migration.
- After the final restart, API health, Admin Models and Rentals returned `200`; both approved local CORS origins returned `200`; all five protected model/release read endpoints returned `200` with a short-lived local admin proof token.

## LiteLLM Preflight

LiteLLM is not installed. The current production surface is three OpenAI-compatible chat calls, while Super SG already owns model configuration, release control and audit. Adding LiteLLM or its proxy now would duplicate control planes and expand dependencies without removing a required business validation layer. The internal adapter is deliberately narrow so a future official or LiteLLM-backed adapter can be added without changing routes or release semantics.

## Compatibility and Rollback

- Default changes affect new tasks only.
- Existing tasks with no managed pin keep the legacy/environment path and are not silently adopted by a later default.
- Roll back new work by activating the prior published release.
- Application/schema rollback requires ensuring no task references a managed release, stopping API/Worker, downgrading `0021` to `0020`, deploying the prior revision and restarting services.

## Deferred by Design

Authoritative preference patches, idempotent turn storage, workflow events, tool execution, PostGIS matching, POI, commute and progressive recommendation belong to M03-M08. M02 does not move those responsibilities into prompts or model profiles.
