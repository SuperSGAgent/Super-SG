# SPEC100 verification

## Actual feedback

Read-only inspection of the reviewer's SMU / approximately SGD1400 / one-person
conversation found provisional cards shown before commute preferences were
resolved, with a pet question associated with different candidate advertisements.
Original user turns were preserved; all replays used separate acceptance tasks.

Further real-model replays exposed two additional continuity defects: budget
paraphrase rejected as an advertisement price, and a sparse housing request
classified only as preference storage. These failures remain in private evidence;
they are not counted as passing acceptance.

## Changes verified

- Conditional near-destination consultation over current read candidate families:
  clarify mode and acceptable duration before tenant restrictions; no repeated
  accepted/declined questions, no invented travel time or property fact.
- Personal clarification emits a question without provisional recommendation
  cards. Explicit source browsing retains its separate authority.
- Waiting for an answer stops further detail/route work.
- Missing route evidence stays unknown in screening/ranking but does not become
  an advertisement prerequisite that prevents measuring the route. Measured
  over-limit evidence still excludes. Semantic revision r17 fences old verdicts.
- Canonical next intake question survives optional draft budget wording.
- Model task recognition is separate from server execution readiness.

## Automated evidence

805 tests passed, exit 0, 67.82 seconds. Includes JSON/native multi-turn and cold
continuation, preference persistence, question replay, pause/damaged-question
controls, explicit source browsing, historical assessment invalidation, unknown
versus measured route evidence, and no premature cards. Ruff across API source
and tests and git diff --check passed. Existing Starlette/httpx deprecation warning
remains. Backend only; no database migration or frontend build change.

Runner log:
`~/.local/share/super-sg-system-repair-20261101/codex-system-096-v1/feedback-100-v8.log`
SHA256: `cfa9099d2dbf4c31f9910ab71b4aa9691a20bb62db7cd401ac205487e48a670c`.

## Real-model evidence and limits

`~/.local/share/super-sg-feedback-20261106/candidate-6/` contains five real-model
turns, immutable-source manifest, owned database exports, and business assertions.
The original three user messages were followed by synthetic acceptance answers
accepting public transport and a hard 30-minute ceiling. Eleven read candidate
families supplied area leads. Mode and duration questions were delivered and
persisted; three searches used current accepted preferences. No premature cards,
no route calls while waiting for an answer, and no commute-as-ad-source gap.
Replies and state matched cold database restoration.

This passes the reported consultation/continuity regression, NOT full rental
recommendation acceptance. Tenant answers, source applicability and measured
routes still matter. The configured OneMap token is expired; no full commute
success or current vacancy is claimed. Earlier candidate failures are retained.
Deployment and repeat acceptance evidence live beside the candidate folders.

Follow-up scope expansion: eligible nearby candidates now trigger the same
commute consultation, and tenant questions state the affected advertisement
count. Added a four-eligible-candidate regression. Final follow-up suite:
806 passed, 70.36 seconds, exit 0; Ruff and diff checks passed.
Evidence: `feedback-100-v9.log` alongside the preceding runner outputs;
SHA256 `d8f1000d780645e5845467950891f3966962d34612b4c658de9794ff49ac6fcd`.
