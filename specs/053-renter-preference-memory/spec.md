# SPEC-053 — Renter-controlled confirmed preference memory

User4084 approved the second grill-me recommendation (2026-10-20). Super represents renter suitability, not conversion. This is a bounded implementation of SPEC052 memory, not the complete intelligence architecture.

## Contract

- Reuse only explicitly saved, confirmed durable preferences for the same signed-in account in newly created find-home tasks. No model-inferred hypotheses, click-derived preferences, guest durable storage, cross-account retrieval or owner-task seeding.
- First whitelist: rental privacy, cooking required, private bathroom required, landlord co-residence acceptance, furnishing, property type, pets and visitor policy. Budget, dates, lease, household, location, destinations and commute timing are task-local and never copied. Further facilities require their own validated schema, not arbitrary free-form memories.
- Save selected current canonical task values only, with both profile revision and preference revision checks; reject missing, pending, legacy or stale sources. A confirmed chat fact alone is not consent to persist across tasks: saving is explicit.
- PostgreSQL account profile is the source of truth; no vector database/framework needed for eight typed fields. Existing PostgreSQL/SQLAlchemy identity and preference validation are reused. No external service or paid dependency.
- Source task/message, original value evidence, strength and importance remain attributable. Seeded task values explicitly identify confirmed memory, not a fabricated new utterance. Initial task preference revision reflects seeding; normal turn/replay and route/evidence fences remain unchanged.
- Current task-specific changes override seeded values through the existing validated dialogue, without silently rewriting account memory. Future preference changes require explicit save. Hypotheses stay task-local pending clarifications; no long-term hypothesis storage in this batch.
- Forget selected/all saved preferences removes content/provenance from the profile, increments a non-resetting revision and affects future tasks. Existing task records remain independent historical copies, clearly explained in UI. This is not account-wide erasure or deletion of prior conversations. Empty profile row retains revision only to prevent stale writes resurrecting forgotten data.
- Serialize profile writes/new-task seed reads and reject stale tabs. No owner ID or arbitrary value is accepted in memory mutation payloads. Ownership failures hide source existence. Account claim does not manufacture preferences from guest history.
- User-facing panel lists saved values and eligible current-task values, explicit remember/forget and clear error states, visible seed attribution and temporary-condition reminder. API remains the authority for eligibility.

## Acceptance

Actual PG ownership, stale write/source, noneligible/legacy/pending refusal, save/update/forget and new-task reuse; guests/owner tasks never seed; API401/403/404/409/422 as appropriate. Full backend/Web/lint/build/migration-chain gates. Actual isolated authenticated browser desktop/mobile remember/forget/new-task flow, no provider calls needed; protected final-head CI/merge/main/schema/runtime verification. Original business0035 stays unchanged.
