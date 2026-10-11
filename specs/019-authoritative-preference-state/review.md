# SPEC-019 — Rental extraction repair (2026-10-11)

## Authorization and scope

The user explicitly approved the four diagnostic recommendations in this chat:
complete model field/type constraints and sanitized validation diagnostics; reuse the
area catalog in conservative fallback with household/bedroom counts and flexible
budgets; disclose parsing failures without repeating an unanswered template; cover
the screenshot conversation with regression tests and isolated browser acceptance.
This is a bounded repair under SPEC-019, informed by SPEC-006's explicit-evidence,
hard/soft and privacy rules and SPEC-024's evidence-bound recommendations. It does
not change the existing search-readiness policy or rewrite frozen historical specs.

- Clean starting commit: `aaffdc2` (includes the accepted vision repair).
- Baseline tag: `codex/baseline-rental-preference-repair-20261011`.
- Independent branch: `codex/fix-rental-preference-extraction`.
- Root and web AGENTS.md and installed Next.js client-component guidance read.

## Implementation plan

1. Describe all closed preference value types to the model, including enum values,
   bounds and current-message provenance. Preserve strict server validation; make
   failures diagnosable by bounded paths/reason codes without logging user/model
   content, secrets, provider bodies or hidden reasoning.
2. Extend the deterministic fallback only for explicit, unambiguous literals.
   Reuse the controlled area catalog. Ambiguous/negative/range inputs must not be
   silently changed into positive hard conditions. Around/approximate budgets are
   soft; explicit caps are hard. No extra provider retries or new infrastructure.
3. Persist a bounded extraction status and user-facing explanation in the existing
   accepted response. Preserve warnings after replay/reload and recommendation
   wording. Unparsed turns explain the failure instead of repeating the generic
   missing-location question; valid existing requirements remain intact.
4. Run unit, real disposable-PostgreSQL API, frontend lint/tests/build and retained
   isolated browser acceptance. Update only exact source files in the acceptance
   runtime with hash-checked backup/rollback; preserve model and environment config.

No migrations, business DB/bucket/config mutations, historical task repairs,
description backfills, workers, deployment, push, merge or next optimization item.
Only new labeled acceptance tasks may be created. Existing SPEC-034/035 and vision
acceptance data remain available. Local verification is not remote CI or independent
review; no DONE/merge status is claimed.

## Verification and rollback

| Check | Result |
| --- | --- |
| Related backend/domain/API/PostgreSQL tests | 232 passed; disposable database on acceptance port 55322, dropped in finally |
| Acceptance updater and previous vision updater tests | 10 passed |
| All web regressions, including extraction feedback | 125 passed |
| Ruff / changed Python formatting / ESLint | PASS |
| TypeScript / Next.js production build | PASS, 14 static pages |
| Framework qualification | 42 passed |
| Real qwen-plus browser conversation | Three original screenshot messages accepted without fallback; location recorded on turn 2, repeat proceeds to search |
| Browser fault fixture | Five marked turns: rules warning, grounded search, repeated location, unparsed message, bounded repeat handling; reload preserves warnings and values |
| Runtime rollback and reapplication | Executed with exact source before-images; configuration and model settings preserved |

Backend selection: rental extraction/fallback/consistency, authoritative preferences,
LLM adapter/releases/profiles, workflows/recommendations/rollouts, user task/auth
services and APIs, owner listing domain/PostgreSQL, and media analysis. No tests use
business port 54322. Existing Starlette TestClient and Alembic path-separator warnings
remain; no failures or skips. Development checks caught a missing frontend response
field declaration, outdated feedback assertion and lint issues; final results above
are after corrections.

### Delivered behavior

- All closed preference fields have field-dependent JSON value types, enum choices,
  bounds and current-message guidance in the rental model context. Server validation
  remains authoritative; invalid numeric values, extra envelope fields, malformed
  envelopes and output truncation fail closed.
- Logs/events record bounded schema paths, whitelisted preference fields and static
  failure reasons. Unknown property names, input values, evidence, provider text and
  exception contents are not logged. Provenance rejection distinguishes wrong
  message ID, ungrounded evidence/profile, missing cancellation and stale revision.
- Literal fallback reuses the controlled area catalog; counts, family wording and
  soft versus explicit-cap budgets retain current-message evidence. Negative,
  alternative, range, ambiguous HDB room-count and overlong budget clauses are not
  converted into positive confirmed values. No additional model retry was added.
- Responses persist model/rules/unparsed status. Rule-based replies disclose the
  failure, including after backend recommendation wording replaces the initial
  reply. Repeated unparsed turns preserve confirmed values and stop the generic
  question loop. A soft budget projects as “预算参考 / 约 …（可浮动）”.
- The frontend preserves the server warning and does not label deterministic
  fallback wording as a normal qwen-plus answer. Authoritative turn reload and
  identical-request replay preserve feedback.

### Acceptance evidence and limits

The retained environment remains at `http://127.0.0.1:3100/rentals` with API 8100,
Supabase 55321/55322 and existing test accounts/private buckets. No production
configuration/model default was changed. Only new test tasks are created and labeled;
old tasks are not reinterpreted or backfilled in the database. Current test inventory
has no match for the requested hard conditions, so the UI reports no match honestly.
This is extraction/recovery acceptance, not proof of matching inventory coverage.

A temporary process-local model fixture in the external acceptance directory returned
malformed JSON only for messages explicitly prefixed with `【验收降级】`. It exercised
the real adapter, routes, database, Auth and UI; it was then stopped and the normal API
entry point restored. No fault hook is shipped in application code or persisted in
backend configuration. Normal qwen-plus and fixture evidence are reported separately.
The initial normal task predated the explicit family-example prompt refinement; the
final normal task records profile=family as well as all five requested fields.

Evidence stays outside Git: `rental-verification.json`, `rental-model-success.png`,
`rental-fallback-warning.png`, `logs/rental-repair-tests.log`, `logs/rental-web-tests.log`,
`logs/rental-web-lint.log`, `logs/rental-web-build.log`, `logs/rental-framework.log`, and
`logs/rental-browser-fault.log`. The acceptance runbook includes operator steps.

### Rollback

Before reverting this repair commit, run:

```sh
apps/api/.venv/bin/python scripts/acceptance/rental_update.py rollback
git revert <rental-repair-commit>
```

The first command restores exact files under the external acceptance root and restarts
only its applications. It refuses unknown runtime/config/backup changes. It does not
write database/Storage or remove test history, and it preserves the earlier vision
repair and qwen3-vl-plus setting. Git revert alone cannot change the external runtime.
The baseline is `codex/baseline-rental-preference-repair-20261011` → `aaffdc2`.
No push, merge, deployment, next item or independent review/remote CI claim.
