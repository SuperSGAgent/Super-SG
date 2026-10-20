# M5 wire and persistence contract

- GET `/api/v1/commutes/advisor-status`: server-only configuration readiness; no credential value.
- POST `/advisor-batches`: UUID client_request_id, task_id, destination_id, current preference_revision; walk/transit; explicit aware travel_at, depart_at, Asia/Singapore; bounded max_walk_distance_m/max_transfers. Extra fields (including listing_ids, provider and budget) rejected. Owner/task enforced.
- GET `/advisor-batches/{id}`: owner-only typed progress with status/counts/exact query, private typed route evidence and optional fenced immutable recommendation. Reads never trigger an LLM/search loop.
- GET `/advisor-batches?task_id`: restores a previously explicit scenario; old preference snapshots do not become current recommendations.
- Existing `/jobs` routes through the same server-qualified pool, honoring a lower max_provider_calls; old queued legacy jobs retire nonretryably, never bypass budgets.
- Schema0039: private advisor_route_batches, advisor_enrichment_outbox, route_provider_calls; RLS/revokes; anonymous provider budget counters. Append cache refresh history. Empty migration round-trips both extension schemas; populated-evidence downgrade refuses deletion.
- Pin owner/task/preference/catalog/pool observations/current precise origin IDs+content/destination ID+revision+content/exact mode/time/walk/transfers/provider+version/policy. Most recently requested scenario is current; old lease owners cannot finalize reclaimed items. Expired context cannot refresh a current snapshot.
- Global concurrency2, TopN10, attempts3, task20/day100/month1000 defaults; reserve before I/O. Cache hits unbilled. Retention30days for private history; task purge preserves public facts and anonymous budget counters.
- Outbox geo/poi kinds are RESERVED, not workers. B5 public evidence automation belongs to the following integration milestone.
- Live OneMap route proof is a mandatory unpassed gate while no effective route token exists. Provider fixtures prove mechanics only.
