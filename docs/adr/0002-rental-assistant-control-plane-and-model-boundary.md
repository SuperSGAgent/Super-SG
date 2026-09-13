# ADR-0002: Rental Assistant Control Plane and Model Boundary

- Status: Accepted for architecture; product defaults remain proposed until their documented gates
- Date: 2026-09-13
- Decision owners: Super SG maintainers
- Related: SPEC-006, SPEC-010, SPEC-011, SPEC-014, SPEC-015, SPEC-016

## Context

The existing rental chat uses one globally active provider, assumes a chat-completions JSON protocol, reconstructs a full constraint list on each turn, and lets the frontend carry that list between turns. The search path can also bound its initial database result set before all eligibility work is complete. These choices make model switching capable of changing business state and make recommendation recall dependent on an early limit.

The product needs interchangeable and customizable models, progressive search, POI and commute enrichment, recoverable tasks, and administrator control without multiplying operational services.

## Decision

1. Keep a modular monolith with three runtime roles: Next.js Web, FastAPI API, and one or more Worker processes sharing one PostgreSQL application database.
2. Keep facts, permissions, canonical preference state, eligibility, ranking rules, and workflow transitions in deterministic backend services.
3. Treat models as replaceable adapters for bounded roles such as extraction and expression. Models propose typed changes and tool calls; the backend validates and executes them.
4. Version `ModelProfile`, `BehaviorProfile`, and `PolicyProfile` independently and pin their immutable combination as an `AgentRelease` for each turn.
5. Default release changes do not mutate an in-flight turn. Same-task switching, if enabled, occurs at a turn boundary and preserves canonical state.
6. Use explicit backend workflow state initially. Evaluate LangGraph only if measured pause/resume complexity exceeds the current state machine; never run two authorities for the same workflow.
7. Keep provider adapters behind a narrow internal protocol. LiteLLM SDK may be evaluated, but neither its API nor a provider-specific schema becomes the business contract.
8. Use typed, owner-scoped tools rather than SQL or arbitrary URL access. Store events and async correlation IDs durably enough to reject stale results.
9. Keep raw evidence, normalized facts, current query projection, derived enrichment, user state, and governance records logically separate.

## Consequences

### Positive

- A qualified model can be replaced without deleting confirmed requirements or changing permissions.
- Provider faults and schema differences have one bounded error surface.
- Recommendations are reproducible from state, fact revision, rule version, and release metadata.
- Web/API/Worker remain operationally manageable for the current team.

### Costs

- More explicit schemas, release records, compatibility tests, and audit data are required.
- Model switching is limited to qualified roles; arbitrary models cannot be promised equivalent behavior.
- Progressive enrichment needs stale-result protection and provider budgets.

### Rejected alternatives

- **Browser-owned model and keys:** rejected because it exposes credentials and makes authorization unenforceable.
- **A large prompt as workflow authority:** rejected because omission and model drift can mutate business state.
- **Immediate microservice split:** rejected because it adds failure modes without current scale evidence.
- **Autonomous multi-agent orchestration:** rejected for the first release because accountability and state authority become unclear.
- **Independent vector database first:** rejected because structured hard filters, provenance, and geo facts are the immediate bottlenecks.

## Follow-up Gates

Before M02 releases model-selection behavior, confirm who may switch models, whether existing tasks may migrate, and the allowed customization surface. Before M06/M07, confirm provider licensing, budget, egress, retention, and privacy behavior.
