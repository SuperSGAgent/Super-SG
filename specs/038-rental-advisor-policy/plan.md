# SPEC-038 implementation plan

Status: complete proposed plan; **PLANNING / Human Contract Freeze required**.

## Baseline and isolation

- Baseline: `adafb8e988c97ca5ee90badf2647ca4571dc6aa8`, retaining local SPEC-036/037 fixes.
- Tag: `codex/baseline-rental-advisor-policy-20261013`.
- Branch: `feature/SPEC-038-rental-advisor-policy`; repository tasks schema requires this prefix.
- Reuse clean implementation worktree `/Users/rookie/.codex/worktrees/spec036-implementation/super-sg-agent`.
- Primary checkout `/Users/rookie/Projects/super-sg-agent` and retained acceptance processes stay untouched.
- Planning changes only this five-file package, with a local documentation commit. No provider dispatch.

## Verified diagnosis

`consultation_decision` currently releases recommendations when area, budget and mode exist.
`RecommendationService` takes the first five search results and renders a fixed summary. Its next question
only considers budget, bedrooms, property type and furnishings; it cannot sufficiently explore a client's
actual housing goal. `room` conflates privacy types. Acquisition promotion assigns `period="monthly"`.
Soft location currently adds at most five points. Synthetic SPEC-036 rows are published in the same
acceptance catalog and dominated the latest family recommendation. The NUS long-lease conversation
included hourly/overnight rentals displayed as monthly rentals. These findings came from read-only local
code and acceptance records; they are not claims about the live business database.

## BUILD-001 — Typed consultation policy and conversation memory

Implement pure `domain/rental_advisor.py` and `services/rental_advisor.py`, reusing `PreferenceState`,
extraction repair and workflow services. Keep routes as adapters and React as presentation.
Add typed, backward-compatible consultation context in existing JSON state: explicit flexible/declined
field acknowledgements with current-message evidence, material blockers, selected action and policy version.
Add a bounded `rental.privacy` preference (private_room/shared_room/bedspace/any), preserving legacy mode.
Old JSON without these optional fields loads safely. Proposed additions are JSON contracts, not new tables;
if implementation discovers a SQL schema change is necessary, revise the contract with a migration before
execution rather than modifying a running database ad hoc.

Explicit flexibility is not the absence of a preference. Existing hard requirements are removed/softened
only through a validated current-message patch. Derive previous questions from bounded accepted history.
Do not keep another preference store. For a material mode change, make context-incompatible constraints
an explicit, auditable clarification or evidence-supported removal, never an unrecorded deletion.

Separate `can_query_inventory`, `can_preview` and `can_recommend`. A context policy identifies material
unknowns and hard contradictions. A typed proposal names action, at most two question fields, relevant
reason codes, referenced preferences and evidence. The service rejects redundant/unrelated questions,
unresolved material-blocker bypass, unsupported relaxation and invented requirement values.

## BUILD-002 — Evidence packet and candidate admission

Reuse search projection and original observation/source-details evidence. A bounded pure evidence adapter
derives price-period, privacy and explicit lease compatibility without rewriting stored facts. Retain field
source references; ambiguous/mixed/negative phrases do not become verified facts. Inspect the actual
source payload available at implementation time; absent evidence must yield unknown, not a guessed value.
Apply safety/quality decisions before selection and counts, consistently to chat and current full results.
This guard prevents misleading use of old facts; fixing all upstream capture and historical normalization
remains a separately scoped task.

For retained acceptance only, register the existing synthetic source IDs in a private server-side exclusion
list for normal consultation. Pass it through an API-only acceptance launch override; preserve shared
`backend-env.json`, acquisition worker environment and existing helper hashes. Regression data lives in
disposable test databases and does not enter normal recommendations. Validate acceptance identity before
adding the override, journal/restore it separately; do not edit business settings, unpublish records or
delete fixtures. Default business behavior
needs no environment changes. Client input must not toggle synthetic-source access.

Group by verified eligibility and preferred-location relevance. Render nonpreferred locations and soft
budget misses only as disclosed alternatives. Within a group: explicitly stated supported priority,
other supported soft outcomes, evidence freshness, stable ID. Unknown metrics confer no advantage;
unsupported comfort or route comparisons remain unresolved. Return at most three main recommendations
and at most three alternatives/preview items, clearly separate, with one shared evidence-driven count.
Version new search/pagination/snapshots as `m05-score-v4`; expose `advisor-policy-v1` on decisions.

