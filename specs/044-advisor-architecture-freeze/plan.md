# Ordered delivery plan

M0 / SPEC-044: freeze contracts, migration map, golden baseline; active migration
chain/readiness/security gates. No customer recommendation policy change.

M1 / next independent SPEC: PreferenceFact and symmetric fields, evidence-bound
patches, CandidateEvaluation/grouping; backend comparison before UI policy change.
M2 / next SPEC: 50-candidate retrieval, aggregate matrix, deterministic question
planner, conditional confirmation and corrections/no-stock behavior.
M3 / next SPEC: importance/ranking, explanations/versioned snapshots, Phase A UAT.
M4 / next SPEC: authorized-source baseline, exact/coarse geo, POI snapshots/Admin.
M5 / next SPEC: task-private Top-N routes, time consent, fence/cache/budgets and live UAT.
M6 / next SPEC: integrated real inventory journeys and measured quality/latency/cost.

Each milestone has its own tests/evidence and protected PR. Do not batch M1–M6 in
this PR. Run full backend/Ruff, all Web regression tests, ESLint/build and
framework/qualification. PostgreSQL uses a new disposable database, never existing
acceptance or business schemas. Both public/extension schemas must pass where
extension operations change. M0 migration graph roundtrip validates both layouts.
Actual Chrome clicks/network/error/390px checks and formal-main service verification
remain required release evidence; no visual-change exemption is inferred here.

Before final service switch inventory current process cwd/PIDs and DB revisions.
Preserve launch agents/config and business checkout local work. Keep rollback SHA,
restart only affected services, and verify health/readiness/CORS and current source.
M5 live route is blocked if no authorized working credential exists; never substitute
mocks and call it complete. No spend or new paid service is authorized.
