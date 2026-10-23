# SPEC069 implementation and acceptance evidence

## Controller retirement

User4372 real ordinary-task request: Qwen-plus emitted only room-rental extraction;
legacy keyword matching treated “哪里租房便宜” as a place-location query. The extracted
place was empty, no `places.lookup` ran, but a deterministic lookup-failure renderer
replaced the actual housing consultation. Original request/reply/proposal/recovery/
state/tool evidence retained privately; no historical user conversation rewritten.

Current isolation changes:
- Remove the legacy/extraction branch from authoritative rental-chat. All current
  requests call `run_conversation_turn`, including environment-default Qwen tasks.
  No release flag or retired global switch can resurrect the old controller.
- Remove the stateless controller, keyword constraint-restoration helper, legacy
  `run_advisor_turn`, and the unused location-intent/failure-renderer functions.
  Messages-only old clients receive410 with required task-based fields, without
  implicit task creation, model calls or writes. Partial modern requests remain422.
- Preserve source alias expansion for OneMap, typed tools, scope/ownership,
  original revision/lease fences, atomic commit, replay and failed-turn evidence.
- Model/release selection and personal membership authorization remain independent.
  New default conversation policy is bounded4model/4tool calls, compact schema,
  always-reviewed answers and existing scoped commute tool; no provider/model change.
  Admin cannot create a new legacy-engine policy. Historical snapshots stay immutable.
- Extraction-only rollout qualification is not full-turn admission. Active such
  rollouts fail explicitly before execution instead of silently running old shadow
  extraction or recording invented full-turn measurements.
- Add missing typed `ranking_priority` contract (existing canonical price/comfort/
  commute/flexible), always soft; qualitative access remains original user context,
  not an invented MRT/area/minute filter. No keyword extraction added.
- Apply listing exclusions inside the search query, not after paging/ranking: counts
  and returned candidates now consistently exclude rejected listings.
- Source eligibility is not overall fit. Planner/reviewer contract requires source
  party/rent-basis conflicts and unknowns to remain visible. Blank place tool names
  fail typed validation before provider access, independently of intent recognition.

## Retained components are not a second chat route

`choose_decision` remains a pure snapshot/ranking projection for asynchronous route
completion; it has no chat entry/model call or turn commit. Preference persistence
and historical-format types still support non-chat APIs and stored audit records.
They are not a fallback semantic writer for the unified controller. Database,
listings, historical replies, source evidence and credentials are not deleted.

## Test migration (not test suppression)

Retired HTTP tests asserted automatic regex reconstruction after malformed or
incomplete model extraction, and stateless UI-constraint restoration. Those contracts
conflict with the user's requested single semantic controller. They are replaced by:
- real-PG ordinary requests reach the agent even when the old switch is false;
- malformed/timeout/upstream failures preserve needs and fail explicitly, replay
  does not retry generation; model and final-commit internal errors rollback and
  allow an intentional same-ID retry; stale lease cannot fail a newer owner;
- typed school→budget/commute state persists atomically, strength retained, replay
  does not duplicate turns; genuine typed place tools preserve original school,
  ambiguous/unique/provider-failed results and exact-ID replay are checked;
- modern rematch excludes existing rejected listings before counting; failed
  preview generation never guesses new preferences or fakes a successful search.
Shared isolated PG/auth fixtures moved to a neutral support module. No test skipped.
Other domain/history/search/provider tests remain; suite counts are not an
intelligence score or directly comparable after retiring obsolete endpoint contracts.

## Development observations — not independent acceptance

First actual ordinary-Qwen request on an isolated new task no longer called a
nonexistent place, but prose overclaimed that inspected advertisements matched the
renter. Retained this first result. Added general source/party/rent-basis guidance,
not a keyword route. A later development result correctly separated a900room quote
from an ambiguous450quote, and did not recommend the couple-only ad for one person.
The new named ranking parameter then produced a soft price priority with a private
room; original text remains provenance, never a fabricated commute filter.
These are repaired development inputs, not blind passes.

One full-suite checkpoint passed1475, then1470 after removal/replacement of obsolete
place-renderer tests. A later run failed5 unrelated projection/queue/scheduling
checks; isolated same-environment investigation18passed. Root cause is not proven,
so this is not called a product fix. A complete serial suite is being rerun and its
terminal result must be recorded separately. Real independent12turn ordinary-user
cohort frozen before first execution; results pending, may veto default migration.

## Subsequent real-model evidence (admission still blocked)

The serial same-environment full suite recovered:1470passed. After grounding and
bounded final-composer changes:1475passed; after shared language/authority context:
1476passed. These are engineering checkpoints, not user-journey acceptance.
Contacts7 and Web159 passed at the unchanged database/Web interfaces.

The initial frozen ordinary-Qwen12turn cohort completed with7 protocol-valid
answers and5 failures (citation namespace, rejected actions and budget/timeouts).
It vetoed default migration. All first request/reply/state/tool/event records are
retained privately. Any later reuse of those inputs is DEVELOPMENT, not blind.
Native development v1 and v2 each produced10/12 protocol-valid answers; manual review
still found invalid strength, unmeasured advertisement travel claims and unnecessary
permission questions. Protocol-valid does not mean preferences or advice are correct.

A shared concise authority prompt and explicit planner response language were tested
next. Native `auto` could emit ordinary prose claiming updates/search without invoking
any function. This is a transport-contract hole, NOT success or a reason to disable
state/evidence validation. A separate actual-provider probe accepted `required` and
returned a typed respond call. Required-tool transport is under development; plain
prose must not become an implicit authoritative answer. Ordinary final-answer review
qualification remains separate from function transport support.

A new9turn independent ordinary cohort is frozen, not executed. The original member
trial keeps its immutable custom prompt/release, personal credential and owner/task
scope. No source snapshot or failure record has been overwritten. Main3300 remains
cc68ce7 until actual endpoint qualification and exact-final-head CI/protected delivery.

## Current checkpoint and open blocker

The `required` native transport now passes60targeted contracts and the serial full
suite1477, plus Contacts7 and Web159. Native plain prose is rejected with a precise
`typed_response_required` diagnostic; final respond still validates the same evidence,
ownership and atomicity contract. The shared planner carries reply language and fact
levels. No regex output rewriting or weaker route checks were introduced.

The original exploratory input was submitted ONCE on a fresh development task after
this patch. Actual update and search executed, but both planner and bounded writer
repeated an advertised8minute walking claim without a verified route/reference.
Final answer was rejected; staged needs were not saved. This is a FAILED acceptance
result, not a valid answer or a provider outage. Earlier native-auto development also
invented an SMU street intersection and claimed edits without invoking tools. Moving
from JSON to native alone does not qualify Qwen for general default conversation.

Therefore this work remains DRAFT/isolated. Existing main is deliberately unchanged;
no engine/model/default traffic, personal membership scope, provider budget, database
or user history has been switched. The next unseen9turn set remains unused because
a known development failure already vetoes admission. A suitable endpoint/release
must prove semantic and operational acceptance before final CI/protected deployment.
Switching to a personal member model for ordinary users is NOT an authorized workaround.


## User-authorized GPT-only continuation

User4392 explicitly removes Qwen from active use. SPEC070 supersedes the unchanged-
default-model/single-task-scope assumption for the named local owner only. The old
Qwen failures above remain evidence, not waived GPT acceptance. See SPEC070 for new
GPT first-submit behavior and separately failed production latency admission.
