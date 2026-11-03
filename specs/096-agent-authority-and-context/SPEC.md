# SPEC096 — Composable goal authority and bounded model context

Status: implementation and regression verification in progress; not deployed.
Authorization: 2026-11-03, owner requests direct Codex implementation and system-level
optimization instead of further case-specific OpenClaw repairs.

## Diagnosis and scope

SPEC095's intended boundaries are still correct, but implementation has coupled
three separate decisions: whether a goal is genuinely expressed by this user,
whether its effects may execute now, and whether its result reached the user.
`bind_task_proposal_v2`, canonical reconstruction, the compiler and finalizer
independently reinterpret these decisions. A global pause can reject a complete
understanding containing valid needs and a useful question. Full-schema repair
then competes with the same turn's remaining budget. Mixed-goal finalization also
chooses a dominant goal before deciding whether independent communication survived.

C41 F2 is retained regression evidence, not the design's special case. The
acceptance matrix must cover combinations of needs, communication, discovery,
owned-source reads and independent travel, with both current and inherited pause,
correction, cold restore, partial failure and idempotent replay.

## Architecture decision

Retain the modular monolith, existing typed model transport, workflow leases,
PostgreSQL, preference writer, tool registry and durable checkpoints. No framework,
new service, autonomous external communication or new model provider is required.

1. **Meaning:** the model proposes goals and exact evidence. One goal-origin
   policy validates occurrence, speaker, polarity and modality. A separate current
   pause blocks discovery effects, not an otherwise affirmative housing objective.
   Locally denied, hypothetical, reported, foreign and stale occurrences still
   cannot become accepted goals. The backend never relabels a comparison as needs.
2. **Effects:** one typed capability policy is consumed by planning and tool
   admission. Accepted goals are necessary, not sufficient: pause, route scope,
   readiness, unresolved writes, owner/source boundaries, budget and idempotency
   still decide execution. Validated requirement saves and explicit owned-source
   communication remain independent of blocked discovery. No partial resume is
   accepted from a rejected understanding.
3. **Delivery:** a suspended goal remains pending; it cannot suppress independently
   validated communication or claim successful search. Final wording, completion
   ledger and replay must agree. No automatically selected campus or invented
   state may replace a question requested by the user.
   Price-example validation and bounded factual presentation review consume the
   same communication policy. Suspended discovery does not turn a hypothetical
   example into an advertised offer; source attribution, arithmetic, saved-budget
   equality and all existing review ownership/write fences remain enforced.
   Retained-goal provenance uses the same origin policy during cold restoration;
   retaining an objective never activates it or bypasses current pause and the
   existing owned-question/current-answer continuation proof.
4. **Context:** exact current input, authoritative accepted state, unresolved goals,
   tool observations and remaining budgets have distinct roles. Use the smallest
   existing typed response contract appropriate to the next step; do not repeat
   full understanding merely to express a result. Measure actual submitted wire
   before a call. Context reductions cannot discard authority or secretly increase
   the 40-second / 4-model / 4-tool / 40,000-token / 800-output constraints.
   The final presentation schema excludes task context entirely, including null
   control fields. A server guard also rejects any attempted purpose/action change
   before applying control or preflighting writes. Native and JSON transports share
   this boundary; old response records remain readable through compatibility types.
5. **Control evidence:** an exact quote is evidence for an effect, not a requirement
   for one particular comma segmentation. Any compositional control admission
   must prove the entire original scope and every conjunct, including qualifiers;
   clipped denials and quoted permission remain non-authorizing.
   Composition requires an existing explicit resume atom followed by complete
   current discovery goal occurrences. The model supplies those goals; the server
   neither invents a search intent from a keyword nor discards an unproved conjunct.

These rules supersede only SPEC095's conflation of pause with goal-origin rejection.
Historical V1 records, failures and evidence remain readable and preserved. Canonical
V2 reconstruction must use the same policy as live admission. Existing assessment
identities must not silently reuse proofs if their semantic producer changes.

## Migration and verification

