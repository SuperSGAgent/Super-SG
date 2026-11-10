# SPEC103 — Recover the observed Chinatown destination dead end

The actual seven-turn task never searched listings: a Chinese destination failed
lookup, a model proposed the wrong English entity, and a nearby-station answer
did not resume work. This is not evidence of empty housing inventory.

Extend the existing shared place resolver with source-attributed exact bilingual
building identities. This catalog supplies names only, never coordinates or user
preferences. Resolve the canonical name through OneMap and require matching
provider building identity; retain the original query and existing task ownership,
expiry, ambiguity and attempt limits. Do not accept an arbitrary model translation
as identity proof. Distinguish People's Park Complex from People's Park Centre.
All destination consumers must share this resolver; no rental-specific name patch.

Actual continuation exposed a second defect: after all bounded candidate rows
were previously read, an ordinary refinement continuation paged beyond the pool
and exposed no current candidates. Continue unread discovery first; if exhausted,
re-expose the current first page for reassessment against the new answer. Do not
reuse historical eligibility or routes. Explicit requests for other/new options
still exclude previously read IDs and report bounded exhaustion honestly.

Acceptance: replay the actual budget/party/Chinatown/Chinese workplace sequence
using real providers until an actual listing search and candidate-based follow-up
occur. Verify a continuation from the saved original needs in a separate test task.
Test wrong-building responses, adjacent names, unknown aliases and original-query
preservation. Report limitations honestly; never count a clarification as a final
matching result. No architecture, schema or external-communication changes.
