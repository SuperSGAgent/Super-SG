# SPEC057 — Complete-data handoff and conversation-first commute estimates

User4129 corrects the product: Super represents renters, not a navigation application. Frequent destinations and desired travel minutes belong in the conversation. Mode, walking distance, transfers and departure timestamp must not be mandatory prerequisites. This explicitly supersedes the earlier Phase A/B default requiring a chosen time before every estimate.

## Experience and evidence

Reuse the canonical preference state, owned destinations, OneMap provider, bounded Top10 route worker and existing revision/feedback/catalog/geo fences. Add a generic frequent destination and frequency context where the current school/workplace vocabulary is insufficient. Preserve the user's words and source quote; frequency is context, not a fabricated listing fact or automatically durable memory. Resolve an expressed destination from the conversation; ask only material ambiguity. Never translate a destination into a residential-area restriction.

Backend estimation policy supplies public transit and a disclosed reference weekday morning departure when the user gives neither; these are service assumptions, never claimed user preferences. Respect explicit mode/time; unsupported modes remain unestimated, not silently converted. Expose an approximate, rounded journey and basic route outline. No promise that one sampled journey proves every departure meets a hard ceiling. No invented minutes when credentials, coordinates or evidence are missing. Detailed controls/evidence may remain optional. Default estimation must not require filling technical controls.

Bound cost with current idempotency, candidate limits and worker quotas. Keep unresolved multiple destinations visible; do not pretend one route proves all destinations. Ownership and all existing stale-result safeguards remain enforced.

## Complete-data environment recovery

The original business database has227 listings,245 observations and236 captured items; the3300 handoff database has only2 listings. This is an environment handoff defect, not proven deletion. Preserve private dumps of both before mutation. Prepare a new database containing current main task/history/memory plus original inventory, raw capture/revisions/reviews/contacts/media references. Preserve immutable records and reconcile ID conflicts explicitly. Do not replace a newer main observation or precise property mapping with an older source projection. Do not copy active jobs into an executing state. Source database and public storage configuration remain untouched.

Verify every original inventory ID and source evidence chain, recent main task IDs, search/review/draft counts, image signing/object availability and ownership. Keep synthetic fixtures distinguishable and out of live rental results. Cut over3300/8300 only after checks; preserve a rollback configuration and reconcile writes made during preparation.

## Administrator boundary

Continue SPEC056. Obtain identified-account authorization before assigning the five proposed local admin scopes; never grant release. Then verify a real password session and exact admin API access, not a synthetic JWT fixture. Data recovery and commute implementation do not depend on the authorization response.

## Acceptance

Meaningful backend contract/worker/isolation tests and full suite, Web tests/lint/build, real PostgreSQL persistence and Chrome conversation-to-estimation, ambiguity, provider failure and stale-feedback checks. Validate both complete inventory and recent task continuity. Final-head four CI gates, protected merge and serving-main verification. Report independently what is implemented, operationally restored, blocked or not yet verified.