- Inventory and replace duplicate authority checks in live binding, canonical
  acceptance, planner, tool gate and delivery; an unused abstraction is insufficient.
- Keep changes in bounded coherent slices, with demonstrated before/after behavior.
  Preserve original untracked recovery fixtures; repair demonstrably invalid test
  assumptions separately from implementation results.
- Test cross-product invariants and original traces on both transports; validate
  zero forbidden calls, single writer, persisted state, cold reconstruction and
  replay. Run backend lint/regression and relevant Web/build checks.
- Real-model and browser acceptance remain distinct from controlled I/O tests.
  Upstream quota failure is a blocked external gate, never a passing result.
- Preserve original 140 tasks, 921 listings, core12 and media. No live QA replay,
  database reset, blind deployment or weakening of protected CI.

## Measured execution follow-up

The first real-browser cohort exposed a mixed-goal delivery gap: factual
finalization reserves time although an initial draft can suppress the final
authoring step. Final-author admission, reservation and delivery accounting must
agree about outstanding observations and goals, within the existing deadline.
This remains an open acceptance item, not a successful delivery.

Mixed factual delivery is an independently validated presentation component.
After new committed observations, an earlier understanding draft is stale for
authorship. The final author receives the observations and answers the factual
goals; canonical housing renderers retain ownership of housing comparisons.
Validate the factual component before composition and again at final validation.
It cannot select listings, transport advertisement citations, assert route plans,
or acquire canonical source-quotation exemptions. Ordinary claim validators
remain active; only the sibling housing-completion obligation is assessed on
the housing component rather than on the factual component. A rejected component
leaves its goal incomplete without erasing a valid housing result. Never claim
delivery merely because an initial draft exists or a lookup succeeded.
Final factual authorship receives the exact current request and accepted-state
packet plus complete place observations (including failures and ambiguity).
Housing advertisement and route batches remain persisted and server-rendered;
they are not copied into a factual author that cannot cite or select them.
This read view must pass the unchanged measured input-admission gate. Successful
preference saves alone do not invalidate an understanding draft; the existing
deterministic save receipt remains responsible for the actual writer result.

Profiling the whole-inventory locality regression found over 21 million
`place_key` calls, primarily repeated normalization of static station aliases.
Compile immutable exact-match catalog indexes once per process. Preserve catalog
first-match ordering, bare-area assumptions, explicit-station semantics and the
provider fallback. Never cache user text, infer coordinates or use substring
matching. Because this catalog participates in the raw-parser fingerprint,
refresh derived projections before evaluating a new live candidate; original
source records remain unchanged. Verify output equivalence and measured runtime.

## Rejection containment after fresh acceptance Q

The first Q submissions are failed acceptance evidence and must remain intact.
A structurally valid model envelope can contain several independent semantic
errors. Preparing a smaller context correction must decline when its retained
need arguments are invalid; a secondary argument error must not escape as HTTP
500 or prevent recording the original model result. This is a typed boundary,
not a catch-all that hides infrastructure or programming failures. A separately
proven current pause survives malformed need arguments, while rejected needs,
resume requests and external actions gain no authority. Test compound failures,
the actual transport/lifecycle, usage accounting, persistence and replay.

Correction packets must expose the actual field-level rejection diagnostics,
including evidence failures. A repeated unsupported proposal is not progress.
The writer keeps ownership and validates the corrected evidence normally.
When no owned historical or current listing exists, an unbound source request
terminates with the existing truthful source-gap receipt and pending obligation;
model retries cannot supply absent evidence. It remains incomplete, never a
successful source comparison or permission to search.

An independent factual place lookup must be explicitly declared as a bounded
read effect on the current factual goal, with an exact current-user place name.
It does not depend on complete housing intake or unpaused housing discovery.
The compiler and actual tool gate must authorize the same query, once, with
normal owner, deadline and call budgets. A generic factual goal grants no read.
Quoted, denied, hypothetical or historical place text cannot bind the effect.
Factual lookups use generic provider resolution, never implicit campus defaults
or destination expansion. Their real observations trigger fresh factual wording;
failed or absent evidence remains unknown and cannot be reported as verified.
No new listing search, route, source scope or preference mutation follows from
this read effect. The exact effect is part of the durable goal identity.

