# SPEC090 — Grounded execution controls and discovery closure

User4726/4727 authorizes fixes and new randomized acceptance. Baseline mainc344e4a; preserve Random/Audit107's sixteen first submissions, including the failed409 and hidden searches. This is a correction of existing contracts, not a new architecture.

## Scope and invariants

Use the existing modular monolith, typed actions, OneMap provider and task-owned observation/cache stores. Rental semantics remain in rental adapters/domain. No new agent, provider, infrastructure, model scope, quotas or hidden retries. No property-coordinate inference from station references. Original advertisements and user history remain unchanged; QA uses labelled tasks and an inventory copy.

## Execution correctness

- An explicit current-user pause/save-only control fences housing search/detail/commute even when the model omits its control quote. Preserve pause through unrelated questions and ordinary edits; affirmative continuation including “继续按/按照…条件找”, search/resume/reset clears it. Negated pause and compound contradictory wording require conservative treatment, not substring routing of ordinary user needs.
- An authorized historical item read must revalidate current publication/criteria using only the bounded owned historical ID subset, not geocode and rerank the entire inventory. Label this subset explicitly; it is not discovery coverage or an inventory absence proof. Explicit new search/comparison must restore a full current search. Read-only tool timeout becomes a typed failed observation inside the existing turn budget, discards late evidence and closes its child record; do not convert an individual detail timeout into a generic revision409. A terminal failed parent must not retain running children. Failed prerequisites stop dependent same-step calls before corrective planning. Never expand limits or replay successful tools.
- A paused save plus an explicit request for an explanation/clarification must not be reduced to a bare receipt. Carry the literal response directive as transient action metadata, never a renter fact, and author within the original budget with housing reads still fenced. Pure save-only updates retain the one-call receipt.
- Keep current accepted facts atomic and independently saved under existing SPEC087; task failure is not permission to claim an unvalidated edit was accepted.

## Retrieval correctness

- Resolve contextual name variants using generic name-token candidates and provider verification, not a new list of campus aliases. Preserve precise addresses, original text, institution context and competing-location ambiguity. Context-stripped proposals cannot become authority without independent returned entity evidence. Bind one resolved destination to ranking and route checks; a shared unresolved endpoint must trigger repair rather than repeated per-item provider work.
- Carry forward owned, epoch/catalog/hard-requirement-fenced read coverage across soft reranking, while current full preference identity continues to fence suitability and route facts. A new-page request advances observed coverage rather than rereading offset0, even when its consultation wording changes; substantive requirements/identity restrictions still invalidate suitability reuse. Avoid recency-driven loss of earlier better-evidenced candidates.
- Explicit residential-area comparison must influence executable exploration without becoming an implicit hard residence restriction. Budget remains an upper bound; near/quality/economy priorities retain bounded multi-objective ranking and unknown facts remain unknown.
- Validate the ACTUAL model reducer/native entry, not only the legacy compatibility reducer. Validate a proposed numeric upper-limit strength against the exact clause: unqualified within/at-most differs from preferably/approximately. Reject inconsistent proposals for bounded correction rather than silently rewriting the user's needs.
- Preserve negated advertising statements locally: no beds/no sharing is not a positive bed offer. Do not drop unrelated positive facts in a mixed clause. Source, party-price, multiple-address and availability guards remain.

## Gates

Add negative and composed PostgreSQL orchestration tests (pause omitted by model, rejected prerequisite plus sibling tools, late detail, terminal-child cleanup, prior-selected ID revalidation). Test name-prefix/abbreviation variants, precise-address nontrimming, unrelated or competing entities and corrupt/foreign/expired caches. Test actual continuation IDs, area soft scope, hard-vs-soft bounds and negated private-room adverts. Run complete Backend/Contacts/Ruff including migrations and Web tests/lint/build. Parser changes require all915 source parses and isolated precomputation/hot-read equality before serving switch.

Keep same-input development recovery distinct from a newly frozen multi-business first-submit cohort. Manually assess every selected offer against the complete current inventory, source restrictions, price basis and actual measured endpoints, not only response validity. Preserve failed tests and uncorrected first outputs. Four final-head CI checks, protected merge receipt, backup/rollback and current3300 real service plus isolated browser acceptance are required. Do not resize the user's shared browser context.

## Not claimed

No global-optimality, vacancy, doorstep-travel, universal place-name coverage or production latency guarantee. No unbounded model self-review/regeneration. Deliver incomplete evidence truthfully and preserve admission failures.

## Visual acceptance follow-up

For an unknown/unsupported complete-trip criterion, scope the displayed gap to the complete property-to-destination commute rather than claiming no reference travel evidence exists. Preserve measured scenario comparisons, screening outcomes, facts, freshness and immutable historical replies. No reference estimate becomes doorstep compliance.
