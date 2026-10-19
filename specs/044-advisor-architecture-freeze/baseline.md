# Formal SPEC-038 behavior baseline / 2026-10-19

Source: origin/main 696a135. Baseline verified by inherited regression suite, not
by an invented model benchmark. New production dependency/readiness changes have
separate regression evidence in review.md.

| Capability | Current implementation | Required increment |
| --- | --- | --- |
| Typed accepted-turn patches, owner/revision/replay | SPEC-019/036/037 plus existing PostgreSQL cases | Preserve; add complete fact status/importance in M1 |
| Room facts: landlord/private bath/utilities/two-person pricing | Not symmetric in formal main | Selectively migrate 039 facts in M1; no profile dependency |
| Semantic mixed-language repair | SPEC-037 model/fallback tests | Preserve independent recovery and strict evidence |
| Internal retrieval | Existing search path and bounded workflow | Separate internal 50 from disclosed 3 in M2 |
| Next question | Existing consultation options use contextual/static field gaps | Candidate matrix and deterministic value planner in M2 |
| Full-brief recommendation | SPEC-038 permits sufficient same-turn context | Preserve; do not import mandatory 040 gate |
| Hard screen/unknown | Existing evidence screening, explicit preliminary states | Generalized per-criterion matrix/grouping M1/M3 |
| Priority ranking/explanations | Current score/policy and evidence decisions | Per-fact 3/2/1 importance and structured tradeoffs M3 |
| Snapshots | Existing immutable owner/revision snapshots | New contract/version/evidence fence and adapters M3 |
| Geo/POI | Existing 022 services; experiment 041 adds quality fixes | Source rights/complete snapshots/provenance M4 |
| Route worker/cache | Existing 023 task-scoped route runtime | Internal Top-N, full cache identity, budgets, fence M5 |
| Live transport | Not proven by baseline tests | Authorized real provider result and expiry evidence in M5 |

Golden manifest contains 23 acceptance cases. They remain explicitly pending
until the corresponding milestone produces executable and real-user-flow evidence.
The inherited suite does not imply all new golden assertions already pass.

Test setup failures observed and resolved during M0: isolated PostgreSQL initially
rejected Docker gateway connection; test host-auth was amended only in that new
container after inspecting its config. Existing rental/contact suites reject
arbitrary local port/name combinations by design; they were rerun in newly created
disposable databases on retained acceptance PostgreSQL, keeping the guards intact.
CORS regression expects localhost:3000; use that CI-equivalent test environment.
No product changes were made to bypass these failures.
