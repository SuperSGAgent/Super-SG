# M07 implementation plan

1. Freeze destination ownership, time semantics, provider, cache-key, budget, failure, and retention contracts.
2. Add the active-chain migration for destinations, route caches, and provider circuit health.
3. Implement the OneMap adapter, normalized itineraries, cache/invalidation service, and protected APIs.
4. Add the isolated route worker and bounded M04 asynchronous tool.
5. Add ranked-batch controls and per-leg evidence to the rental results page.
6. Prove migration round-trip, full suites, deterministic route/cache behaviour, tenant and revision isolation, honest no-token failure, and Chrome desktop/mobile behaviour.
