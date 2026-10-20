# SPEC-055 — Evidence-backed first choice, not conversion

Status: implementation in progress. Product decision: Rookie 2026-10-20, message4110 approves the fourth grill-me recommendation.

Super may recommend a first choice and up to two verified alternatives within the current retrieved pool. The renter decides; delaying or declining remains valid. This is not a market-wide best-home claim or permission to contact anyone.

Reuse the existing bounded search, authoritative screening, ordinal ranking, task ownership and preference/feedback/catalog/route fences. No new infrastructure, model call, automatic action or changed preference. The model cannot set a winner. Build advice at the snapshot boundary from the full bounded ranked pool, not just the three displayed cards.

Only a displayed primary/eligible candidate with current, referenced, revision-bound evidence for every active criterion may be a first choice. A sole verified primary can be identified as the only verified choice in this pool, never as proven superior to unverified candidates. Multiple verified primaries need a strict ordinal advantage supported by the existing explicit price-priority component. Recency, UUID order, cheapness without expressed price priority, tie-breaking and missing evidence cannot justify a winner. Equal evidence means no forced choice. Preview, unresolved consultation, no suitable candidates and soft-tradeoff-only pools never create a first choice. Unknown/pending homes are not verified backups.

Persist typed selection_advice with its policy, status/reason, exact first/alternative/compared IDs, supporting criterion references and observation revisions, and bounded scope. Existing snapshot binding owns the context and expiry. Historical/stale UI must not present a current first-choice badge. Legacy snapshots missing advice remain readable and do not acquire a fabricated winner. Migration0044 records the typed-JSON contract and blocks downgrade after new payloads exist rather than deleting evidence.

Acceptance: meaningful deterministic counterexamples, real PostgreSQL persisted snapshot/current/feedback isolation and downgrade checks, desktop/mobile Chrome, full regression/lint/build, final-head4CI, protected merge and formal-main checks. Fixtures are not live model or real renter outcomes. Original business0035 untouched. Broader planner, terminal quality evaluator and SPEC051 enrichment remain separate pending work.