Schema size is part of execution reliability. Use compact standard local
JSON Schema definition names for exact shared subtrees; preserve both previous
and current reserved namespaces, collision guards and inverse expansion. The
full validator, descriptions, enum literals and reference semantics remain
unchanged. Measure complete submitted requests and keep the existing admission
limits. Adding an independent effect must not prevent unrelated later turns
from fitting their model input budget.

## Current-turn effect lifetime

A current-user prohibition explicitly limited to this turn blocks discovery in
the same shared effect policy used by compiler, tool admission and completion.
This supersedes the earlier A08 expectation that “这轮不要再找房或测路线”
creates a durable pause; the original message and zero-I/O/replay checks remain.
It does not mutate the durable search pause or erase an accepted long-term goal.
Independent requirement saves and explicitly requested factual place reads remain
allowed. Cold replay must preserve the original result; later turns recompute
their own temporary restriction while retaining any separately durable pause.
Quoted, conditional, reported and historical prohibitions supply no authority.

The factual presentation packet states the existing closed hypothetical-arithmetic
contract before generation, rather than relying on a later retry to discover it.
Keep all numerical, source and saved-budget validators. Do not skip final authorship
solely because the initial understanding contains text: a promise is not an answer.

## Design references

Mixed factual-component rejection may use the existing single answer-only review.
Its record binds the original rejection, exact draft, owner, turn, accepted needs,
goals and execution state. Housing work remains frozen; this review cannot invoke
the compiler, tools or preference writer. The factual read view excludes housing
batches and retains the unchanged measured deadline and token limits. Every
repaired component passes ordinary claim validation and delivery accounting again.
An unavailable or unsuccessful review leaves housing intact and factual work pending.

Current save-and-stop conjunctions are restrictive control evidence; only the
existing writer may accept their need values. Qualified search resumption retains
the whole current affirmative scope, including denial checks on its original
clause. Neither a quoted nor hypothetical command grants control. Explicit current
professional status may carry nationality or ethnicity modifiers, but those opaque
modifiers cannot absorb another subject, assertion verb, negation or temporal role.
The evidence clause is still checked by the existing renter-ownership validator.

The live V2 understanding schema exposes execution control only in task_context.
V1 control/response quote fields remain readable for historical records but are
not requested inside new requirement deltas. Scoped correction and group-level
writer rejection must not be bypassed merely because a model repeats a legacy
control field. Negative-necessity route requests are restrictive, not permission
to perform optional route work. Exact source reads remain bounded to disclosed
owned IDs, including a literal current-view modifier; they do not become catalog
discovery merely because both capabilities share the same SQL reader.

Evidence validators distinguish whole predicates from incidental characters:
an exclusive singular residence predicate may prove a proposed count of one,
while bare pronouns, ownership, additional residents and nonactual reports cannot.
Closed coordinated no-pet/no-visitor predicates retain their complete actor and
modality scope. Nominal characters in words such as 区别 are not prohibitions.
Final factual authors receive the actual place-source handle/type mapping;
a preference-writer receipt cannot satisfy place-proof delivery. A successful
factual review is recorded independently of pending sibling housing goals.

- [Anthropic: Building effective agents](https://www.anthropic.com/research/building-effective-agents):
  simple composable workflows and explicit tool interfaces.
- [Anthropic: Effective context engineering](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents):
  curate high-value state within finite context rather than accumulating instructions.
- [Anthropic: Scaling Managed Agents with stable interfaces](https://www.anthropic.com/research/managed-agents):
  keep model reasoning, execution and durable state behind stable interfaces.
- [OpenAI: Guardrails and human review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals):
  enforce controls at actual tool boundaries, not only at agent entry.

These references motivate the design; they do not prove this implementation passes.
