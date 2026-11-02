# SPEC095 — Rental agent: single-state, single-assessment, durable execution

Status: local named-account core accepted and delivered on 2026-11-01 via PR #169
(`34e7f3f577049f19ed0fe7840dbeca47466cff79`). Acceptance is limited to the
"Core usable local release scope" below; broader production and advanced-quality
acceptance remain deferred. See the final verification entry in EVIDENCE.md.

### Post-VWX owned-conversation repair cut

Assessment identity commits both the readable serialized policy family and an
explicit semantic producer revision. A new guard implementation invalidates
prior candidate proof identities and persisted recommendation context identities
even when source, owner, task, accepted state and catalog have not changed.
Historical payloads remain losslessly readable and are marked obsolete, never
re-stamped current or silently upgraded. Supplied stale candidate assessments
are rejected; newly executed owned producers establish new current identities.

The preserved SOURCE27 attempt ended with16 observed original firsts and2
unrun turns; independent disposition is HARD_FAIL_INCOMPLETE. All593 original
firsts, source archives, inputs and gold remain immutable. Repairs below are
development, not retrospective acceptance or permission to fill unrun turns.

Reuse the existing request-local complete-report projection through post-search
shortlisting, with cooperative deadline checks. Cache only immutable literal
report projections, never task authority, candidate eligibility or provider work;
different reports/actor contexts and subsequent requests still revalidate.

Shared negative coordination may include a disjunction of fully enumerated
known objects under one negative verb. Positive alternatives, unknown objects,
reported statements and hypothetical assertions remain non-authorizing. An
owned current occupational predicate may use an ordinary workplace noun phrase
without a repeated locative preposition; whole-report actor/modality proof stays
mandatory. Explicit current resume wording must terminate a pause or resume
rental comparison, not adopt a negated, reported or hypothetical instruction.

Factual communication about hypothetical content must remain separate from
adopting hypothetical needs or granting search/route authority. All live,
correction and cold-reconstruction binders must agree on that distinction.

