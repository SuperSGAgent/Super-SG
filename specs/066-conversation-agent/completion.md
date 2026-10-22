# SPEC-066 implementation and admission evidence

Status: implementation candidate; **not production-qualified or deployed**.

## Scope

One bounded model-led rental adviser replaces the questionnaire/semantic-repair
authority only for explicitly opted-in releases. Domain DTOs, context loading,
business tool contracts, provider transports, request-local staging and atomic
commit remain separate modules. JSON and native transports use the same named
business inputs and canonical reducer. No new infrastructure or dependency.

Database, inventory/media, acquisition, authentication, existing geography/route
services, historical records and default model are preserved. No migration.
Model weights are not trained or modified. No contact, payment or booking.

## Local engineering gates

- Complete Backend: **1,445 passed**, including actual PostgreSQL atomicity,
  invalid updates, provider failure, task/owner fences, replay, current-search
  binding and context reset/history retention.
- Contacts PostgreSQL: **7 passed** in its separate test database.
- Web: **156 passed**; ESLint and Next.js production build passed.
- Ruff passed; framework tests **89 passed**, qualification **42 passed**, and
  SPEC-001 dry-run passed. A dry-run is not an implementation or merge approval.
- Production Python/Web dependency audits reported no known vulnerabilities.
- Isolated fixture bearer tokens and anonymous requests received **401** from
  the actual admin profile endpoint on both normal and isolated servers.
- Genuine password-session login on the isolated webpage reached the admin model
  profile endpoint (**200**); this is separate from signed fixture/API evidence.
- Final genuine-password webpage journey: all three first submissions returned 200
  and valid model-authored replies; displayed replies equal persisted replies. School,
  budget, utilities indifference and later 30-minute goal matched actual tool inputs.
- Exact original-ID replay: preference revision38, turn sequence38 and workflow event
  count20 unchanged; no additional model execution. Anonymous/fixture denials above
  and complete PostgreSQL owner/lease tests remain separate evidence.
- Desktop and 390px views had no horizontal overflow. Browser page errors empty;
  the last three first-submit chat requests were 200 (older development409 retained).

## Evidence progression and limits

Earlier JSON/native/generic-patch Qwen first submissions failed and remain preserved.
Changing the transport alone did not qualify the model. On the common development
set, legacy Qwen passed 13/15 subset checks while the new business-wire candidate
passed only 6/15 in one run. This is NOT evidence for globally enabling the new
engine on Qwen. The ordinary default remains legacy.

Stronger-model development used the existing authorized personal ChatGPT OAuth,
the original one owner/task ID, a complete-inventory isolated database, and staged
immutable release copies. It did not expand scope, change the default, use an API
key, recharge, or activate a production release. Fixture-signed API principals are
explicitly **not** genuine password/browser acceptance.

The second held-out set was frozen before its first submission, with source hashes
for 163 API Python files. Five three-turn journeys cover school interruptions,
whole-unit household/bedroom floors, pet/cooking requirements, bathroom preference,
quiet-vs-transit priority, budget corrections and relative month changes. Five
explicit reset setup turns are separately recorded; history is retained.

- **15/15** first scored turns: HTTP 200, valid final answers, preset subset checks.
- **0/15** turns needed transport/schema/final-output correction in this set.
- Additional full-state checks confirmed no invented residence/MRT/utility hard
  filters, bathroom softness, preserved household/bedroom bounds, and May2027 to
  June2027 correction without adopting SMU as a destination.
- Scored turns: **42 model calls / 229,129 reported tokens**.
- Setup turns: **5 / 61,022 reported tokens**, not omitted from accounting.
- Observed scored latency: minimum **11.016s**, median **22.082s**, P95/max **41.185s**.
- The existing **15s P95 production gate fails**. It was not relaxed.

Subset assertions do not establish general intelligence, complete factual entailment
or a production SLA. Replies/searches distinguish observed source reports from unknown
capacity, pets, noise, exact availability and routes. Source IDs prove retrieval
identity, not independent truth. No numerical journey estimate is fabricated.

A same-model legacy GPT development control also retained stale unrelated discussion
in its first summary and returned HTTP500 on the following NUS location interruption.
The control uses the legacy single-step policy versus the candidate bounded loop;
do not attribute all differences to architecture or hide the extra model calls.

## Professional evidence handoff

The real webpage preserved the existing rough-commute panel without requiring a
transport form. A separately frozen synthetic QA choice selected 40 Stamford Road,
SMU Connexion; it is not an inferred claim about the real renter's chosen entrance.
The dedicated worker entrypoint was executed for at most ten queued items with the
task provider budget2. Ledger: **one succeeded OneMap provider call, 1,109ms**.
One route returned **3,340 seconds /55.7 minutes**, rendered as roughly60minutes;
it does **not** satisfy the saved30-minute goal. Nine candidates without precise
origin evidence failed explicitly, without invented routes. Query time, timezone,
reference assumptions and route legs remain visible. No continuous worker was added.

## Remaining admission work

- The adviser currently has no new autonomous verified route-read tool: the existing
  UI/worker handoff above is tested, not an autonomous end-to-end route-agent claim.
- Optimize model-call/context/output costs without weakening grounding, then freeze
  another independent set if a repaired case influences the candidate.
- Cross-engine canary/shadow needs full-turn accounting and write-free semantics;
  extraction-only shadow metrics cannot qualify this controller.
- Obtain final-head CI on a protected PR. Do not merge/activate a production switch
  merely because unit tests or this small conversational set passed.

## Data preservation

Normal 3300/8300 remains on main `816b0d6`, migration `20261022_0047`. Read-only
checkpoint: 228 listings, 213 published/searchable listings, 516 media records,
14 acquisition jobs, 882 acquired items, 1,068 revisions and 22 existing tasks;
all pre-existing preference-state hashes unchanged. No normal service restart,
data move or permission change is claimed by this candidate.

Raw inputs, first responses, provider/validation events, actual tool executions,
committed state and source manifests stay in the private SPEC-066 evidence directory;
credentials and original private task identifiers are not committed to the repository.
