# SPEC-048 — M4 Geo and POI evidence foundation

## Authority and scope

Implements M4 / B0–B2 of the frozen Phase A/B action guide; all six section-12 defaults approved. Reuse SPEC021/022 PostgreSQL/PostGIS/httpx and existing Admin, not a new map service. M3 head is frozen while hosted CI queues; this independent branch MUST be aligned onto merged main before PR. No contact workers, no route calls, no original-business migration or cutover.

## Geo contract

- Only complete provider response with one exact six-digit postal or exact structured block+road/building match can publish precise coordinates. Wrong postal, malformed/truncated pagination, single area result and numeric street hints cannot become a property location.
- Precision is closed; precise OneMap evidence uses common-elastic-v2, or an audited manual fact with actor/reason. Legacy unproven coordinates remain historical, never silently upgraded. Expired facts cannot drive circle recall, amenities or route origins.
- Property updates lock the parent and append a revision. A new ambiguous/unresolved result does not destroy source address text or historical geo evidence, but revokes current projected precise coordinates. Current facts retain query/provider/version/observed/expiry.
- Circle recall uses current qualified geo evidence and PostGIS geography, not possibly-stale projection coordinates; explicitly straight-line/coarse, never transport time.

## POI contract

- Server-owned source registry binds dataset ID, category, official URL, licence, permitted fields, source-age/fetch TTL, attribution, retention and deletion semantics. No arbitrary URL, provider/category override or personal contact/photo ingestion.
- Verified initial live dataset: NEA Hawker Centres GEOJSON d_4a086da0a5553be1d89383cd90d07ecd, Singapore Open Data Licence1.0. Other categories remain unknown until a verified registered source has a complete fresh snapshot; names alone are not authorization.
- Fixed download API, bounded response bytes/records/deadline and allowlisted returned object URL. No signed URL/token in persistent public evidence/logs. GeoJSON Point validation, duplicate-ID rejection and explicit operating-status filter (Under Construction is not a usable facility). Validate all rows before declaring complete.
- New immutable per-snapshot feature table (migration0038 after0037); preserve legacy provider records, never mutate a previously complete snapshot's features. Partial/failed attempts cannot replace current complete features, infer deletion or produce zero counts. Identical version with differing content OR status/source/expiry/coverage is a conflict.
- Coverage and checksum include source metadata, record count, import policy and content hash. Fresh source date and expiry required; summary expiry bounded by geo and every selected source. A failed/partial update preserves the last summary as stale, with failure/coverage explicit. Recompute must not clear that stale state by silently selecting an older complete snapshot.
- Latest qualified complete snapshot per dataset drives counts, pinned by snapshot ID; rows from other datasets/attempts cannot contaminate results. Unknown categories have no count, while fresh complete covered category can honestly report zero. Unicode names remain distinct.

## Admin / evidence

Data health shows current precision/freshness, dataset licence/source date/fetch/expiry/checksum/count/status and latest attempt vs usable complete snapshot. Explicit official-sync action uses the fixed registry; errors retain evidence and display unknown/stale. Existing geo correction remains audited. No new rental user implementation detail or % badge.

## Gates

Unit failure matrix + real PostgreSQL append/replay/partial/failure/expiry/cross-snapshot isolation; migration upgrade/downgrade under public and extensions PostGIS; all full repository gates; actual official-source UAT (not fixtures), Admin clicks/390px/errors/network; independent protected PR terminal4CI/merge and formal-main runtime verification. M5 owns route private cache/outbox/budgets/re-ranking and requires at least one actual provider route before any live-route claim.
