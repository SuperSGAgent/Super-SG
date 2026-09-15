# SPEC-026 — Integrated evaluation, rollout and formal delivery

## Scope

Close the M00–M10 delivery chain with a server-authoritative release path from offline evaluation to an explicitly authorized shadow, deterministic canary, production observation and formal activation. M10 does not add new recommendation, route or acquisition behavior.

## Invariants

- A fresh staged Agent Release cannot become active through the legacy activation endpoint. It must have a latest passing offline evaluation and complete `shadow → canary → production → completed` without skipping a gate.
- At most one rollout is running. Every rollout names one staged target, one active baseline, exact authorized task IDs, percentages, minimum samples, actor and reason.
- Shadow and canary assignment is a stable SHA-256 bucket of rollout ID plus task ID. Task pins always win and a rollout never mutates them.
- Shadow receives only traffic from the explicit task scope. Its output is discarded and cannot alter preferences, workflow state, recommendations or the user response.
- Shadow calls use the same provider egress controls and monthly budget as normal calls. Only privacy-bounded metrics are stored: release/model, success, schema/tool outcome, safety flags, latency, token usage and error code. Raw messages, prompts and outputs are excluded.
- Canary output may be served only inside the authorized task scope and configured percentage. All other traffic remains on the baseline.
- Each online gate requires at least 10 observations, success and structured success ≥98%, tool success ≥95%, zero hard-condition violations, zero unsupported claims and P95 latency ≤15 seconds.
- The server records the actual Git SHA, active Alembic revisions and provider. These values are not accepted from the browser.
- Rollback restores the baseline Release and stages the target. It never rolls back tasks, preferences, listings, shortlists, acquisition evidence or user data.
- Release, rollout and emergency-control actions require `admin:release`; UI visibility never substitutes for API authorization.

## CI and target environment

- Backend CI uses `postgis/postgis:16-3.5`, not bare PostgreSQL.
- The active UAT chain must complete `0028 → 0029 → 0028 → 0029` and remain at `20260915_0029` after validation.
- Local delivery runs the full Backend, Web, Framework and Qualification suites plus Chrome desktop/390px interaction checks from a fresh console baseline.

## Rollback

Use the rollout rollback endpoint first when a campaign is running or completed. For application rollback, stop affected services, deploy the prior application SHA and explicitly downgrade the verified active Alembic chain to `20260915_0028`. M10 tables are removed; user and listing data remain unchanged.
