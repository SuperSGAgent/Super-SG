# M06 implementation plan

1. Add active-chain migration for provider snapshots, place records, geo revisions, and amenity summaries.
2. Implement controlled OneMap provider and strict domain inputs.
3. Implement append-only geo correction, versioned snapshot sync, deduplication, PostGIS distance, coverage semantics, and invalidation.
4. Add protected admin routes and a bounded asynchronous workflow tool.
5. Add Admin listing controls for resolution, ambiguity, correction, coverage, freshness, and recompute.
6. Prove migration round-trip, full test suites, real PostGIS behaviour, stale-cache fallback, API authorization, Worker execution, and Chrome desktop/mobile behaviour.
