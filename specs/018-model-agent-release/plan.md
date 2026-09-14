# SPEC-018 Implementation Plan

1. Extract prompts and provider calls from rental, owner and intent routes.
2. Add a narrow adapter contract, normalized usage and stable error taxonomy.
3. Add endpoint/capability/egress validation and document the LiteLLM preflight decision.
4. Add versioned behavior/policy records, immutable release snapshots and activation audit.
5. Bind new user tasks to the default release; accept `task_id` in conversation calls and resolve the task's pin once per turn.
6. Add explicit administrator task migration and controlled retryable fallback.
7. Extend the existing Admin Models page with capability declarations and Release publishing/activation.
8. Prove unit contracts, real local Admin API, release switching, migration round-trip, full test suites and live service health.

No production provider secret is stored in the database or sent to the browser. M02 does not implement authoritative preference state, asynchronous tool execution, POI, commute or recommendation orchestration; those remain M03–M08.
