# SPEC-021 completion evidence

Date: 2026-09-14
Module: M05 — search projection, geography, and deterministic matching

## Delivered

- PostGIS and trigram-enabled current listing search projection with targeted
  indexes, trigger synchronization, projection revision/lag metadata, and an
  idempotent rebuild command.
- SQL hard-filter pushdown without the legacy limit-before-filter recall defect.
- Explicit unknown eligibility, controlled area aliases, ambiguous-location
  refusal, PostGIS radius search, stable revision-bound cursors, deterministic
  backend scoring, structured explanations, and bounded diversity ordering.
- Web clients consume backend score/reasons and no longer silently broaden an
  explicit location or recompute production recommendation scores.

## Local evidence

- Migration round trip: `20260914_0023 → 20260914_0024 → 20260914_0023 → 20260914_0024`.
- Rebuild refreshed all 213 UAT listing documents; trigger changes were visible
  transactionally and rolled back with the source fact.
- PostgreSQL integration fixtures prove recall beyond the former limit, unknown
  grouping, archived exclusion, deterministic order, duplicate-free pagination,
  and a 2 km PostGIS radius.
- Local performance on 213 documents, one process, serial 50-search sample after
  five warm-ups: P50 71.42ms, P95 79.21ms, max 87.16ms.
- External geocoding, POI, and route providers were not called.

## Compatibility and rollback

- The legacy screening rule version remains accepted for existing callers;
  production search now emits `m05-search-v1` and `m05-score-v1`.
- Rollback: stop API/Worker, deploy the prior application, downgrade the active
  database to `20260914_0023`. Authoritative listing history is untouched and the
  projection can be discarded and rebuilt.