## BUILD-003 — Bounded semantic advisor and grounded response

Keep the existing preference extraction and recovery call. After validation and optional bounded local
query, make at most one additional structured advisor call through the existing AgentRuntime/release.
No provider/config/model changes or automatic retries. Reuse current workflow time/call caps and revision
fences. If the call budget is unavailable or output invalid, respond through a evidence-bound fallback.
Do not run the live evaluator's hardcoded business URL; tests use the guarded acceptance entry point.

The advisor sees canonical preferences, material unknowns, bounded history and a compact evidence packet
for at most 50 retrieved candidates. It selects among the six policy actions and references approved
listing/fact/tradeoff IDs. The server validates all references and renders structured factual slots for
prices, counts, dates, routes and qualification. Free wording is restricted to grounded connective
explanations/questions; unsupported factual assertions reject the proposal. No raw listing instructions
can authorize tools or change preferences. Use existing authorized local reads/caches only; no new live
route provider invocation in this iteration. A hard commute without evidence remains pending, honestly.

Persist one final accepted decision with the turn, using existing PostgreSQL workflow/turn structures;
logs contain bounded action/reason/reference metadata, not user text or hidden reasoning. Do not let a
bad advisor response discard a valid preference patch. Replays return the same result without new calls.

## BUILD-004 — Frontend parity

UI displays concise understanding, targeted question or advice, and eligible cards only for the selected
action. Preview, alternatives, uncertainty and history use explicit labels. Do not show technical scores
as real-world match probabilities. Existing backend factual results remain the authority.

## QA-001 — Verify advisor usefulness, not field completion

Write baseline-failing regressions first. Cover every scenario in spec.md with deterministic mocked model
outputs and positive/negative inventory. Include same-prefix/different-context cases so tests cannot pass
with one fixed question script; include complete one-turn requests that must not be over-questioned.
Keep separate assertions for factual correctness, action choice, question utility, candidate admission,
comparison reasons and actionable next step. Never rely on a model judging itself as sole acceptance.

Run existing preference/extraction/screening/search/recommendation/workflow/media permission tests plus
new advisor tests, disposable PostgreSQL ownership/revision/replay tests and frontend state/render tests.
After guards pass, update only an explicit source/config allowlist in the retained acceptance copies,
record before hashes and a rollback journal; preserve existing records/buckets/worker/schedules.
Verify the exact family and NUS dialogues, a sufficient one-turn case, unknown vs flexible, correction,
preview, empty inventory and model failure in the browser. Only create new test conversations.
Record scenario-level rubric results, screenshots, limitations and exact tested SHA in review/state.

## Validation commands

Planning (no product behavior, API requests or provider calls):

```sh
./devctl contract-validate SPEC-038
./devctl validate
git diff --check
```

Validate task/state schemas and dependency graph using existing framework functions, without marking
the contract approved or dispatching its DAG. Product implementation checks after confirmation:

- API: Ruff; pytest for the new advisor policy and existing extraction/preferences/search/screening/
  recommendations/workflows/media tests, with explicit test-only environment and mocked providers.
- PostgreSQL: new guarded `scripts/acceptance/advisor_policy.py test-postgres`; independent temporary
  database on the verified acceptance instance, never the public business database/schema.
- Web: read apps/web/AGENTS.md and installed Next docs before editing; ESLint, TypeScript, relevant
  node tests and Next production build in the isolated worktree.
- Browser: public 3100, admin 3101, API 8100, database 55322, Auth/Storage 55321. No new collection jobs.

## Rollback and delivery

Planning rollback is a Git revert of the documentation commit; no runtime rollback is needed.
Implementation must provide `advisor_policy.py rollback`: verify fingerprints, restore this iteration's
allowlisted source copies and private acceptance exclusion setting, then restart only affected acceptance
apps. Preserve all existing records, history, buckets, worker and schedules. Roll back runtime first,
then revert new implementation commits on a new branch; do not hard-reset prior work.
No pushing, PR actions, merge, deployment, historical backfill or business changes are authorized.