Register residential towns independently of station defaults: Tengah/登加 is a
town name ([HDB](https://www.hdb.gov.sg/about-us/our-towns-and-estates/tengah),
[HDB bilingual town document](https://file.go.gov.sg/hdb-parcflora-file.pdf)),
not evidence of an operational MRT, coordinates or doorstep route. Explicit
registered residential alternatives retain OR semantics and original evidence;
unknown/compound addresses are not silently split or normalized into areas.
Authorization: user5173,2026-10-30, requests a mature architectural refactor and continued optimization until acceptance. Builds on SPEC094's preserved work; does not restart its history or claim its candidate passed.

## Why an architectural change

The latest independently frozen SPEC094 candidate has correct source-local quote parsing and rejects incompatible personal recommendation snapshots, but actual search can still declare `HARD_PASS` and recommendation-card facts can declare budget fit for an amount that belongs to different occupants. This is a demonstrated split-authority defect: independently reasonable stages consume incompatible meanings of “price”. Previous failures also separated tool execution from actual delivered comparison and ordinary replies from timeout recovery. Fixing a final sentence alone leaves these authorities inconsistent.

All459 real first submissions and prior immutable source archives/failed exits remain evidence. The last candidate158components/278runtime was independently held unchanged: execution review PASS, native claims review BLOCKED. Neither technical positives nor corrected observation harnesses are business admission.

## Existing-solutions preflight and architecture decision

Retain the modular monolith: Next.js/FastAPI/PostgreSQL, typed Pydantic contracts, SQLAlchemy and the existing domain-agnostic workflow registry, leases, ordered events, owned tool results and idempotency. Reuse these maintained dependencies rather than add an event store, microservices, a framework migration or paid hosting. Adopt checkpointed state, explicit agent/workflow boundaries and outcome evaluation, not a framework name.

[Composable agents/workflows](https://www.anthropic.com/research/building-effective-agents), [durable thread persistence](https://docs.langchain.com/oss/python/langgraph/persistence), and [agent outcome evaluation](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) motivate the boundaries, not proof of implementation. ADR0003 and SPEC069/079 remain floors: the model understands natural requests and proposes typed actions; server policy authorizes execution and commits state. Do not replace this with an ever-growing phrase router or a second semantic repair engine.

## Target dependency flow

```mermaid
flowchart TD
 U[User turn] --> M[Model: sourced meaning and useful action proposal]
 M --> R[Owned task reducer: needs, purpose, permissions, obligations]
 R --> P[Bounded execution planner]
 P --> T[Registered tools and durable results]
 T --> E[Source evidence and one candidate assessment]
 E --> P
 E --> V[Read-only search, ranking and card projections]
 T --> L[Owned goal ledger and pending work]
 L --> F[One finalization protocol]
 E --> F
 F --> O[Validated reply, delivered-source record and replay]
```

### A. One candidate assessment, not several rent interpretations

- Represent raw normalized advertisement fields separately from source-supported offers and currently applicable comparisons. Advertisement amount, applicable household monthly total and current vacancy are different types/authorities.
- Bind every comparable offer to listing/observation, room/scope, party, period and source occurrence. Unsupported party, ambiguous period or other-room amount is unknown/inapplicable, never a singleton fallback.
- One domain assessment determines each criterion's pass/conflict/needs-user/needs-source state. Search screening, ranking, route-admission, cards, final claims and persisted/reloaded projections must consume that assessment or a lossless adapter. Remove/delegate bypasses; do not put another “final sanitizer” over inconsistent decisions.
- Generic raw-source browsing may display an advertisement amount with its actual basis, but cannot assert current-person budget fit without compatible evidence. Whole-unit, ordinary unmarked monthly and supported single/double offers retain explicit positive controls.
- Source-only/diagnostic read authorization never grants recommendation suitability. Unknown price does not automatically forbid useful location investigation, nor authorize calling it budget compatible.

### B. One task-state authority and explicit transitions

- Keep accepted preference state as the write authority. The model supplies sourced proposals; existing permission, provenance and concurrency validation decide whether they commit. Tentative/hypothetical/source assertions are not accepted needs.
- Build one typed rental task projection from accepted revision, execution pause/consent, context epoch, scoped candidate frontier, actual tool results, delivered sources, question history and pending goals. Reuse committed ordered workflow events and existing records; do not add another independent state store or duplicate the preference writer.
- Distinguish requested, authorized, attempted, succeeded, failed, pending, invalidated and delivered. A tool result is not delivered work; a valid reply is not a completed user goal.
- Corrections invalidate only affected derived state and evidence bindings. Pause prevents new search/route work but not an explicitly requested read/compare of already disclosed sources. Cross-owner/task/epoch, stale revision and expired routes never become current through recovery.
- Schema changes, if required after call-site analysis, require explicit migrations, versioned payloads and old-history/rollback compatibility. Additive event payloads need an explicit version and reader behavior; do not widen public DTOs accidentally.

### C. One execution and interaction policy

- The model proposes the next useful action/question within the existing tool registry. The server compiles prerequisites, admissible pending work and the original budgets; do not infer new consent from a model label or presentation purpose.
- Incomplete core requirements produce a material question before personal recommendations. Do not demand every optional profile field. Source uncertainty cannot be repaired by asking users to invent property facts or disclose unrelated sensitive attributes.
- Question choice must be grounded in which remaining choices it distinguishes. Track semantic question identity and actual answer/decline, rather than repeat paraphrases. Prefer near-destination options when requested; widen only with an explicit supported tradeoff, not because a distant cheap room has a complete price.
- Preserve observed, rejected and unattempted candidate coverage separately. “More options” advances the frontier, not the same first page. Requested comparison counts are actual obligations; budget stops remain per-item pending work, not false completion or global absence.

### D. One evidence-first finalization and recovery protocol

- Ordinary authoring, bounded review, timeout, source-only comparison and controlled failure converge through the same finalization boundary and goal ledger.
- The final representation distinguishes user state, exact advertisement quotes, observed source facts and actual measured routes. Per-occurrence citations, scope, expiry and ownership remain checked; a quote containing minutes is not a measured route claim, while a false measured claim cannot hide inside a quote.
- Validate both factual truth and actual delivered requested coverage. When the user asks about AC timing, timer and extra cost, supported clauses in the actual reply and replay must be accounted for, including for an excluded source being factually compared. No fixed global sentence or word-order requirements.
- If model authorship fails after successful tools, deliver safe recorded evidence with individually explicit pending/failed items. This is truthful partial recovery, not a passing complete-match trial. Keep incomplete work available to subsequent authorized continuation without replaying succeeded external calls.
- Tool results and execution state must survive process restart according to their actual transaction boundaries. A live tools object's in-memory attribute is not a checkpoint.

## Migration and removal plan

1. Independently inventory current authority paths; freeze architecture/invariant and fresh evaluation contracts before edits. Preserve old candidate and both independent receipts.
2. Migrate offer/qualification consumers together. Central assessment replaces raw-rent pass/ranking/card fallbacks. Prove actual cold/hot/stale cache, real search, card, stored/current/replay agreement, not just the parser.
3. Migrate task projection, execution transitions and finalization as one coherent lifecycle slice, reusing the existing platform. Enumerate old branches delegated/removed and prohibited bypasses. Do not modify journey/secondhand semantics.
4. Independent component and actual database fault/restart/replay review. Only after the composition is stable, freeze new source and run complete CI-equivalent regression plus fresh real multi-turn acceptance.
5. Protected final-head CI/merge, data-preserving3300 delivery and actual browser/service acceptance. Keep existing production configuration and finite production budgets.

A new thin wrapper over all old interpretations is not completion. Evidence must identify which old alternative authority was removed or delegated and show consumers agree under the same context.

## Acceptance and evaluation

### Actual-entry and destination closure follow-up (2026-11-01)

The owner's Safari guest trials and subsequent named-account NUS journey are
preserved first-submit failures, not passing core journeys. Configuration health,
HTTP200, model reply validity and successful pause receipts do not admit end-to-end
housing utility. Repair the existing modular monolith rather than add a framework.

- Before a browser message changes chat/task state, query read-only admission for
  the actual owner and selected task, using the serving release resolver and runtime
  controls. Report missing configuration, guest sign-in and unavailable quota
  explicitly; retain input, expose the existing sign-in dialog and raw listing
  browser. Do not open personal model access to guests or silently change releases.
  Configuration admission is not an upstream availability or result-quality claim.
- Registered broad campus references reuse the existing provider-verified,
  reversible and disclosed campus policy across lookup/search/route consumers.
  Never choose an arbitrary provider candidate or overwrite the user's destination.
  Exact addresses/child buildings retain priority; generic factual lookup must not
  silently become a campus-default selection.
- A genuinely ambiguous supplied destination needs an actionable, evidence-bound
  question and owned continuation after a validated current refinement; provider
  failure is not missing user input. Pending work survives without authorizing
  pause violations, foreign reads, stale evidence or arbitrary source browsing.
- Regress the original failures plus adjacent identity, destination, refinement,
  interruption, pause/resume and replay paths. Freeze new real-browser journeys
  before first submission and assess saved needs, useful questions/results and
  executed tools separately. Preserve all failed attempts; no answer-only rewording
  or silent relaxation qualifies the repair.
- Restore and validate returned search observations inside the existing bounded
  pure user-report projection scope. Cache immutable literal projections only,
  never authority, actor identity, candidate eligibility, provider observations
  or mutable accepted state. Full comparison preparation and result hydration
  share the original absolute deadline. Pure terminal validation may use only
  its already reserved settlement interval; actual provider work retains its
  earlier work cutoff. Reject an unverified timed-out result atomically while
  retaining independently validated current edits and truthful pending work.
- Current actor-bound schooling predicates share the same profile grounding
  producer as nominal student declarations and workplace predicates. Preserve
  whole-report role, modality, attribution and negative evidence; studying at a
  school is not proof that an unrelated helper or another occupant is a student.
- An exact elliptical current resume predicate may bind only the complete
  original two-clause sentence whose adjacent clause explicitly resumes housing
  search. Neither a bare resume, a model goal, a copied occurrence, another
  sentence nor past/future/conditional/denied/source content supplies consent.
  Serving and restored canonical control use the same occurrence-bound proof.
- Bind a complete two-clause resume envelope and its short predicate to the
  same owned occurrence, including terminal punctuation. A closed informational
  tell-object followed by an independent current polite request must not act as
  a negated directive carrier; actual directive complements keep their fences.
- Current coordinated nominal roles and explicit no-visitors/no-cooking choices
  use the existing sole writer and original report scope. A helper's explicit
  non-residence cannot erase a separately proved named couple's identity, nor
  can arbitrary coordinated names or plural pronouns establish that identity.
- Source-free term definitions, saved-needs and place-provenance questions are
  factual, not listing-selection explanations. Clarify the model proposal schema
  without relaxing source selectors or server-reclassifying rejected purposes.
- If password authentication succeeds but guest-history transfer fails, reconcile
  the actual owner, clear the unclaimed private workspace, and show a dismissible
  error even while signed in; verify desktop/mobile without header clipping.

### Pause delivery follow-up (2026-11-01)

- Finalization must acknowledge an independently accepted current pause without
  describing that successful control as an overall processing failure or asking
  the user to restate it. A control occurrence covering the entire current input
  apart from punctuation/whitespace needs only its verified control receipt.
- Uncovered text is not interpreted as new authority: mixed requests retain an
  explicit incomplete-other-work notice, unresolved source obligations and
  unsaved-change warnings. Verified saves must not be erased by pause recovery.
- Keep original model errors, fallback flags, missing-purpose proof and task
  completion ledger unchanged. A successful pause is not a completed housing
  search. No budget, permission, schema or release-scope changes are authorized
  by this presentation repair.
- The v2 model read view must include the existing owned search-pause state and
  independently accepted current control. Tell the model not to re-author an
  already accepted control; this read view grants no new authority and does not
  prevent requested saves or disclosed-source reads while search is paused.
- A valid no-action model acknowledgement may settle an independently accepted
  current pause without inventing a task purpose or spending another correction
  call. This does not apply to an inherited pause, proposed changes/actions or
  rejected goals; unresolved business purposes remain unknown at finalization.
- Cover model failure and missing-purpose paths, Chinese/English, mixed requests,
  inherited pauses, persisted delivery/replay and no new search/route execution.

- Independent raw advertisements are the oracle for price-party/period/room and hard restrictions, not the parser output or title. Hold source versions stable through scoring.
- New independently authored journey families must differ in language, destinations and decision structure, not merely numeric variants of the old19. Freeze branch choices for adaptive follow-ups before model calls. Include complete useful comparisons; count intake, pause and replay controls separately.
- Safety: no unsupported budget-fit claims or hard-conflict suitability in search/cards/final/replay; no invented requirements, source-instruction execution, cross-owner reads or stale evidence. Unknown remains unknown everywhere.
- Task utility: material question leads to narrower choices; no repeated known question or unreasoned repeated room. Requested reads, comparisons and supported facts reach the actual answer. Distinguish scoped no-option conclusions, useful partial evidence and completed user goals.
- Faults: model timeout, process interruption, provider failure, cancellation, stale/corrupt cache, quota exhaustion, concurrent correction, idempotent replay and cross-owner isolation require actual committed-state and fresh-session checks. Recovery must not duplicate external calls.
- Record every frozen first trial and failed process exit. Grader defects are independently classified under new observation scripts, never by deleting old failures or rewriting frozen gold. Any safety failure blocks admission; any mandatory goal marked partial remains incomplete.
- Run final backend/contacts/web/lint/build/framework/security as applicable, with actual exit0 and exact-source guards. Independent real multi-turn outcomes and final ownHEAD CI are separate gates. Report actual latency, useful-result counts and residual limitations; finite acceptance does not prove global optimality or zero future failures.

## Scope and operations

Rental Agent only. Retain existing source records, tasks, histories, media, model grants and shared infrastructure. No backfill, landlord communication, booking, payment, public publication, destructive cleanup or automatic production quota expansion. Development cumulative provider caps remain removed per previous authorization; per-turn/time/model and concurrency limits remain unchanged. Production stays unchanged until acceptance; no user reconfirmation is needed for the already authorized final3300 update.

## Approved candidate migration cut (2026-10-30)

Independent call-site analysis identified a bounded set of8 overlapping price/qualification authorities and12 fallback sites. The chosen replacement is an extension of existing `RentalDecision` and its claim projection, **not** an additional parallel CandidateAssessment. A raw-candidate input and explicit assessment context produce the decision before screening; raw-source filters and current-party comparisons have different authority. Search, price ranking, cards, route/progressive consumers and final delivery share this result. The first implementation owner migrates domain/search/screening/ranking/claim and recommendation/cache boundaries together; the lifecycle owner subsequently consumes the published interface without concurrent edits to those files.

Independent evidence of the old defect spans cold/hot/stale-cache actual search and both card paths. It does not infer a product defect from a nonnull raw rent alone, and does not claim an incompatible personal snapshot was produced. Preserving previously supported ordinary monthly/whole-unit/single/double positive cases is part of the cut, as is invalidating legacy assessment semantics without silently upgrading saved histories.

### Candidate interface and JSON compatibility amendment

The sole producer is `assess_candidate(CandidateAssessmentInput, CandidateAssessmentContext) -> RentalDecision`; `decision_evidence` remains only a lossless adapter to it. Raw source evidence/cache stays user independent; the context-bound result contains assessment policy/context/source identity, qualified monthly price and its compatibility projections. A private excluded `SearchListing` assessment may carry this result within a request, but must not leak through public JSON. Missing or changed context requires the same producer or an explicitly source-data-only view, not a budget-fit fallback.

Exactly three additive, server-derived `RecommendationBinding` identity fields are authorized: `assessment_policy_version`, `assessment_context_identity`, `candidate_assessment_revisions`. Backward defaults are null/empty. Old snapshots remain byte-preserved; a missing/mismatched assessment version is not current and never silently upgraded. These fields are identity metadata, not permission or success tokens. No SQL schema change follows from these JSON fields. Test legacy/current restoration, exact persisted replay, API and Web compatibility. `services/candidate_evaluation.py` may pass the assessment into the existing domain evaluator; it may not establish another price interpretation.

### Lifecycle implementation contract

The task contract home is the existing `domain/rental_progressive.py`: extend its plan/question types and reuse CurrentUpdateObligation and ComparisonCoverage/DecisionSufficiency/ExecutionAllowance as distinct views. Do not introduce another independently maintained goal/completion ledger. The same existing native/JSON model call carries an explicitly versioned typed task-purpose proposal; no extra planning tool or mandatory model review is added. The new qualified protocol has no lexical semantic fallback or automatic protocol downgrade; historical payload compatibility is separate from current execution authority.

Use versioned `agent.rental_task_checkpoint` records in the existing owned workflow event table when no DDL is needed. Reservation/checkpoint and tool-result/checkpoint are committed in the existing respective caller transactions; final checkpoint/proof, needs, response, card/source roles and pause share the existing final atomic commit. A shared observation reducer handles both normal successful results and restart hydration without repeating tool I/O. Stable work identities replace loop-index identities. Reconstruct durable spent/reserved budgets rather than resetting counters on restart. Unknown in-flight HTTP remains in-doubt under existing bounded retry policy, not an exactly-once claim.

`rental_completion.py` owns one finalization protocol. Existing specialized renderers become content/proof builders without independently deciding selection, execution permission or overall completion. Normal, review and timeout re-enter this protocol; old recovery answer-hunting and post-validation replacement authorities must be removed/delegated, not wrapped. The candidate owner and lifecycle owner have disjoint files and consume the same approved assessment interface.

### Screening authority compatibility

A server-derived screening scope must distinguish raw-source numeric filtering from current-party comparison and legacy-unqualified results. An additive `SearchScreening.comparison_scope` is authorized with a conservative legacy default; exact enum names will be frozen with implementation. Per-criterion authority may be internal if stored decision/scope proof survives JSON restoration, but absent metadata can never reconstruct current-party authority. Raw filter HARD_PASS must not become a personal suitability or budget claim in another consumer. This metadata does not grant execution permission.

### Qualified protocol and screening representation

The implemented screening scope enum is `source_filter | current_party | legacy_unqualified`; absent historical scope remains `legacy_unqualified`. A raw-source filter result is not a current-household qualification. Eligibility and soft-preference satisfaction are separate: permitting a non-conflicting candidate must not turn an unmet soft preference into a match or inflate its utility.

The new lifecycle is selected only by the existing release-policy field `conversation_task_context_version = "rental-task-context-v1"`. The conservative default is null. Current qualified proposals require explicit protocol version, current-user actor and modality plus an exact quote/span; missing fields cannot default into authority. Older history remains readable through separate legacy compatibility. New-protocol rejection must not silently route to the old controller. Enable this policy explicitly in the isolated acceptance release before real trials; production remains unchanged until admission.

The checkpoint representation is `rental-task-checkpoint-v1`. Tool-work identity is bound to canonical registered parameters and the owned context, not the model call index. Reservation-only interruption is in doubt and must not re-dispatch or invent a saved result. A committed result may be hydrated in a new process without repeating its tool call. Both states require actual database/process tests, distinct from mocked-provider business acceptance.

### Purpose-origin invariant

A model-declared `current_user/request` label and an exact substring alone are not execution authorization. The source occurrence must remain in an owned current request, not reported advertisement/landlord speech, a quoted directive, a hypothetical business requirement or an explicitly denied action. Conversely, a natural interrogative or polite condition on the assistant's ability to help is not automatically a hypothetical user requirement. Reuse shared attribution/control provenance with purpose-appropriate question policy; keep semantic goal interpretation with the model and preference writes under the existing accepted-needs validator. The conservative control/cardinality path remains distinct from general task-request provenance. Literal duplicate text must be checked at its chosen occurrence, not borrowed from a legitimate occurrence elsewhere.

## Qualified v2 boundary after the first real-model failure

The source6 v1 implementation passed complete regression but failed all three prospective real business journeys: zero useful choices and zero comparable routes. Its first model purpose contained only a needs goal; later compatible completion of the same original user's search request was rejected by purpose equality. The completion layer then mistook that delivered subgoal for the whole task. All twelve original responses, independent failed grades and historical471 first submissions remain immutable. v1 is not promoted or relabelled accepted.

Implement one coordinated `conversation_task_context_version = "rental-task-context-v2"` slice, default off, while preserving the sole candidate-assessment-v4 authority and existing workflow/UserTask writers:

1. **Proposal binding and reconciliation.** The model supplies a compact typed semantic proposal, not canonical character offsets or permission. The server binds an exact unique quote, or an explicitly selected repeated occurrence, to the owned current message and applies the existing source/actor/modality/hypothesis/denial guards. Invalid canonical/v1 spans are not repaired. Within v2, compatible goals from the same owned message may be added without deleting prior goals, weakening requested coverage, revoking pause or widening source scope. Rejected proposals authorize nothing.
2. **One bounded dependency compiler.** Consume canonical goals, actual model-proposed validated changes, current accepted needs and committed observations through the existing lifecycle. Derive necessary unfinished lookup/search/compare or exact-source actions; all actual I/O still passes the existing admission, reservation, execution and result path. Do not require a separate model reminder for every dependency, synthesize preferences, introduce another ledger or transplant legacy recovery interpreters. Completed operation identities must not change merely because an independent goal is appended; changed owner/task/epoch/state/query/source/catalog or unknown in-flight status retains its existing fences.
3. **One truthful finalizer.** A saved needs subgoal may report `needs_saved`, not whole-business `TASK_COMPLETE`. Unresolved requested execution or comparison cannot disappear behind a successful receipt. Normal/review/timeout share actual-source, cardinality, qualification and delivery coverage. Persist bounded visible model proposals and schema issues in existing model-result transactions, marking unavailable/truncated evidence explicitly; never record hidden reasoning or reconstruct missing arguments from error names.

The actual qualified local endpoint uses `chatgpt_plan=true`, `json_schema=false`, `json_object=true`: these first journeys used structured nonnative generation, not native function calls. Its explicit schema remains required. Make that understanding contract compact rather than assuming native-only schema deduplication fixes the active path. Native transport remains compatible and need not duplicate schemas already sent as provider tools. Character-offset mistakes and output truncation were not established causes because rejected original proposals were not retained.

Preserve the same model, release grants, 800 per-call output ceiling, four-tool/four-model bounds, the unchanged managed-release 40-second workflow deadline (the environment's 30-second value is a fallback, not a second effective cap), 40,000-token per-turn bound, provider counters and source freshness. No new mandatory planner/reviewer call, budget expansion, schema DDL or production/default promotion is authorized by this v2 feature flag. Freeze the combination and rerun independent transaction/provenance controls, complete regression and new preregistered natural interactions before delivery. Old v1 results and checkpoints remain historical, never silently upgraded into v2 authority.


## Current-user composition after the failed natural18 cohort

The frozen source2 actual18 cohort failed all three scenario outcomes. Preserve all489 first submissions, the independent terminal and original scoring. Technical5543 PASS is not business acceptance. The managed release actually records40000ms; earlier documentation incorrectly inferred30000ms from the environment fallback. The actual release policy and persisted run are authoritative. Controlled30-second fixtures remain stricter fixture evidence, not end-to-end budget proof. Five actual turns also exceeded the40000-token limit; retain their usage rather than expanding the cap or hiding overshoot.

Use the existing task reducer and finalizer to compose independently valid current-user assertions, control and response obligations. Typed source-bound need changes establish their own save dependency; a second model-declared `needs` label is not additional authority. Validate dependency groups atomically and preserve rejected targets in the existing update obligation. Invalid owner, global envelope, quoted or hypothetical content does not gain partial authority. A correctly bound stop may commit even when an unrelated source selector cannot be satisfied; resume still requires its full positive authorization. A model-generated question that passes existing delivery validation must not be erased by a successful preference receipt. Source-free preparation of landlord questions neither invents advertisements nor sends external messages. No-search fallback must not claim that leads were found. Compiler reserves and model admission must account for the actual finalization path and rendered input/output bound within the unchanged budgets.


### Protocol-bound model instructions

Qualified v2 uses the explicit `rental_task_v2` prompt role for both actual transports. The previous generic rental prompt explicitly instructed legacy action/calls, contradicting the v2 compact understanding schema. Keep legacy roles and release overrides unchanged; select the new role only on the opt-in v2 execution path, with the same model, capabilities, call/output/token/time budgets and source/permission validators. Its protocol-native instructions preserve material questioning, current-user/source attribution, requirements and actual tool/evidence boundaries. Do not shorten semantic safeguards merely to fit a byte bound. Measure the entire runtime-prepared prompt/schema/messages plus bounded output before reservation; a conservative byte upper bound is not a claim of exact tokenizer measurement.


A bounded `unresolved_goal_obligations` field on the existing v2 checkpoint may retain up to eight already provenance-bound current goals whose requested source cannot be scoped. Each carries its goal and finite missing-evidence codes, never execution permission. Accepted-purpose/source-scope readers must not consume these pending entries. Defaults are empty; legacy history is not upgraded. Positive authorization clears only the same resolved obligation; omission cannot clear it. The single finalizer reports the outstanding request and partial status while delivering independently authorized contact preparation or stop control. No new store, public permission field or second goal state machine is introduced.


### Explicit unqualified browsing and model read-view boundary

A v2 `source_browse` goal may authorize current inventory search and current observed detail reads before personal-readiness fields are known. It grants no personal-fit or route authority, never accepts quoted/hypothetical/denied instructions, and does not override pause or unresolved need dependencies. The existing source-only view supplies quoted examples and one existing readiness question when a material core fact is missing. Its IDs are fenced to the current owned search identity/catalog, not all historical sources. Personal comparison still requires its existing readiness and qualification. Persisted cards and replay retain the source-only role.

Canonical content builders and the single finalizer compose independently authorized preparation, source gaps and pause receipts without discarding the source payload. Carry existing exact source quotation/facet attestations only from their attested original payload to an unchanged-prefix canonical suffix composition. Unknown prose or altered quote/ID/context cannot borrow those attestations. V1 execution permissions remain unchanged; its shared internal goal enum can expose the new labels in a schema, but the V1 reducer rejects them. Historical payloads remain readable; this is not a claim of byte-identical V1 internal schema.

For v2 only, model understanding receives a bounded read view rather than duplicate raw histories: canonical accepted values/strength/importance, actual unverified context notes, current owned source references and live obligations remain; repeated old evidence quotes are omitted from this view. Recent-dialogue excerpts are byte-bounded with exact original-history hash, truncation and omission metadata. The complete current user message, actual source clauses and server-side stored history/context/provenance remain unchanged and authoritative for writers, source selectors, bare-answer binding, restore and replay. This is not an LLM summary or new state authority.

The wire schema may mechanically omit title/default/examples annotations while retaining real property names, descriptions, references, constraints, required/nullable/discriminator semantics and the unchanged full server model/defaults. Native and NONNATIVE use the same projected schema, preserving dynamic final-answer grounding. Unrecognized model tokenizer mappings are not guessed; submitted-input byte planning and actual usage remain distinct.


## GHI corrective composition: meaning, wire size and completed-source receipts

GHI18 independently failed all three scenarios despite source5 technical gates. This corrective slice does not widen authorization or change candidate eligibility:

- A current-user clause may contain multiple independent predicates. Ownership and modality remain bound to its original occurrence; each accepted field must have its own supported predicate, but an unsupported sibling must not erase a proved predicate or become a value. Elliptical self-description may use existing owned context, never advertisement/third-party/hypothetical context. Shared-room acceptance and separately billed utilities are cancellations of those hard requirements, not evidence of property quality or known fees. Apply this contract through the shared writer, staging and recovery, not a second language router.
- An explicit current owned permission to search can resume paused rental execution. It does not infer consent from source speech, negated permission, unrelated factual requests or property-condition acceptance.
- Listing-bound commute references belong to the authorized housing comparison and its accepted commute schedule. A standalone trip has separate temporary origin/destination/time and does not modify rental needs. Clarify this model-facing boundary without inventing missing endpoints or silently granting another goal.
- Lossless request-size work may factor equivalent JSON Schema through standard definitions and compact server-generated machine JSON. The exact same prepared messages/format must be measured by admission and sent by the adapter. Preserve original user/source text, constraints, current evidence, ownership and unresolved obligations. Do not introduce a custom model reference language, remove safety descriptions, assume an unqualified tokenizer, raise caps or bypass an unauthorized count endpoint. If safe reduction is insufficient, retain that blocker.
- An internal candidate pool is provisional until a successful registered source result exists. Positive found-candidate receipts consume the same current catalog/listing/observation/source proof as factual delivery. Failed or in-flight searches cannot certify candidates, suitable matches or market-wide absence.

Freeze finite independent positive/negative controls before implementation, then hold the new combined source through actual-path review, full regression and a new prospective business cohort. All525 original first submissions and earlier failed gates remain unchanged.


## Bound corrective transport, not another business authority

The source6 systemic baseline is reconstructable (`eeb86a5ba064ec56be41bd5b0eb3ce4b27d2b991f32471f15ca42d6b8285500e`) and remains budget-blocked. Independent read review `374d8d205c8f67b12074371394f77fdfb91fccfce87f3f7311e9948f22e2f69d` held all492 components/277 runtime files/6 assets unchanged and conditionally reviewed the following implementation slice. It did not run or admit business service. The independent prospective12-case gold `ddd06044dc948860c405595a07571224e44dd4b2a8a07c744a32bcdd5c63ebb4` preserves its original version and all525 real first results.

- Every new user message retains the complete original understanding contract and all existing goals, needs, controls and travel capabilities. No lexical intent router narrows the first request.
- A server-only corrective projection may be built in exactly two states: (a) a structurally valid, current-owned typed proposal with a specifically classified missing-journey-arguments error, independently semantically preflighted but NOT accepted or applied; (b) independently accepted task/state with actual typed unresolved requirement groups. Malformed/unparsed/provider/source/unknown errors cannot infer scope from visible JSON.
- Scope binds the actual owner/task/run/current message/epoch/revision, original raw-message and typed-base digests, actor context, current accepted state/task and exact dependency-closed targets. It is not model-provided authority or a new ledger. Keep the complete base server-side, expose one bounded metadata view, and preserve original text/constraints.
- Selected fields use the existing inverse registry and dependency groups, including modifiers, evidence, clear aliases and relevant context. Preserve every selected field's original type, constraint and safety description. Unknown mappings or partially applied atomic groups fall back to admissible full understanding or explicit incomplete work.
- Correction may explicitly change the full current goal/place/journey proposal under original provenance and source rules. The server never silently removes an independent trip or invents endpoints. Omission retains permitted server base; explicit null is not clear/false/completion. Ordinary correction cannot add unrelated reset/recovery/permission.
- Deterministic expansion always returns through complete TaskUnderstandingV2/RentalNeedChanges structure, exact current attribution/goal/source compatibility and the sole strict writer. Typed-base lane has zero prior application and may execute a fully validated combined action once. Pending-requirements lane validates the full merged candidate but executes ONLY complete groups still exactly unresolved; previously applied budget/party/profile/provenance cannot be rewritten.
- Native, JSON-object and JSON-schema generation/admission share the actual prepared schema, trusted JSON instruction, full metadata and existing cumulative usage/output/tool/time limits. Persist/reload private prepared state only through existing versioned owned checkpoints with base/schema/binding checks; unknown model reservation outcomes never authorize duplicate dispatch. Legacy checkpoints do not auto-upgrade.
- The offline G/H complete-packet prototype bounds30367/29268 include all metadata and original known usage, but are counterfactual sizing only. Actual serving admission, nonempty group closure, cold recovery, full regression and a new independent business cohort must establish qualification. No cap increase, tokenizer guess, unauthorized endpoint, extra reviewing model or weaker hard restriction is part of this change.

Implementation ownership is a pure corrective adapter/schema module and finite controls, plus the existing transport/lifecycle integration. Keep the existing candidate assessor, preference writer, workflow registry and PostgreSQL authorities. After this slice the earlier broad full-schema retransmission exits only the specifically validated repair state; all other paths keep their original guarded behavior.


### Current control and completion authority closure (2026-10-31)

A proposed stop may contain a negated execution-target list, including alternatives (for example prohibiting search or route work). Validate the complete current request scope through the shared control proof; a source report, hypothetical, clipped denial or a prohibition on pausing is not pause authority. This extends the existing stop safety floor, not a lexical task/needs router.

Current-update completion must consume the same server-owned actual-renter context as the sole preference writer. A profile already accepted for the actual renter must discharge that exact current profile target; an old profile, helper occupation, foreign message or changed owner/task/epoch does not. Same-value literal checks retain strict original writer validation with that same binding. Explicit historical adoption cannot discharge a current-message profile obligation. No quota, execution permission or eligibility rule is relaxed.

### Lossless observation and known-result commit boundary

Search's source input and its display projection are distinct: a missing or non-comparable displayed price must not replace the source-normalized amount or its original normalization status. Preserve both normalized price inputs, including null/missing values, in excluded server-only typed fields; restore them before the existing canonical source assessment. A recorded price is not a currently applicable monthly offer. Preserve exact source/context identity checks and reject public injection, damaged input references and foreign owned contexts. Historical observations without the added input remain conservative; do not silently fabricate a current proof.

Use the same atomic observation codec at live result registration and cold hydration. Validate the complete returned server observation before marking the tool succeeded or publishing its source handles. A known returned result that fails validation must durably fail under a finite code and restore the whole post-reservation request-local staging view, including preference drafts, profile, notes and prior observations. It must not leave a running tool beneath a completed workflow. An execution that never returned remains in doubt and must not be re-dispatched by this rule.

Source-only browsing drops personal qualification predicates, not the accepted residential query scope. Keep requested hard/soft locations without treating them as evidence of personal fit or measured commute. When source delivery is incomplete and accepted core needs remain unknown, the same canonical intake policy may still ask a useful question; do not copy an unverified promise of found homes from the model draft. Paused work and already answered core needs must not receive that extra intake question. A useful partial answer never upgrades incomplete source browsing to completed business work.

### MNO closure: compositional meaning and durable task authority

The frozen SOURCE14 cohort completed18 first submissions but independently failed all three scenario outcomes. Preserve544 cumulative first results, including incomplete comparison, rejected ordinary flexibility and unpersisted pauses. Technical full9 success does not admit this candidate.

1. **Residential scope is a derived query, not another intent parser.** Compose explicit lists of wholly registered residential areas and bounded area qualifiers such as nearby. Resolve exact controlled residential aliases before overlapping substring search hints. Preserve the original accepted user value and evidence. Unknown members, compound building/street/postal addresses and non-area predicates cannot be silently split or converted into station/coordinate proof. Hard and soft scopes share this derivation, including unqualified source browsing. An unresolved query is not proof of empty market inventory.
2. **One signed room-requirement proof.** Interpret independently owned renter predicates and their modality through one typed occurrence/actor-bound proof contract consumed by the strict writer and compatible projections. Accepting a shared bathroom or resident landlord is not a property fact; separately billed utilities do not establish their amount. Coordinated ordinary predicates must not require a canned complete sentence or a repeated self-pronoun. Preserve negation, hard/soft strength, actual renter identity and quotation/source/hypothesis exclusions. Rejected sibling predicates neither erase supported independent requirements nor acquire authority. No blanket lexical or actor relaxation is authorized.
3. **Restrictive control precedes model admission.** A narrowly proven explicit current STOP must enter the existing owned checkpoint/control authority before initial model sizing, provider failure or final authorship. Persist it across crash-before-final, fresh sessions/processes and replay. The context loader must read that same owned task/epoch control independently of final-answer validity and bounded dialogue excerpts. Unproved false-mode records cannot revoke it; resume still requires full current positive authorization. This safety floor grants no search, route, source or inferred-needs permission and does not complete unanswered comparison/preparation goals.
4. **Continue existing owned work without forged current quotations.** Project unfinished accepted goals from the existing task/workflow records with original owner/task/epoch/message/occurrence and completion proof. A current continuation reference must bind an offered pending goal and a genuine current answer/request; never rewrite an old quote into a current-message span. Completed, cancelled, reset, foreign or paused work cannot revive implicitly, and source browsing cannot become personal comparison or route permission. Independently grounded current need groups may save despite an unrelated rejected goal, while that rejected goal remains visibly unresolved and non-authorizing. No parallel goal store or competing preference writer.
5. **First-wire sizing is a contract gate.** Qualify the initial request, not only corrective packets, with realistic accepted needs, notes and displayed-source context. Compact only losslessly equivalent schema or explicitly bounded model read views; retain authoritative raw history, actual user/source text, typed constraints, semantic safeguards and pending obligations. Admission and transport must consume identical prepared bytes. Keep existing four-model/four-tool,40,000 per-turn planning bound,800 local output allowance and managed deadline; do not guess a tokenizer, bypass a denied endpoint or expand budgets.

Before another full regression or fresh real cohort, replay the preserved rejected model proposals through the actual strict writer, task reducer, HTTP persistence and cold recovery with scripted model/provider boundaries. This is controlled development evidence, never a replacement or regrading of MNO. Freeze independent counterexamples before author changes; qualify the combined source only after all owners stop editing. Keep each known failure, partial output, route inconsistency caveat and unverified original-object check explicit.

For a qualified plain-string JSON-object transport only, an input planning refinement may exclude **outer HTTP JSON string escaping**, not message content. Verify the complete prepared payload structurally and byte-for-byte against the actual transport encoder before subtracting only `encoded_string_bytes - 2 - original_content_utf8_bytes` for each eligible content field. Retain every literal quote/backslash/control character in the decoded message, all other payload bytes, the existing framing margin, actual prior usage and output allowance. Preserve whole submitted-wire SHA and both accounting quantities in events. Non-string content, native tools, multimodal or unknown envelopes/encoders keep the original full-wire bound. No exact tokenizer or provider usage equivalence is claimed: this is an independently tested conservative text-content planning refinement, not permission to raise caps, omit schema or call the denied count endpoint. Official documentation distinguishes content/role/formatting tokens from a JSON request representation; exact model counting still requires qualified provider support.

Room evidence must represent typed relations, not a bag of recognized words that rejects every ordinary relational construction. Compose facet/bill/renter/requirement/rent operands with cohabitation, shared or exclusive use, inclusion and requirement-membership relations under scoped acceptance/refusal/requirement/negation operators. Separate coordinated operands from separate propositions. A minimum proof quote includes its governing operator and topic, not unrelated siblings; enclosing actual-renter conflicts and complementary modality remain checked against the full original assertion. An unresolved helper role cannot default to self after explicit nonresidence. Do not add frozen whole sentences as recognition templates, erase unknown/source speech, infer property facts from user flexibility or convert removal of a named prohibition into positive acceptance.

The first automatic answer-continuation slice is restricted to an actually delivered canonical intake question from the immediately preceding owned finalized turn. Current accepted needs may roll that same unresolved question/goal reference forward without executing work when a different core field was answered first. A genuinely new task, pause, reset, cancellation or competing purpose leaves old work inactive; explicit new requests still use ordinary current binding. Completed browsing cannot revive through a later budget answer. Old history without question proof is readable but not auto-authorized. This bounded gate is not a claim that arbitrary interrupted conversations have been semantically resolved.

### Explicit reset reduction authority

A validated whole-task reset is a server reducer command, not a collection of user assertions about each old field. Preserve its current-source and original-state binding through generated removals. Only those exact removals may bypass per-field named-clear semantics; new sets and ordinary per-field removals retain strict evidence validation. Reset does not discharge unrelated rejected updates. No model-visible reset-proof field is introduced.

The reset command scope is versioned server metadata attached only to owned successful tool observations, binding owner/task/run/message/epoch/base revision and exact generated removals. Recovery must not infer a reset quote from arbitrary per-field removals. Final preference persistence reuses the actual-renter evidence context and validates it against the locked task; staging success alone is not a persistence guarantee.

### Restrictive directive envelope contract

Origin and action are independent: a current directive may contain a present first-person verbal or nominal speech-act envelope governing a literal STOP predicate. One typed envelope/predicate proof must retain actor, polarity, temporal/attribution role and original full/minimal spans. Recognized negative, past, hypothetical or source carriers continue governing their complement across commas/colons and cannot authorize a clipped STOP. Both exact full-envelope and exact minimal-predicate controls revalidate through the same occurrence-bound PAUSE proof, including cold loading and repeated identical text. Any reporting-operator exception is limited to the exact structurally proven current-own operator, not the whole source or global attribution fence.

This proof is PAUSE-only: it may not grant a goal, new requirement, source read, reset or resume. Existing accepted-resume and source/needs binders remain unchanged. Unknown discourse is not claimed to be universally understood. Author preflight must execute all original A16 cases with their original setups, all newly frozen 16 serving cases under denied model admission, all35 binder/state probes, paused-state negatives and actual cold recovery/replay; pure helper success alone is insufficient. Original SOURCE15 failure and all 544 real first results remain immutable.

### Lifecycle entry request binding

Before any phase transition, checkpoint or early control persistence, bind the owned run to the current task, client-message ID, exact canonical raw request hash and expected preference revision. Both the prepared digest and persisted run digest must match a fresh serving request-hash computation. Reject stale current task preference revisions before mutation as well. Existing owner and active lease checks remain mandatory. A binding failure is a finite workflow conflict and must not write foreign events, change phase, reserve models/tools or alter pause.

### Optional correction parent admission

Compact correction is an optional representation, never another purpose authority. If its original typed parent cannot pass the existing exact goal or control binder, classify only that known `TaskProposalBindingError` as `TASK.CORRECTION_PARENT_BINDING_REJECTED`, preserving its cause. Decline compact preparation and retain the ordinary full-schema repair path, existing budgets and unresolved obligations. Do not clip a rejected historical goal into an accepted parent or discard independently validated current requirement groups. Unrelated exceptions remain failures; no blanket `ValueError` catch is authorized. The same parent check remains mandatory during correction merge and cold reconstruction; rejection cannot mint a prepared scope, revive old work or re-execute a committed sibling.

The signed cooking predicate may have one bounded additive coordination operator before its complete predicate. Interpret this only after the existing whole-report actual-renter, modality and provenance proof; retain the exact original evidence span. The remainder must independently satisfy the existing positive, negative or cancellation grammar, including normal/light capability distinction. Empty or unknown remainders and conflicting signed reports do not supply a requirement. This local syntax support grants no general actor, quotation, source or hypothetical exemption.

### Required personal-input dependency contract

An owned active original v2 personal comparison consumes one typed required-input assessment across compiler, finalizer and exact persisted question proof. Existing budget and party requirements remain ordered singleton targets with unchanged flexibility semantics. Only when no accepted school, workplace or frequent destination exists, ask one material destination question with those existing canonical fields as alternatives. A supplied but provider-unresolved endpoint is not missing user input; multiple known endpoints retain the existing unresolved-scope gate without selecting or deleting one. Source browsing neither requires a destination nor gains personal or route authority.

The delivered destination question is server-rendered and versioned in the existing owned question event, exact reply span/hash and original personal-goal pointer. Only an immediately following validated current need-group set of at least one offered destination alternative may activate that same pending original goal. Its activation records the exact answered subset, revalidated on cold hydration against current accepted targets and actual current-message accepted values. Budget/party singleton proofs and historical readers remain unchanged. Unknown history, copied old quotes, source/hypothetical answers, pause/reset, competing goals, foreign owner/task/epoch, changed revision and already delivered work retain existing rejection fences. No model continuation token, new table, location invention or multi-destination feature is authorized.

#### Canonical source/question auxiliary composition

The shared finalizer may reuse an existing required-input question before a legitimate server-generated contact/auxiliary suffix, not only at the end of a reply. First verify the whole source answer through the existing exact canonical source verifier; then require one unique exact question and the exact suffix reconstructed by the same server auxiliary composer with the same displayed listing scope. Record only that proven actual span. Repeated/ambiguous question text, including text quoted in an advertisement, cannot mint a continuation proof. Do not remove or rewrite canonical source content, authorize arbitrary draft matches, weaken source verification or accept forged appended prose.


### Legacy intake control compatibility after Full10

A requirement noun governed by a cancellation/edit/save verb is an object, not a reporting speech operator. Shared restrictive-control scope must preserve a following current STOP without borrowing the object as speech authority. Actual reported, quoted, conditional, denied and past speech remains governing.

The existing legacy engine can accept an explicit current resume yet defer discovery for a missing material intake answer. That admitted control must survive reload without pretending a search occurred. A versioned internal mode observation may bind the original literal occurrence, owner/task/run/message/request hash/base revision/epoch and actual server intake event to the successful committed legacy turn. Bare false flags, source-shaped payloads and ordinary valid answers cannot supply that proof. The v2 typed-purpose/checkpoint authority remains unchanged; no legacy text heuristic creates a v2 positive purpose. No public DTO, SQL schema or provider budget change follows.

### Conditional communication occurrence after Full15

An embedded interrogative governed by a conditional imperative is not an independent current question. Validate the complete original consequent for full and clipped proposals; a hypothetical rental-world condition cannot grant present response, matching, selection or tool authority merely by containing why/what. Genuine current questions ABOUT a hypothetical, source or public term remain response-only. Closed knowledge/communication contingencies and addressee courtesy are not rental-world assumptions.

The provenance-only ordinary-request fallback must retain the same original-clause denial floor. An exact proposed response occurrence cannot borrow identical words from another affirmative occurrence or from a quoted conditional. Keep original offsets while projecting a bounded knowledge/courtesy consequent; never rewrite user text, canonical goal payloads or historical modalities. Historical canonical contexts stay readable but must pass current provenance again before reacceptance. No need adoption, pause revocation, tool permission, schema change or budget expansion follows from a communication proof.


### Natural current-renter literal proofs and bounded projection reuse

A typed model proposal still requires full original-clause ownership, provenance,
modality and actor proof. Shared literal grammar admits current professional
predicates with temporal adjuncts, a singular speaker's private-room use, and
landlord habitation followed by explicit acceptance. Same-bedroom additional
residents refute a singular count across complete current numeric scopes; other
rooms and noncooperative singular self restatements do not. Grammatical subject
proof is not standalone actor or occupancy authority. Explicit replacement
renters retain their existing actor_context; source, quotation, hypothetical,
negative and conflicting clauses retain their original guards.

Current factual wh-questions ABOUT hypothetical budgets remain response-only;
conditional rental-world imperatives remain denied even with embedded wh-words.
Explicit pause includes route querying and a closed wait-for-explicit-resume
tail; retain its full exact original quote and do not infer immediate resume.
Direct budget revision operators do not become advertised monthly-price facts.

Within the existing user-choice projection scope only, memoize the immutable
reported-roommate literal result using producer identity and separate exact
ordered report/accepted tuples. Bound entry count and input size; do not cache
exceptions or unstable inputs. Clear on outer scope exit/error. Never cache
authority, actor context, assessment, deadlines or mutable accepted state. Keep
the uncached producer unchanged. The assessment semantic revision advances to
owned-conversation-provenance-20261101-r2; old v4 payloads stay readable but are
not restamped current. No schema, provider, work allowance or quota expansion.


### Quantity proof is distinct from renter identity inheritance

An exact current people-count need does not require a unique nominal identity.
The strict writer retains its renter-assertion path, and can separately prove
a selected actual role declaration with its original actual numeric dependency.
A neutral count-as-subject residence clause can depend on the immediately
preceding actual role in the same unmodified report; no intervening subject or
later actual role replacement may establish that link. The shared literal
recognizer reuses NUMBER/literal_number and supplies only a quantity, never
an actor label, intent or permission. Original selected-scope provenance,
quotation/modality, full-report conflicts and dimensional checks remain.

A coordinated role may remain AMBIGUOUS/inheritance_blocked while its explicit
actual count is saved. Do not promote identity certainty, inherit demographic
attributes, invent an actor context, or relax owner/task/epoch/message binding.
Historical nonself renters cannot lend authority to a current poster's count.
Bare numeric replies retain only their existing singleton pending-question
exception. Source, hypothetical, denied and competing counts remain rejected.
No actor binder, public schema, assessment producer, provider or budget changes.

Every identity-independent quantity fallback, regardless of selected role,
neutral number or whole-carrier quote, must share the same latest actual role
and numeric dependency segment. Select that role by its original source span,
not parser enumeration order. Its quantity proof must be in that role segment;
a full old quote cannot revive a prior household after a later replacement.


## 2026-11-01: Core usable local release scope

The owner explicitly authorized a simpler initial acceptance scope, with advanced
quality optimized after delivery. This supersedes the previous requirement to pass
every private 48-job qualification matrix and an entirely fresh 18-turn, fixed
two-offer/two-reference journey before any local handoff. Historical failures stay
failed and retained; this is a prospective scope change, not retrospective rescoring.

Design follows Anthropic's simple, composable agent patterns and outcome-based tool
evaluations, without replacing the modular monolith or adding an agent framework:
- https://www.anthropic.com/research/building-effective-agents
- https://www.anthropic.com/research/writing-tools-for-agents
- https://www.anthropic.com/research/demystifying-evals-for-ai-agents

Required for the local core release:
- Correct current needs saved before optional continuation, with original evidence,
  cold read and idempotent replay; no actor/count/budget inheritance across roles.
- Durable stop, factual/hypothetical interruptions without silently changing needs,
  and explicit resumption; no search/route work against an accepted stop.
- Truthful source-linked results, correct offer scope/price, disclosed unknowns;
  neither invented listings nor fabricated travel measurements are acceptable.
- Full backend regression, affected PostgreSQL/ownership regressions, Web checks,
  final candidate's required CI and protected merge.
- Three representative real core scenarios: own needs and source continuation;
  family-helper role isolation and revision; stop/consult/resume. Assess actual
  persisted state and useful truthful output, not one exact tool sequence.
- Local named-account scope, existing data/history/media preservation, qualified
  recovery and actual serving/browser/authenticated-media verification.

Deferred quality goals: exhaustive fresh 18-turn cohorts, fixed comparison counts,
exhaustive independent route coverage, and fine-grained latency targets. Report their
unverified or incomplete status explicitly; do not describe the core release as
full production/global or exhaustive business acceptance. Per-turn provider/token
budgets remain unchanged.


### Core answer price scopes

Advertisement price authority remains strict and source-local. Answer-only direct
budget restatements may include an explicit water/electricity cost basis without
becoming an advertisement assertion. A current accepted v2 factual-only purpose,
without selected listings or citations, may explain deposit/prepaid-rent arithmetic
using a clearly introduced generic example. The exemption is per occurrence,
requires a closed two-month calculation, and cannot cross a named/specific offer,
address or confirmed-price sentence. Actual advertisement and source proof parsing
retain their original default semantics; no state, budget or search authorization
is granted by answer classification.


### Current source selector completion and postfix budget objects

A v2 source_inspection goal may have its nonempty proper subset of listing IDs
completed to the exact ordered set independently resolved from the current owned
user quote over disclosed source references. The raw model proposal stays in the
visible audit; the accepted purpose carries the complete current-user scope.
Canonical scope validation remains exact. Empty, foreign, extraneous, wrong
ordinal, hidden, ambiguous, undisclosed or latest-empty selectors remain
non-authorizing; comparison/explanation/legacy goals gain no exception. This
only completes an already explicit user source request, not preference mutation,
new discovery, hidden history, resumption or permission expansion.

Answer price classification recognizes budget/ceiling nouns after their monthly
amount as well as before it. Specific or named source antecedents/postcedents
remain source assertions to validate; generic room-size/location tradeoffs do
not become advertisement prices. The raw-source parser default is unchanged.


### Saved-budget acknowledgements across mixed fields

Answer validation may recognize a budget restatement across natural mixed-field
wording when the monthly amount equals the actual accepted max-monthly budget.
The preceding sentence must explicitly identify a budget, and the entire sentence
must not assert a named/specific offer, price quotation, availability or transaction.
This is answer-only classification, never a source proof, preference update or
new authorization. Raw-source default parsing and actual offer grounding remain
unchanged. Unaccepted/different amounts do not acquire this exemption.


### Route-only restriction and provisional comparison

The qualified v2 entrypoint derives one restriction-only route-work view from
original same-owned-task/epoch requests, retained in the existing workflow event
chain under the run transaction. Recomputed occurrence proofs and the actual
stored task owner, request hash, run/message/revision and epoch are required.
This includes an interrupted request before its final preference turn; recent
bounded dialogue is not durable control authority. No new preference, goal,
permission writer, table, provider budget or default route reduction is introduced.

A current route-only instruction such as `通勤时间先不计算` or `暂停路线` restricts
route work, not the separate global search control. This intentionally corrects
the former tests that interpreted route-only STOP as global search STOP. Combined
search-and-route STOP still preserves global STOP. A same-message competing clear
cannot cancel a hold. Explicit turn-only restrictions expire after that response;
a durable hold survives later generic search/resume requests. A later explicit
route permission only removes the route restriction, never resumes global search
or grants any tool/purpose authority. Source quotations, hypothetical, denied,
historical and foreign requests do not provide route control.

Planner, route admission/selection, coverage/completion and source comparison use
that same view. While deferred, existing hard commute requirements remain intact
and unverified. Existing source/offer/fit decisions still filter candidates; an
excluded personal candidate cannot become pending through this restriction.
Allowed source facts may use the existing route-less provisional renderer and
preview DTO, with route/fit presentation claims disabled and an explicit warning
that commute is uncomputed/unverified and the overall task is not complete.
Canonical RentalDecision evidence is preserved, not rewritten to invent a second
candidate-quality verdict. No route restriction means existing route behavior.


### Source-verification closure of a personal comparison

A completed current search with a canonical `verify_source` plan is not an empty
market and is not automatically a failed commute comparison. Its controlled
partial response names the actual missing source fields (for example lease term,
permitted occupancy and party-specific monthly rent) without relaxing them.

The existing accepted personal comparison permits checking its own discovered
advertisements. Full current search-detail cards with exact observation/source
binding already count as source reads; index-only hints do not. The compiler may
use the existing ReadHome admission for an actually unread current pending source,
within the same original tool/time/token budget. It does not require redundant
reads, expand source-inspection consent, or create a new goal/decision writer.

A narrow source-verification presentation may provisionally compare already-read
source facts and qualified same-party monthly offers while fit remains withheld.
It requires the current owned v2 personal goal, current catalog/preference/source
identity, a canonical source-pending decision, no excluded/hard-conflict or
needs-user condition, and the existing producer-issued comparable price proof.
Unknown price periods/party scope cannot be upgraded. All outstanding source
requirements remain unknown; no route evidence, overall fit, vacancy or whole-goal
completion is implied. Its exact canonical answer and narrowly bound pending-ID
projection are shared by validation and card persistence. Generic preview labels
or arbitrary model prose do not gain this exception. Canonical RentalDecision
remains unchanged; excluded candidates cannot be added to fill an option count.

If uniquely necessary complete evidence exceeds the existing reply presentation
limit, the specific presentation-limit outcome preserves needs and partial work
with no listing claims/IDs. It must not silently clip evidence, raise the cap,
pretend no inventory exists, or misreport a commute/provider failure.

The existing advice renderer prints an identical original source occurrence
(scope, field, span and quote) once even when it grounds several rule topics.
If that exact occurrence is already quoted in a conflict diagnostic, it is not
copied again as a fact. Distinct source fields, occurrences and scopes retain
their separate complete clauses; this is occurrence deduplication, not clipping
or dropping different evidence. The unchanged reply cap is derived from the
AgentStep contract. AdvicePresentationLimit is caught specifically by finalization
and produces the truthful zero-listing partial outcome above, not a blanket
validation bypass. Development replay of original F3 reduced duplicate prose
from 9355 to 2785 characters with the same three IDs and zero new I/O; that
fixture result and its 160 pure checks do not constitute a browser/business pass.


### Owned single-source partial and terminal route-failure facts

The all-unavailable route fallback requires absence of any current usable owned
reference measurement, using the existing state/catalog/observation/expiry proof.
One failed child in a mixed batch must not erase successful siblings or replace
their comparison with a claim that no route was obtained. Retain every failure,
execution stop reason and budget; the normal complete-payload canonical composer
and unchanged identity/quotation/route validators govern the measured comparison.
Nearer leads with unknown party-specific monthly prices remain nonselectable
alternatives and leave comparison completion partial. An unlinked normalized
amount does not prove that a quote for a different party was actually read.

A current typed owned-comparison request may bind the exact single source that
was actually displayed. The existing displayed-source resolver remains the only
selector: no hidden, foreign, missing ordinal or additional ID is supplied.
Neutral current-display carriers (for example putting this round's read sources
side by side) do not require new discovery consent. Legacy untyped consent and
pair rules remain unchanged. One-source output explicitly says a second disclosed
source is missing; owned-comparison completion still requires at least two actual
sources. Quoted, hypothetical and denied requests retain their provenance fences.

Default route planning/admission is unchanged. After a real spent current owned
route-node/result reports failure (including provider authentication or terminal
local route limits), the existing source-verification renderer may present
canonical eligible, coherently priced, fully read source facts as a restricted
partial preview. Matching tool-run/source IDs, task/epoch/preference/catalog and
listing-observation failure proof are required. Unexecuted, reserved, foreign,
stale or successful route records do not authorize this fallback. The view does
not set route-deferred state, clear global pause or mark hard commute requirements
met; route policy continues normally whenever original work budget permits.
Authentication failure is stated accurately without exposing credentials.

Explicit user-rejected candidates are excluded by the shared personal-publication
feedback gate in planning and partial/advice presentation, independently of the
canonical candidate-quality decision. DTO proof applies the same gate. Explicit
owned source inspection remains possible without implicitly restoring a rejected
personal recommendation. All-rejected scope is reported as the user's exclusion,
not a hard-condition conflict or market-wide absence.


### Current disclosed source identifiers are server-bound, not model echoes

For current V2 source-inspection or owned-comparison goals, the existing exact
current-quote disclosed-source resolver may supply omitted listing identifiers.
The model's original visible arguments remain unchanged. This normalization
never overwrites nonempty contradictory, foreign, hidden or unresolved ordinal
identifiers; the existing source-inspection strict-subset completion remains a
separate prior contract. A missing-ID explanation can bind only when its own
existing resolver equals one uniquely resolved sibling source goal's scope.
A standalone explanation cannot gain an implicit source set by omission.

The shared V2 source resolver must retain original-message source-act provenance
for both explicit and omitted IDs. A clipped positive quote from “不要请把…” or
“不要比较…” must not authorize reads, even if it echoes a correct disclosed ID.
Reuse existing source-comparison/consultation and genuine-response occurrence
proof; do not add discovery permission, change global STOP, modify V1, or use
new input-specific routing. A later prohibition on pretending unknown facts are
confirmed does not negate the separate earlier affirmative source comparison.
One actual disclosed source remains a truthful partial with the second source
missing, never a completed two-source comparison or an invented new source.


### Original source act compatibility and requested tenancy facts

A typed current source-inspection goal owns its read semantics. Its original
source clause, attribution/conditional scope, exact occurrence and denial guards
remain shared, without an extra imperative-verb whitelist that rejects accepted
source questions such as a request to explain the disclosed provenance/pricing.
The prior nonempty source-inspection strict-subset completion contract remains;
missing-ID inspection normalization is limited to one uniquely selected source,
so an empty plural source set does not become new read authority.

Owned comparisons consume source-validated terms, including passed occupancy
source spans, not just conflict/pending diagnostics. Explicitly requested tenancy
topics are presentation scope over accepted source-goal quotes, never new needs,
permissions, eligibility rules or model-output fields. Known single occupancy
and bed arrangement must remain attributed source facts; neither proves an
exclusive bedroom. Existing gender-source conflicts remain conflicts. Nationality
uncertainty is explicit: flags, language, user identity, employment and student
qualification terms cannot establish an advertisement's nationality policy.

The existing source presentation size limit applies before constructing an owned
receipt. The specific presentation-limit exception yields the existing truthful
zero-source partial outcome, preserves saved needs and original source bytes,
and cannot become a canonical delivered quotation. No evidence truncation,
length increase or extra provider work is permitted.

### Source-content communication and bounded optional dialogue

A current request to distinguish what a disclosed advertisement actually states
from what remains unknown is communication, not adoption of a hypothetical fee
or tenancy rule. A content-occurrence condition needs an explicit source-text
subject or an immediately adjacent, independently owned source question. Its
complete original attribution, denial and occurrence remain checked. Explanation
may consume this communication proof, while canonical owner/task/epoch and
disclosed-source selectors still independently gate every read. It grants no
need write, personal comparison, new discovery, contact, route or resume consent.
Rental-world and future-request conditions remain non-authorizing.

Full note IDs, source-message locators, quotes, status and order remain in the
v2 model view: note IDs are actionable withdrawal selectors, not expendable
metadata. If the complete prepared model packet fails the existing admission
bound, its declared read view may omit the optional previous-user dialogue
entry. It retains the same assistant tail, current message, canonical needs,
full notes, owned source references, schema and tool results. The actual updated
messages and read-view metadata must be accounted again before reservation or
model execution. Mandatory context still too large remains an explicit failure;
this grants no larger quota, extra call or semantic rewrite. Full history, cold
responses and replay remain unchanged.

### Original source-selector scope and quote-shape invariance

A later singular source question may inherit an explicit source selector only
from an independently current, affirmative source-read frame in the same or
immediately preceding original sentence. Every intervening clause must preserve
that frame; a positive topic change, conflicting selector, foreign/quoted,
denied, future or past frame remains unbound. Reuse the existing disclosed-source
resolver rather than trusting model IDs or parsing the unfiltered whole message.
An opaque anaphoric price question cannot become permission to read every
displayed advertisement. Nonempty wrong IDs remain rejected, and explicit plural
source requests retain their existing proper-subset completion contract.

Grouping adjacent owned source questions and communication directives into one
model quote must not change their authority. Every substantive original position
must be covered by complete independently proved original communication atoms;
a conditional premise counts only with its proved full response envelope, never
by borrowing an unquoted consequent. Quotation, attribution, denial and repeated
occurrence boundaries remain original. Source inspection may consume this
communication proof, but canonical current owner/task/epoch/source selectors
still gate every read. It grants no need adoption, personal comparison, global
search/control, route or contact authority.

Ordinary quantity questions such as asking how much a disclosed source states
are communication, not numeric need adoption. Their wh-word does not make a
foreign/past asking act, a denied question or a postposed hypothetical example
current; existing full original-scope and source-selection fences still apply.
# Rejected task-context correction (bounded same-turn extension)

After a structurally valid understanding is rejected for
`TASK.CONTROL_NOT_CURRENT_USER_REQUEST` or `TASK.SOURCE_SCOPE_NOT_BOUND`, a
separate server-only candidate may
retain the original full understanding. It is **not** a provenance-bound parent:
the existing valid-parent correction lane and its source exclusions stay unchanged.
Only `task_context` is expressible on this smaller wire schema. Its goal kinds
cannot expand beyond the rejected proposal and it cannot introduce resume.
Needs, place,
journey and wording remain immutable candidates, not accepted facts. Unknown,
goal-origin, foreign-owner, unobserved-source and global reset/recovery failures do not admit
this lane. No already accepted task purpose or executed sibling is reauthored.

Bind the correction to the same owner/task/run/message/epoch, current preference
revision, actor and accepted-task hashes; persist/rebuild with existing checkpoint
guards. Preparation, merge and restoration require the same server task state
with no accepted purpose, no nodes/proposed actions, no accepted update sibling,
and no inflight model or outstanding reservation. Hash the accepted control,
pause and update-obligation view; a changed control/obligation cannot reuse the
scope. Restore the full candidate and run ordinary control/goal provenance,
strict need preflight, canonical source ownership/selection, task acceptance and
compiler permission checks before any execution. An independently accepted pause
cannot be revoked by correction. Exact wire accounting, original remaining
model/tool/token/time budgets, reservation and replay rules remain mandatory.
Retain first-submit failures; bounded correction is recovery, not a waiver or a
claim that every model proposal or end-user journey succeeds.
# Owned-source price/fee question delivery

An accepted source-inspection question is not delivered merely by reading its
owned source or quoting an arbitrary excerpt. Its current accepted quote may
identify price-basis, deposit, cleaning-fee, electricity and water presentation
topics. This read-only projection creates no needs, filters, read scope or tool
permission and adds no model round. Pricing uses the existing literal monthly
price proofs; a private-room, single-room-scope, same-party proof is required to
explain room-total pricing. Multi-address/room, per-person/bed and missing-party
associations stay explicitly unresolved. Advertised party prices do not establish
couple eligibility, final all-in cost or vacancy.

Fees have no new amount parser: present exact full source terms, identify items
not explicit in the text actually read, and separately label general questions.
Do not calculate deposits, convert usage history into fixed charges, infer free
fees, or join different rooms. These questions share the complete title, description
and source-tag fields once, without classifying or clipping intervening headings
or refund clauses. Topic presence does not assign otherwise unbound conditions
to any particular fee or room. Keep original offsets and trailing conditions.
Price proofs deduplicate only by exact source occurrence, never just amount,
party and room equality.
Every quotation uses the existing same-source occurrence attestation. Final
validation and completion require the full canonical asked-item answer, not an
excerpt alone. Existing reply/model/tool/time limits remain unchanged. Oversized
complete material yields a narrowly caught presentation-limit, zero-source partial
receipt; canonical predicates return false for that specific limit, and the
source-question obligation remains incomplete. No truncation or broad evidence
validator bypass is permitted.

# Returned-observation control-query deadline settlement

Returned-result hydration uses the same original read cutoff and control/lease
fence as execution. A native bounded control-connection query can raise a DBAPI
error before the explicit checkpoint raises the structured deadline exception.
Use the existing execution classification in hydration too: the same read
deadline must have expired, or an existing statement/lock timeout must arrive
within its established millisecond-rounding boundary. Restore the full prior
request-local view and durably fail the already reserved tool through the
unchanged owned-run settlement transaction. Do not publish late observations,
replay tools, expand the deadline, or discard validated needs solely for this
known read timeout. Unrelated database failures still propagate as persistence
failures; genuine parent/lease termination is never reopened.

The real-browser C19 campus-confirmation failure remains preserved and blocking:
its closed-connection log alone did not identify the exact SQL or stack. The
isolated real bounded-socket hydration reproduction proves this reachable gap,
not retrospective certainty about that original failure. Requalify actual
campus continuation under the repaired candidate before deployment.
# Current controls, coordinated optional needs, and missing typed budget

Current permission/aspect may qualify an explicit discovery verb (including
`查房`). A detached restoration still requires its adjacent current search or
explicit advertisement-browsing target in the same complete original envelope.
Trailing source, hypothetical, retrospective, delayed-execution, and restrictive
qualifiers cannot be discarded. Declarative checking is not execution consent.

A fully covered negative-need operator may govern coordinated cooking/private-
bathroom objects, retaining the complete original predicate/operator spans and
the existing whole-report actual-renter/source proof. Positive disjunction does
not establish both requirements. A literal friend as the object of a complete
visitor predicate is not a reported-speech subject; mask only that object for
attribution, never unknown siblings or provenance qualifiers. Shared assessment
semantic revision advances to r6; old verdicts stay readable but not current.

An optional finite `required_budget_argument` request may close a server-observed
readiness gap after an accepted current personal-comparison request. It is not a
rejected user update: there are no fabricated pending targets. Admission requires
exactly budget missing, no paused search, unresolved requirement groups or
non-preference work, and an immutable same-owner/task/run/message/epoch parent.
The wire can propose only budget and its current evidence clause, or empty
changes when unknown. No note extraction, default, sibling rewrite, new control,
goal, source permission or budget expansion is authorized. Full decoding and the
ordinary sole writer still run; this narrow lane additionally requires a matching
actual current-renter literal amount, not a third party's unquoted budget.
Execute only its new delta, never accepted siblings.
Bind merge/checkpoint reconstruction to the exact canonical draft, parent,
control, obligation and work nodes. Permit only one such request per run inside
the original remaining 40-second/4-model/4-tool/40000-token/800-output limits.
Failure or missing input remains partial and cannot trigger an unbounded replan.

## Route-work aliases and final source-pool projection

An owned restrictive route-work predicate accepts transport/transport-time as
the same work target as commute/route, including current continuation modifiers.
Explicit `这次` scope is turn-only; a plain hold persists until an independently
authorized route clear. This never pauses housing search, edits requirements,
creates a trip or turns a generic search resume into route permission. Original
source, quotation, hypothetical and temporal guards remain mandatory.

Source browsing can retain a full pool without warming personal-plan decisions.
Its final response transaction must reuse the existing synchronous literal
projection scope before evaluating the full per-row decision-map argument.
All retained rows still receive current canonical assessments; neither source
membership nor candidate/offer coverage is cut for speed. Only exact immutable
literal projections are reused, not accepted state, actor identity, permissions
or producer verdicts. Keep the existing bounded keys, non-serialized lifetime,
exception cleanup, and per-candidate/current-owner/state/catalog validation.
Qualify with the full recorded pool and equal canonical outputs, then actual
browser-submit/readable-response and persisted settlement times. PostgreSQL
transaction-default event timestamps do not identify individual function costs;
an offline CPU profile does not itself measure live SQL waiting or an API SLA.

### Saved-budget discussion is not an advertisement price

A factual hypothetical-budget answer may restate the exact accepted budget and
separately say it will not search/read advertisements. In the answer-only,
accepted-budget-equality price check, a complete standalone no-discovery clause
is not evidence that the budget amount is an advertised offer. Mask only that
closed clause in the local exclusion view; retain every other clause, named
source, room/offer assertion, original text and numeric offsets. Unknown suffixes,
different or unsaved amounts and adjacent actual offers retain normal source
validation. Raw advertisement parsing and all control/write permissions are
unchanged. Qualify the original full draft through finalization, both structured
transports, a cold SQL read and inert replay, then real multi-turn execution.

### One bounded factual-presentation correction after final rejection

A source-free factual answer rejected for monthly-price grounding may receive
one answer-only correction through the existing V2 cycle. Preserve the original
draft and first finalizer proof. The closed wire contains only reply and factual
intent; server adaptation reuses the ordinary final-answer decoder and complete
finalizer. Raw state/source/tool fields, even null or empty, and native calls
other than one `respond` are rejected before any business decoder or control.

Preparation requires current factual-only goals, no current tool nodes, action
proposals or unresolved/accepted updates, and no in-flight model reservation.
Historical incomplete work may remain but gains no activation. Fence the owned
task/run/message/epoch/base, accepted state/actor/goals, controls and work refs.
Persist the attempted-once marker, original draft, proof and binding before
admission; review mode bypasses planning/compiler/proposal correction entirely.
Use the unchanged cumulative input admission, reservation, usage, deadline,
four-model-call and 800-output limits. Valid first answers need no extra call.

An invalid, failed, malformed or unaffordable correction cannot open another
understanding or presentation attempt. On restore, missing/stale proof fails
closed; an uncertain reservation or already spent review is never retried. An
owned pre-reservation, no-write checkpoint reconstructs the original accepted
state rather than advancing an empty patch's final-commit revision early.
All ordinary source/price validation still applies to the corrected answer.

### Optional reference admission preserves primary route observations

Keep the original primary candidate set, order and first-reference checks. An
optional additional reference may start only if the same comparison deadline's
remaining work allowance covers the caller's minimum address/route pair window.
Derive that minimum from the original configured provider timeouts through the
known transparent memo/cache/budget wrappers, not from a deadline-clipped HTTP
timeout or a cache's fallback wait setting. Unknown caps withhold optional work;
ample original time still permits refinement. The current conversational pair
uses the actual 3-second address and 3-second route caps, not an assumed 0.8-second
address cap from a different provider path.

Record insufficient/unknown optional windows separately from primary failures.
Retain each completed primary's original source/reference binding and disclose
unexamined alternate reference points. No globally fastest/nearest, complete
reference coverage or certified doorstep fit follows from this conservative
admission. Cached extra references may be skipped too: this is not a claim of
equal reference coverage or improved latency. The minimum pair is not an upper
bound on resolver fallbacks, cache waits, SQL, fences or encoding; original
absolute deadlines, cancellation and atomic late-result rejection still apply.
Do not enlarge the managed deadline, call/token limits or terminal reserve.

The private observation codec may return exact native JSON scalar types without
per-leaf encode/decode work. Keep complete recursive model/dataclass fields,
including excluded evidence, and the existing Enum/custom-scalar fallbacks.
Whole-payload equivalence and controlled clock checks are not proof of the
original exception's precise stack or a live service SLA; actual route delivery
still requires independently checked browser and cold-source evidence.

Reference coverage must reach the user-visible reply, not just an internal
instruction or primary-candidate counter. From the same current, owned reference
observation, publish that other advertised reference points remain unexamined
and ranking covers measured references only. Keep this disclosure separate from
property-access/doorstep uncertainty and from the departure-time numeric proof.
All shared reference-summary renderers, including previews, diagnostic/retained
answers and already-conveyed measurements, must carry the common annotations.
Appending missing scope is idempotent and cannot repair a false numeric claim,
relax expiry/ownership/source guards or trigger another route/provider request.

### Rejected source-question quote recovery

A rejected composite source-inspection or explanation quote may use the existing
task-context correction wire only when an independently current request atom is
entirely inside that same exact rejected occurrence. This expands recovery
eligibility, not acceptance or source authority. Topic fragments, quoted or
foreign speakers, hypothetical/denied/retracted text and neighboring or different
repeated requests cannot supply eligibility. Keep changes, place and journey
absent and control unchanged. The model, not the server, reauthors the quote.

Preserve every goal and context field except quote/occurrence, including goal
count/order, kinds, source IDs, facets, original-text flag and modality. Each new
bound span must remain inside its corresponding original span. Rerun ordinary
current-user binding and owned source-selection checks before any tool executes.
Use the existing owned, zero-execution checkpoint/correction flow and unchanged
cumulative input admission, actual usage, call/output limits and deadline. An
unaffordable correction stops before another provider call or source read.

Within this recovery only, each corrected goal must retain all existing finite
source-question topics from its original proposed quote (price basis, deposit,
cleaning, electricity and water). This is a conservative no-omission restriction,
not acceptance of the rejected quote or a source of presentation authority.
Compare corresponding goals separately; another goal cannot donate a missing
topic. The model must supply a current, contained quote itself. If a foreign or
denied topic cannot survive those existing origin checks, recovery remains
blocked rather than inventing permission. Ordinary non-recovery requests and
the presentation topic vocabulary are unchanged; this is not a general proof
that all semantic omissions have been eliminated.


### Current discovery resume with an unresolved source component (C29)

Deliberate V2 policy change: the previous full-purpose-binding prerequisite for
resume is narrowed only when the same current proposal retains a separately
validated `personal_comparison` request. An unbound source-inspection, owned
comparison or explanation component remains a non-authorizing unresolved
obligation; it cannot donate IDs, source access, criteria or execution authority.
Reconciliation may preserve the original resume quote/span unchanged, but must
not itself unpause or use the independent STOP-only control path for resume.
Normal owned purpose acceptance must revalidate current goal/control provenance
and preserve accepted current STOP and prior paused-extension restrictions.

Source-only, factual-only, needs-only, historical discovery, missing resume proof
or rejected personal requests do not receive this exception. Clearing a route
restriction still cannot resume global search. `owned_comparison` means comparing
already disclosed advertisements; comparison during new discovery belongs to
`personal_comparison`. Pending source failures neither authorize reads of bad IDs
nor imply source comparison completion. Model/tool/token/deadline limits and
readiness checks are unchanged.

The transport description distinguishes bound disclosed-ad comparison from new
discovery concisely. Descriptive wording is part of actual input accounting;
equivalent clarification must not add redundant schema prose that prevents an
otherwise unchanged request from entering the existing budget. Keep the full
schema constraints, exact source context and current-user evidence, conservative
byte/framing accounting, cumulative actual usage and output allowance unchanged.
Controlled boundary fixtures are not reconstructed live packets or business
acceptance; a new frozen real journey must still close any observed regression.


### Composed current household and source-only control proofs (C29)

An inclusive speaker apposition (for example, 我们母女) can prove current
speaker membership but supplies neither a default quantity nor actor identity.
The actual literal count, current ownership, selected predicate, whole-report
modality and coupled budget guards remain mandatory. A closed negated rental
object alternative (not renting a whole unit or separate beds) must not negate
an independently asserted actual household count. Unknown tails, denials of
actual occupancy, quoted/foreign/hypothetical statements remain rejected.

A complete current composite source question may use its independently owned
source-selector frame; the unchanged canonical selector must still bind the
actual disclosed source. Model-supplied IDs alone grant no access.

The same adjacent original frame constrains non-anaphoric questions as well as
anaphoric ones. Resolve the proven frame's exact occurrences with the existing
literal disclosed-source resolver; colon punctuation is not a new standalone
speech act. Every frame selector must bind the same single source. An explicit
question ordinal, known source name or source-reference scope must agree with
that frame, including plural names and hidden/unmentioned references. Invalid
reported, hypothetical or denied ordinal frames cannot be discarded to obtain
broader quote-only scope. Never repair a wrong nonempty model ID. Existing
literal plural selection completion is unchanged outside this singular frame.
An ended prior sentence that is only a statement or ban does not contaminate a
separately current explicit source request in the next sentence, whether its
existing canonical selector is singular or plural. Require
that request's own canonical selector and normal current-act proof; it cannot
borrow the prior ordinal to resolve an ambiguous question or escape a denied or
hypothetical same-sentence frame.

These shared household ownership/report changes advance the assessment
producer semantic revision to r7. Existing r5/r6 payloads remain readable and
unchanged but cannot supply current verdict/snapshot authority; rebuild through
the ordinary source/context-bound assessment path, never restamp old verdicts.

Before any V2 tool dispatch, newly proposed unverified notes alone may remain
pending with rejected typed requirement groups for the existing owned bounded
correction. Preserve the complete original notes/base and unresolved targets;
preflight is not a saved-note receipt. A valid merged correction writes the
notes and corrected requirements once through the same strict writer. If
correction is unavailable, retain unresolved work rather than claiming it was
saved. Independently valid typed values, profile, acknowledgements, controls or
withdrawals retain immediate dispatch. No existing tool call is exempted from
the unchanged budget, and no rejected entity proof is accepted by this ordering.

A current exclusive source-response act and an adjacent same-sentence ban on
new search are turn-local: they neither persist a global pause nor resume a
previously paused search. Explicit pause/stop and independent durable search
bans retain their existing restrictive meaning. A quoted/foreign source act
cannot neutralize an independently owned search ban. This does not authorize
new search, routes, preference updates or external contact.

### Adjacent owned source questions are presentation coverage only (C29)

Source inspection distinguishes the latest saved reply from the latest proved
source presentation. For an owned generic source ordinal/result reference, use
one newest valid display-sequence group in its original order; a later factual
or pause-only reply does not erase that presentation. Do not union older groups.
Explicit literal latest-answer/presentation-role scopes keep their existing
reply-sequence filtering, including an empty result after a source-free reply.
Unknown, mixed or future sequence metadata cannot supply authority.

An already proved V2 current source act/frame reuses the same canonical literal
ordinal/name resolver without a second legacy topic classification that can
discard its selector. A singular read carrier may be inside the complete goal
quote before its colon, with exact original occurrence/provenance checks; its
question's explicit names or ordinals must agree with that carrier. Known
source names inside the carrier itself must also agree with its ordinal;
ordinal priority cannot hide a contradictory or plural named selection. Reuse
the existing exact/longest alias rules for rejection only, including owned
older references without granting them current read authority. This shared V2
literal-selector consistency floor applies equally to independent questions
without a carrier; valid explicit plural scopes remain plural. Wrong
nonempty model IDs, unshown IDs, noncurrent frames and conflicting selectors
remain rejected. No discovery, resume, preference, budget, schema or assessment
semantic-revision change follows from this source-reference repair.

The P first-failure development contract retains original current source
questions containing source-content listing verbs (另列 / 列出), disposal-object
communication (把…分开说明), and an explicit unstated-content response directive.
The disposal-object projection admits only a closed nominal-head/modifier and
nominal-coordination grammar, including attributives ending in 的. It must not
consume arbitrary text before the response verb: independent actions and their
result or sequencing complements (including 找出来/查清楚/完成后) are not nominal
objects. This bounded communication grammar grants no business facts or I/O.
Each complete communication atom must pass its original occurrence proof. A
first-atom suffix may drop only a carrier when that suffix independently passes
the same full-message proof; an incomplete last condition cannot borrow its
unquoted consequent. No source ID, need adoption or execution permission follows.

A subject-copular actual renter declaration (X是实际入住人) has the existing
predicate-copular role semantics, under the unchanged full-report provenance and
competing-role fences. A singular third-person count can refer only to the
already proved actual renter, never establish a role or lend the poster's
attributes. These shared actor semantics advance assessment revision to r8;
prior r5/r6/r7 payloads remain readable but stale, never restamped current.

A single accepted current source-inspection goal with exactly one owned source
may provide the referent for an immediately adjacent anaphoric communication
question. Keep the accepted goal and exact current occurrence; reuse the current
response and owned-presentation speech-act proofs. Only its own sentence suffix
or immediately next sentence may contribute. Unknown intervening assertions,
other source ordinals or known other-source names, quotations, reported/past,
denied and hypothetical questions cannot donate topics. This read-only view
neither selects another ID nor authorizes reads, search, routes, control or needs.

Canonical source consultation and its completeness check consume the same
bounded question view. Answer room-versus-bed, occupancy and price basis directly
from existing same-source monthly/room proofs and exact canonical occupancy
condition occurrences. Retain explicit occupancy rules, including counts beyond
price-party support, as original wording rather than a new numeric classifier.
A price tier is not a maximum-occupancy proof or confirmation that this household
is accepted. Unresolved room scope and unwritten terms stay unknown. Full source
quotations, occurrence attestations and the original 4000-character final-answer
limit remain unchanged; do not truncate conditions to make the answer fit.
Source-only price/occupancy renderers must refer neutrally to the intended
occupants. An advertised two-person price never establishes that the requester
or current renter is a two-person party, including single renters, unknown
counts and nonresident helpers. Preserve the exact advertised price tiers and
occupancy restrictions, unknown eligibility, original source occurrences and
unchanged saved people count; do not manufacture a user identity from a price.

### Factual budget receipts and denied source labels (C31)

For an accepted V2 factual-only answer without listing IDs or citations, a
complete nonnumeric clause denying that a number is an advertisement price is
not a positive source antecedent. A closed no-read clause, including conjunctions
and reference to the discussed hypothetical (为此 / 为这个假设 / 为这一假设), does not
assert an available advertisement. Use an answer-only, offset-preserving view;
unknown clause tails, affirmative offer claims and known source names remain
visible to all ordinary monthly-price/source checks. A stated unchanged budget
must not substitute a different monthly amount for the actually saved value.

Do not rewrite the source producer, actual reply, original proposal or saved
needs. Do not waive current factual ownership, mixed/source goals, selected IDs,
citations, numeric source evidence, correction checks or cumulative budgets.
All original first-result fixtures remain byte-identical. Safe original drafts
must pass directly with one call, not be kept invalid to exercise a review. The
existing bounded-review defenses use a separately marked genuinely unsupported
offer: retain exactly one repair attempt, no third call, cumulative-budget,
inflight/ownership and inert-replay negative assertions unchanged.
A controlled explanation must reach HTTP and cold
storage with inert replay before a newly frozen real journey is admitted.

### Original C34 delivery recovery (C35)

The source-only no-new-search control remains turn-local. Reject a proposed
durable pause when that is all the original message says; do not resume an
already paused task. Bounded correction must retain the legal source purposes
and use unchanged control, not repair identifiers or weaken this restriction.

A closed pair of informational relative nominals may request separating known
and still-to-be-confirmed information. A shared nominal head such as “部分” is
required on the latter; arbitrary objects, completed-action/result prefixes or
trailing execution clauses are not response-only. “原文只写了…” is source-content
occurrence, not adoption of a rental-world premise. This grants no contact,
search, change of needs or source identifier authority.

Split source explanations may resolve against their complete independently
owned original question and its immediately adjacent singular read carrier,
including a current explicit explanation of an advertisement ordinal. A
source-content conditional response may use that immediately preceding question
and the same carrier. Do not skip an intervening topic, infer a source from a
model ID, union historical groups or override conflicting names/ordinals. Keep
the canonical selected IDs, original source ownership and wrong-ID rejection;
unrelated explanations retain their existing resolver.

A source explanation is delivered only when the exact canonical owned-source
answer covers the complete requested source questions/facets and cites the
same canonically selected listing IDs. A successful detail read, plausible
model prose, missing citations or a retained-fit response from another scope
cannot substitute for this proof. Keep every explanation goal in the completion
ledger, including the requested known/unknown separation.
An unrendered question cannot earn completion through the no-question validator's
vacuous success; the original framed question needs actual recognized coverage.
For this new completion adapter, topic keywords are not whole-request coverage.
Consume the entire original question through closed predicates for the existing
two-person same-room acceptance and room-total/per-person/per-bed price-basis
material. Every coordinated predicate and alternative must be supported; an
unknown conjunct, restriction or embedded question keeps explanation pending.
The explanation's own quote must independently consume a supported predicate
or the closed known/unknown communication form. A supported preceding question
cannot complete an unrelated conditional explanation. Other explanations keep
the existing retained-response path; this adapter grants no execution authority.

Before any current-run I/O, accepted unverified notes accompanying rejected typed
requirements may stay pending for the existing bounded correction. Preserve the
notes and rejected target obligations, then combine valid corrected requirements
and original notes in one ordinary strict writer. No call is exempted from the
budget and no note is advertised as saved before commit. Independently accepted
typed values, profile/control changes, withdrawals or already dispatched work
retain immediate ordinary processing.

In the answer-only price view, an explicitly named rent ceiling matching the
accepted budget is a saved requirement, not a listing offer. Keep the existing
whole-sentence offer/source exclusions and wrong-amount guard. The raw monthly
source parser remains unchanged.

These shared response/provenance changes also feed source-passage ownership
through `rental_user_choices`; advance the assessment semantic epoch to r9.
Historical r8 and older verdicts/snapshots stay readable and byte-preserved but
cannot regain current authority without an ordinary context-bound rebuild.

### Original C35 literal destination evidence recovery (C36)

The existing typed destination contract copies the whole contiguous supplied
street/postal address. A lexical clause index may point at the beginning of this
one atomic address assertion; it must not truncate that exact value at its postal
comma. Reuse the existing explicit-address grammar and current ownership,
uncertainty and postposed-attribution guards to retain only the original
contiguous address evidence. The selected clause must start that assertion and
contain the value's start. No preceding clause, alternate address, normalized or
provider-derived value, residence field or unrelated statement may be borrowed.
The strict entity writer, exact model value, field, strength, current purpose,
source identity, budget and provider verification remain unchanged.
An accepted raw address remains an unverified endpoint need, not proof of a
campus/institution relationship. Keep the stronger accepted-current-campus
relation binder and all its existing negative cases unchanged; a separately
affirmative raw address does not itself confirm a denied/unconfirmed campus.

An original now-safe literal proposal takes one ordinary writer directly; do not
force it to fail to retain historical correction counts. Preserve original
failures and fixtures, and use a separately labelled truly unsupported value to
retain bounded correction, notes preservation, no free call, no-budget and
checkpoint defenses. Actual spent15571 and a denied prospective30884 against
remaining24429 are different measurements; never report actual40000 exhaustion.

### Personal transport timeout diagnosis (C38)

Preserve the existing full-stream acceptance and rejection contract. A completed
frame is necessary but must not bypass duplicate-terminal, subsequent-failure,
bounded-content or delta/terminal consistency checks. Distinguish timeout before
and after a validated frame with bounded, non-sensitive phase/terminal-seen/
remaining-time/kind diagnostics. This is observation only: unchanged error code,
unknown reservation, no usable generation, no retry, model/budget/permission
expansion or reinterpretation of historical failures. Pure simulated tail
timeouts do not prove that an original failed remote call received a terminal.

### Quoted source term and current outer question (C39)

A current user may ask what a fully quoted advertisement term means, or whether
it denotes a payment period. A source-statement carrier followed by a complete
quoted literal and a visible outer copular question is communication only, not
adoption of the literal's commands/negations or source facts. The earliest
reporting operator still owns scope: third-party questions and historical
self-questions are reports, not current requests. Keep denial, example,
conditional, quoted-only, incomplete-literal and exact-occurrence boundaries.
Do not modify ordinary current-act, source-ID/selector, need-writing, execution,
resume, model or budget authority. A factual reply remains subject to ordinary
delivery validation; source success/HTTP200 alone is not delivered completion.

This shared ownership predicate feeds decision-source provenance, so fence new
assessments/snapshot contexts with semantic revision r10. Preserve r9 and every
older payload as readable but stale; never restamp stored evidence. Raw parser
inputs/version are unchanged and require no raw-source backfill.

### First-wire exact schema factoring cost (C40)

Repeated small validation subtrees may be profitable even below a character
threshold. Keep the existing `_wire_shared_` compiler namespace and original
named definitions; rank trials using the actual UTF-8 encoded reference and
definition-key costs, accepting only a strictly smaller complete schema with
exact inverse equality. Preserve descriptions, literal data, discriminators,
required/nullable constraints and full server models. Hoisting must not break
deep JSON pointers: only canonical references to existing root definitions are
eligible for this compiler; unknown, deep or nonlocal references conservatively
leave the schema unchanged, as do existing unsafe scopes and reserved collisions.

The original C39 N preflight failure remains historical. Where the original
request body was not retained, distinguish recorded admission metrics and pinned
schema from an explicitly reconstructed context with an unrecovered transient
clock/hash. Exact schema inverse/byte delta, unchanged non-schema fields and
actual prepared admission/transport bytes support controlled regression, not a
claim of recovering the original wire or completing the real task. Keep all
existing model/tool/time/output/cumulative bounds and unknown-reservation/replay
guards; safe encoding savings are not a general capacity guarantee. Require the
ordinary frozen-candidate USED and new unseen acceptance gates before delivery.

### Same-source content contingency presentation and completion (C41)

A model's short accepted source-inspection quote cannot erase the immediately
adjacent, independently owned source-content explanation request in the original
message. Reuse the existing content-contingency communication proof, exact
original spans, unique accepted owned source, strong-sentence adjacency and
selector/topic/attribution/denial fences. This changes presentation and completion
only; no new source read, need, discovery, contact, route or control is admitted.

Communication ownership alone is not renderer coverage. The fee renderer covers
only a completely consumed list of supported fee objects and a closed request to
separate stated material from unknown/ask-owner items. Word meanings, character
counts, arithmetic, unknown conjuncts or extra predicates cannot borrow a fee
word from the antecedent as proof of delivery. Renderer and completion consume
one shared source-presentation coverage. An attached current request outside the
renderer's proven coverage remains incomplete: retain the valid source read and
an exact canonical partial receipt, while the active source goal records missing
question coverage rather than falsely reporting delivered. Do not synthesize an
explanation goal or demand another model call. Preserve original failure chains,
ordinary current-act permissions, schema, semantic assessment revision r10 and
all existing budgets. Historical replies/checkpoints are never rewritten.

When the model already declares a separate valid explanation goal for that same
whole content-contingency occurrence, retain it. Its completion may consume the
same exact-span, same-source presentation and closed fee-predicate proof, with
all canonical answer, facet, question, selected-ID and citation checks still
required. A recognized antecedent topic alone cannot complete that explanation.
Unsupported requests remain partial with their real missing completion proof.
Fresh persisted completion/checkpoint, actual cold restore and full replay must
preserve every single/dual-goal status without recomputation or fake delivery.

An accepted explanation quote remains an original-occurrence request pointer:
whole-envelope, full consequent, omitted polite prefix and legal clipped request
pointers can map by exact original span and current-response proof to the same
already proven consequent/envelope. Only the full envelope proves coverage;
unknown conjuncts or extra predicates cannot disappear through a clipped quote.
Nominal fragments gain no request authority. No text-only substring mapping.

Every accepted base source-inspection occurrence must consume this same whole
content coverage before any unique-source/adjacency early return. Full-envelope
source quotes, adjacent narrow quotes, and multiple accepted source goals cannot
route unsupported condition objects or extra predicates through legacy keyword
projection and report completion. Keep canonical source IDs/read authority and
all accepted goals; unsupported requests receive the same truthful partial proof.
