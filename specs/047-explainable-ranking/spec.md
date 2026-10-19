# SPEC-047 — Explainable Ranking (M3)

Status: design/implementation. Baseline: merged SPEC046 / PR114 / 2e8b2c6.
Authority: approved Phase A/B action guide A5–A7 and frozen SPEC044 contract.

## Scope

Use PostgreSQL canonical task facts and server screening/evaluation evidence, not model preference guesses or invented match percentages. Apply hard exclusion before evidence groups. Rank within groups using explicit ordinal importance primary3/important2/nice_to_have1 on comparable verified criteria; unknown receives zero positive utility. Qualitative policy details and two-person policy/price remain independently screened. Stable freshness/ID ties and a recorded ranking version reproduce decisions.

Every selected card carries why suitable, satisfied, tradeoffs, unknowns and most useful next verification. Explanations are server templates from typed criteria/evidence, not model-generated listing facts. Meaningful competing explicit primary goals trigger one bounded tradeoff question without changing accepted importance or relaxing hard constraints.

Snapshots remain immutable and private. Bind task owner/preference revision, catalog identity, all selected observation/fact revisions, policy/score versions, optional POI/route evidence bindings, generated_at and explicit expiry. Refresh/replay reads stored snapshot without models/provider/search. Old policy snapshots remain historical. Strengthen catalog fingerprint against same-count/non-max-row changes.

Canonical advisor uses a bounded retrieved page (50) distinct from selected3 and future route10. Qualify realistic retrieval latency and disclose remaining performance limits; never silently exclude unknown or widen hard residential scope to improve speed.

## Acceptance

Known hard fail never displayed; unknown never declared satisfied or rewarded. Changing only importance demonstrably changes within-group order; identical state/evidence/version gives identical order. Explicit high-priority conflict yields useful comparison question. Historical/expired snapshots do not acquire current badges or silently rerun tools. Complete same-turn, sparse NUS/work destination, landlord/bathroom negation, corrections/flex/refusal, no-stock/soft-only/unknown-only, timeout/malformed/replay/cross-owner scenarios have executable golden evidence.

Full local backend/Ruff, Web tests/lint/build, framework/security checks and actual Chrome desktop/390px current main acceptance before independent protected PR delivery is complete.

## Boundaries

No new profile store, WhatsApp/contact/negotiation/bookings, scraping, microservices or model/provider credential changes. Geo/POI/route work remains M4–M6. No original business database cutover in M3. Existing search/Browse compatibility is preserved behind explicit versioned canonical advisor adaptation.

## Measured quality-gate fixes

Actual 11-field provider UAT initially truncated at the existing800-token cap. Rather than increasing spend/budgets or retrying, unmanaged built-in releases now use compact field/value/strength/quote transport, with current message identity injected by server and canonical PreferencePatch validation unchanged. Published/managed release prompts remain on their immutable original protocol. Invalid compact shape/type/removal still fails closed; same release call/output limits remain. Final real Qwen call completed all11facts in9.44s, extraction_status=model, same-turn2 eligible QA cards. QA fixtures are labelled and not real inventory.

Also replace the obsolete derived budget.includes_utilities unsupported criterion with the canonical utilities_included Boolean, without duplicating or overriding an explicitly optional utilities preference.

Replay semantic payload is identical with only the existing replayed transport flag set true; no model/search/provider call repeats. This qualifies the original frozen manifest byte-identical wording rather than falsely claiming identical flag bytes.

## Ranking and provenance precision

Explicit per-field importance takes precedence over an older global priority shorthand. An explicit legacy price-first goal can contribute a bounded1/2/3 same-group known-price quality, normalized to a maximum primary reward3; no unknown-period price receives it. An explicit budget/price importance overrides the legacy shorthand weight without erasing the price goal; unrelated importance edits do not drop an existing price priority. Preference importance is applied to the database candidate pool BEFORE taking the50-row page, then repeated on the bounded typed matrix; a regression with the best primary-goal match beyond the old50 cutoff proves recall is not still sorted by unweighted counts.

Priority-only updates preserve the original value proof/span/source/value revision and never soften an existing numeric cap merely because the user says “价格其次”. New priority evidence is stored separately. Known strictness survives a plain amount correction unless current language explicitly changes it. Only bounded unambiguous literal metadata updates reuse a confirmed value; they do not invent a new location or budget. Compact field-dependent schemas mirror the canonical enums/types, equivalent lease/furnishing representations normalize to the original quote, and an invalid compact field preserves independent valid fields while recording degraded extraction.

Complete unknown-only results may disclose up to3 clearly separate needs_confirmation cards (no primary badge, no invented score/price/minutes), without requiring a redundant “show preview” turn. Hard failures and known price-period conflicts remain excluded; sparse unresolved user needs still ask rather than show formal cards. Total primary+alternative+pending<=3. This is newv6 behavior; immutable v5 historical snapshots are not rewritten.
