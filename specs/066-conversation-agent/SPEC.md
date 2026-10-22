# SPEC-066: Model-led rental consultation

Status: implementation; no intelligence/production acceptance claimed.

## Goal and boundary

Replace the extraction/repair/questionnaire authority with one bounded conversational
agent. Optimize tenant fit and informed choice, never conversion. Preserve the modular
monolith, PostgreSQL authority, ownership, releases, inventory, workers and media.
No new model vendor, paid service, autonomous contact/payment or infrastructure.

## Architecture contract

1. Exactly one path per authoritative HTTP request, selected by backend opt-in AND
   immutable release policy conversation_engine=model_led. Unqualified defaults keep
   the legacy controller; protocol support is NOT evidence of dialogue quality.
   Existing releases/model choices and personal membership scoping remain unchanged.
2. Provider-independent typed actions with explicitly qualified native function
   transport on the existing adapter. Real JSON-envelope failures and native capability
   proof are retained; protocol support is not inferred from an OpenAI-compatible URL.
   The JSON envelope is an explicit compatibility option, never automatic fallback.
   A registry dispatches allowlisted actions; no arbitrary SQL, URL, filesystem.
3. Owned context includes canonical preferences, task-scoped original user reports,
   bounded recent paired dialogue, unresolved notes and actual tool observations.
   Questions are not preference edits. Mixed question/update turns are supported.
   Each planning step refreshes its single leading system packet from accepted staged
   state. Explicit user-authorized search reset clears current requirements/concerns
   and advances a read-view context epoch, never deletes persisted dialogue or audit.
4. Model chooses direct response, preference proposal, search, detail or place lookup.
   A no-op is valid. Never supplement a proposal with regex-extracted requirements.
   Deterministic code validates submitted changes but does not rewrite their meaning.
5. Preference proposals are staged against the original revision. Read tools use
   the staged snapshot; all accepted changes and the final conversation turn commit
   atomically under the original revision and lease fence. Tool success says staged,
   not persisted, until commit. Rejected proposals leave staged state intact.
6. Ownership, permission, release authorization, tool/model/time budgets, idempotency
   and terminal workflow status are enforced server-side. No model call under a DB
   write lock. Provider/validation failures are explicit observations, not fake facts.
7. Search uses deterministic canonical projection, eligibility and ranking. The model
   cannot inject filter overrides or broaden a hard condition. Selected IDs and source
   references must come from current-turn successful tools and current staged state.
   Unknown facts remain unknown; browsing is not full qualification or a winner.
8. Final prose is model-authored (not a fixed questionnaire). Recommendations carry
   grounded cards and evidence; free-prose factual entailment remains an evaluated
   risk, not something a citation-ID check alone proves.
   A final evidence/expression pass cannot edit state or execute tools. Releases
   default to always reviewing; explicitly qualified on_rejection mode avoids a
   duplicate rewrite of a guard-valid answer. Rejected answers still require bounded
   correction, with unchanged evidence/execution guards and call accounting. Unsupported
   numeric travel assertions are rejected without route evidence; this guard does
   not classify incoming user intent. Literal clause references bind user provenance;
   no inferred administrative area may become a residence constraint.
9. Separate model transport, schema validity, accepted/rejected proposals, real tool
   results, committed state and user-visible reply in audit. No private chain-of-thought.
10. No schema migration intended: new context/trace lives in existing turn response
    JSON; canonical preferences stay compatible. Explicit opt-in allows safe rollback.

## Sequence and gates

1. Freeze actual failed runs and state/inventory/process baseline; preserve source DB.
2. Typed context/action contract; boundary tests and complete backend suite.
3. Isolated model loop and typed read/update tools; unit and real PostgreSQL tests.
4. Atomic persistence/replay/owner/lease/budget/error tests and complete suite.
5. Real-model and Chrome tenant journeys; stage/filter/wording per-clause audit.
6. Independent frozen cases, latency/token accounting, all final-head CI, protected
   merge, verified serving checkout and preserved original data/real admin session.

Every gate records environment, source SHA, results, failures, limitations. A case used
for repair becomes development evidence. Never select a successful retry as first-pass
evidence. Never call a larger unit-test count general intelligence acceptance.

## Required journeys (development, not blind)

SMU goal + NUS location interruption without changing goal; explicit NUS goal change;
market question about 2000 without changing a 1500 ceiling; private-bathroom downgrade;
utilities indifference; household capacity; multi-turn corrections and relative dates;
tool/model failure; no suitable candidates; original-ID replay and cross-owner denial.

## Extensibility and rollout

### Shared business contract (development evidence revision)

Real generic-patch tool trials exposed schema/metadata failures despite the same model
understanding a compact business object correctly. Both native and JSON recording use a
typed `update_requirements` business contract: named household, rental, budget,
destination, date/month and lifestyle parameters. Backend conversion to the existing
canonical patch is mechanical, not language extraction. Quantity/enum types and exact
current-message provenance remain enforced. Month normalization uses calendar bounds,
never a guessed day. Explicit field clearing and soft preferences remain separate.
One source writer/reducer remains authoritative; no parallel legacy repair.
New tools/features extend typed domain models and registry entries, not keyword tables.
Dialogue intent and grounded shortlist display are distinct: advice can cite an
observed candidate without rolling back valid requirements over a display label.

Tools own typed schemas, permissions, executor and compact result contract. Adding a
tool does not add keyword intent routing. Context/agent policy versions are explicit.
Future route/POI tools may reuse existing isolated provider services; do not substitute
straight-line distances for transit time or silently choose a campus entrance.
Successful searches retain owned recommendation context even if no candidate is
displayed, allowing the existing rough-commute panel to continue evidence gathering.
No suitable shortlist is required just to obtain route evidence. This is a handoff,
not a claim the main conversation loop already has a verified route-read tool.
Old and new paths cannot both write a turn. Promotion requires measured conversational
improvement without safety/data regressions; default model remains a control variable.
Qwen development did not pass this gate and must not receive a global engine switch.
Personal membership validation stays within the original one owner/task local scope.
Optional policy reasoning_effort is a provider request setting, not a model change or
paid tier. Test the low-effort quality/latency tradeoff against the preserved default
effort evidence. Existing production evaluation thresholds are not relaxed.

### Admission limits

Engine opt-in is not automatic model qualification. Qwen stays on the legacy default
until a new candidate independently qualifies. Personal membership evidence uses the
previously authorized one owner/task, an isolated full-inventory clone and staged
immutable release snapshots; fixture JWT ownership is not genuine password-session
acceptance. A development set used to repair behavior is no longer held out.

This implementation does not qualify cross-engine shadow/canary rollout. Such rollout
needs full-turn observation accounting and write-free shadow semantics before its own
admission. No extraction-only shadow result can establish agent quality. The existing
production latency gate remains authoritative; a slower local prototype is not a
production-qualified release. Final-answer failure rolls back all staged preference
updates, preserving prior state and recording a failed terminal workflow.
