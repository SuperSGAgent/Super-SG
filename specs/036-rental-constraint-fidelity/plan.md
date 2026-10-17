# SPEC-036 Implementation Plan

Status: contract package prepared for Human review. The executable DAG is complete; implementation
remains blocked by the pending user confirmation recorded in state.json.

## Baseline and repository checks

- Latest fetched main: `3802d86722ca064c157837757dab24816cc11df5` (merged PR #109).
- Initial checkout `codex/merge-acceptance-20261011` was clean; its tree matched main.
- Annotated pre-edit tag: `codex/baseline-rental-constraint-fidelity-20261011`.
- Integration branch: `feature/SPEC-036-rental-constraint-fidelity`, created from that main commit.
  The repository's executable tasks schema requires `feature/SPEC-NNN-...`; no framework edit was
  made to accommodate the default Codex branch prefix. The branch has no push upstream.
- Read root AGENTS.md, apps/web/AGENTS.md, SPEC-019/021/022/023/024/035 and current evidence/search
  code. Read relevant installed Next.js documentation before any later frontend code edit.
- README role/version prose differs from checked-in .ai policy; validators/config are authoritative
  for framework execution. Do not revise framework policy or dispatch a provider during planning.

## Diagnosis and design choices

1. `services/rental_search.py` currently omits MRT/commute preferences, maps every location strength
   to the same hard filter, and recognizes only a small English furnishing vocabulary.
2. `services/search.py` already supports typed unsupported screening decisions, unknown eligibility,
   SQL hard-fact filters, a shared Singapore location resolver, pre-pagination ranking and cursors.
3. `services/recommendations.py` derives confirmed/pending groups from that eligibility. Fix the
   search boundary before slicing rather than relabeling a handful of frontend cards.
4. Existing route evidence has destination/time/mode/geo/revision/privacy semantics. Binding it to a
   broad natural-language preference is a separate capability. This repair deliberately carries hard
   transit as unresolved; it does not invent verification, query external providers, or restore #62's
   policy of dropping every unknown candidate. Users can still inspect reference routes.
5. The new score version is necessary because soft-location weighting changes ordering. Existing
   budget, dates and other criterion rules stay unchanged. Additive API fields have safe defaults.

## Proposed implementation

### BUILD-001 — Constraint translation and normalization

- Add a small pure backend furnishing normalizer (for example `domain/furnishing.py`) returning a
  bounded accepted-status tuple or unresolved outcome; exact aliases are frozen in INV-007.
- Keep `PreferenceState` field names and persisted values unchanged. The canonical furnishing set
  is a derived query value, never a bulk edit to user preferences or listing observations.
- Extend the preference-to-search translation to include soft locations separately and explicit
  unsupported MRT/commute/hard-unknown-furnishing criteria. Reuse screening's conservative unknown
  path. Stable criterion IDs link reasons back to the original field without exposing private text.
- Add compatible typed `soft_locations` (empty by default) and bounded unresolved-requirement metadata
  only as needed. Legacy explicit `locations` remain hard. Anonymous/free-form search cannot claim
  verified private routes or bypass any existing authentication boundary.
- Reuse the same normalizer for supported compatibility search requests; browser code transports
  original values and strength rather than maintaining its own permissive furnishing rules.
- Update model guidance and evidence-only fallback for the scoped location-strength/furnishing phrases.
  Preserve negation, cancellation, multilingual literal evidence and existing unparsed feedback.
- First reproduce the three diagnosed defects on the baseline in isolated deterministic regression
  tests. Then make those same assertions pass; include unknown/cancelled/ambiguous negative cases.

### BUILD-002 — Eligibility, ranking, explanation and compatibility

- Resolve hard and soft locations separately using the current resolver. Only hard resolution feeds
  SQL WHERE; ambiguous soft location contributes a disclosure, not an empty result or inferred area.
- Evaluate all requested criteria before pagination; unsupported hard transit and unknown furnishing
  yield `needs_confirmation`. Derive score, missing evidence and reasons from the same decisions.
- Implement the frozen soft-location formula in INV-005; no stacking aliases, no bonus for ambiguity,
  and eligibility remains the first ordering dimension. Bump score version to `m05-score-v2` and include
  that constant in cursor request fingerprints. Preserve the existing screening rule version unless
  a compatible version increment is required; do not widen supported business rules.
- Keep recommendation grouping/summary and search counts consistent. Explain pending reasons by
  field, not just a generic “unknown”. Existing route summaries do not override unresolved decisions.
- Preserve route/media ownership and fact boundaries, and add tests that no provider calls occur.

### BUILD-003 — UI parity and restored historical results

- Update transport types and compatibility request construction to use the backend contract. The
  authenticated authoritative path remains `PreferenceState -> backend search -> recommendation`.
- Chat and full results render the server's group, reasons and score version. Unknown transit and
  furnishing have visible explanations; soft-location nonmatches stay visible without match claims.
- A restored v1 recommendation is labeled historical and cannot display the current confirmed badge.
  Use the existing version field and an explicit re-match action/user turn; do not silently replay
  the model or mutate persisted history. Stored idempotent responses are not rewritten.
- Retain the current question/readiness gate, task history, media behavior and admin entry.

### QA-001 — Isolated verification and local delivery

- Use synthetic fixtures; no copying real users, contacts, private destinations or business listings.
- Pure tests run with an in-memory database URL/mocks and no provider calls. PostgreSQL integration
  uses a disposable test DB reached only through an explicitly verified acceptance connection.
- Existing retained acceptance identity: database `127.0.0.1:55322/postgres`, Auth/Storage
  `127.0.0.1:55321`, web `3100`, admin `3101`, API `8100`. Reuse private test buckets; no bucket edits.
  Verify the existing environment guards before future fixture writes/runtime synchronization.
- If acceptance synchronization needs a helper, add a dedicated guarded script with explicit file
  allowlist, before-hashes, rollback journal and source SHA. Do not reuse broad setup/provisioning that
  could reset existing test data or enable schedules. Preserve the user's current acceptance records.
- Browser cases: hard MRT/commute -> pending; soft Toa Payoh -> alternatives retained; hard furnished
  Chinese -> partial/unfurnished excluded; unknown furnishings -> pending/clarification; refresh
  historical v1 -> explicit historical notice; current v2 -> consistent chat/full-result counts.
- Record scenario evidence, local test/lint/build outcomes, runtime identity, limitations and rollback
  in review.md/state.json. Finish with local Git commits. No push, PR merge/close/comment or deployment
  is authorized by this package. A later #62 disposition must acknowledge remaining out-of-scope gaps.

## Deterministic validation commands (after approval and implementation)

Run from the stated directory with test-only variables; never source the business `.env`.

```sh
# repository root: contract/framework checks, no provider dispatch
./devctl contract-validate SPEC-036
./devctl validate
npm run framework:qualify

# apps/api: test process configuration must be supplied explicitly
.venv/bin/ruff check src tests
APP_ENV=test DATABASE_URL='sqlite+pysqlite:///:memory:' FRONTEND_ORIGIN=http://127.0.0.1:3100 .venv/bin/pytest -q tests/test_rental_constraint_fidelity.py tests/test_screening.py tests/test_authoritative_preferences.py tests/test_listing_search_api.py tests/test_progressive_recommendations.py tests/test_rental_extraction_repair.py tests/test_rental_chat_consistency.py tests/test_commute_routes.py

# apps/web: source/type/render verification
npm run lint
npx tsc --noEmit
node --test src/lib/*.test.mjs
npm run build
```

Run new PostgreSQL recall/pagination/ownership tests separately, after validating the disposable DB
identity and new test harness. Record exact commands and fixture boundaries rather than silently using
the existing business DB. A browser smoke result is additional evidence, not a substitute for API/domain
regressions. Planning performs contract/schema/DAG/framework checks only; product tests/builds await code.

## Task DAG and scope

`BUILD-001 -> BUILD-002 -> BUILD-003 -> QA-001`. Risk R2: loss of requirement semantics / incorrect
recommendation confidence. Tasks.yaml contains the executable file scopes and guarded review points.
Task implementation uses isolated worktrees per repository rules after confirmation. Any necessary
database schema change or scope expansion returns for contract review; it is not implicit permission.

## Rollback

- Planning only: revert its documentation commit to withdraw the proposal; the baseline tag is retained.
- Future implementation: record each commit and revert in reverse dependency order on a fresh branch;
  do not reset hard, force-push or alter main to remove history.
- Roll back only the isolated acceptance runtime from its guarded before-file journal and restart only
  its named services. Git rollback alone does not roll back a running copied acceptance app.
- No historical backfill or schema change is planned, so no destructive DB rollback is needed. Preserve
  all test/user records. Any synthetic fixture cleanup is separately bounded and is not automatic.
- Old software may again misclassify these constraints; suppress/stop the affected acceptance UI if
  rollback is needed rather than claiming the old recommendation behavior is fixed.
