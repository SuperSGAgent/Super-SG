# ADR-0003: Model-led consultation with backend execution authority

Date: 2026-10-22. Status: accepted for SPEC-066 implementation; rollout gated.

Engine-selection amendment: [SPEC069](../../specs/069-unified-advisor/SPEC.md)
retires the legacy chat controller after explicit user authorization. Historical
opt-in/admission results below remain evidence, not authority to bypass new gates.

Supersedes ADR-0002's restriction of the model to extraction/expression for the rental
consultation role only. Retains all data, permission, release and execution boundaries.

The observed NUS interruption had an empty model patch, followed by a deterministic
fallback-generated location edit rejected by the domain validator (HTTP 500). Repeated
phrase fixes do not establish robust dialogue. Use one model-led bounded tool loop,
not multiple semantic repair authorities. Keep execution validation as rejection, never
automatic alternative meaning. Surface validation errors to the model for bounded
correction; abort an unresolved update safely without corrupting confirmed state.
The model-led path uses a distinct typed reducer; legacy lexical interpretation is
not its validator. Budget/capacity bounds, exact user provenance and canonical schema
remain code-owned. JSON and native adapters share full business parameter names.

Preflight: reuse httpx/Pydantic, the owned workflow tool registry, SQLAlchemy and
search/ranking. First real-provider tests of a structured JSON action envelope did
not meet the conversational gate. Extend the existing adapter with native function
envelopes, translate them into the SAME provider-independent typed actions and qualify
each endpoint/model explicitly. The live Qwen probe established native capability,
not general agent quality. The JSON protocol remains a disabled-by-default compatibility
option, not an automatic recovery route. No additional framework or vector store.
Tool identity, typed execution, canonical state and persistence remain provider-independent.

Provenance constraints bind named destination/residence values to literal user spans;
query expansion and geocoded administrative areas cannot silently become preferences.
The model, not a phrase router, chooses entities and actions. A bounded final evidence
review cannot edit preferences. It complements, but cannot replace, per-clause live
evaluation. Server-side route measurement checks reject unsupported numeric assertions.
Budget allows up to six model calls/four tool calls, with one reserved final review;
actual usage, including rejected completions, is recorded. Configured budgets may be
lower. Prompts, typed transport, context, read tools and commit authority are separate.
The default review mode remains always. A separately qualified on_rejection release
may avoid a second model rewriting a valid answer; any rejected answer still requires
bounded correction under the same deterministic guards. Search returns bounded
untrusted source excerpts to reduce redundant detail/model round trips and expose
source-vs-index contradictions, never to silently rewrite canonical property facts.

Rejected: app-wide rewrite; regex intent routing; parallel semantic repair; unrestricted
SQL/browser tools; an unbounded agent loop; immediate multi-agent coordination/fine-tuning.

Costs: multiple bounded model steps increase latency/token use; measure both. Structured
actions and source IDs do not prove prose correctness; independent journey review remains
necessary. New path is configured explicitly and uses the same model as the control.
This is a comparison requirement, not an assertion of equivalent outcomes: the Qwen
agent candidate has not passed admission. Keep the legacy default. Stronger-model
experiments stay in the original personal local owner/task scope and are reported
separately, including real latency and failed first submissions. No SLA relaxation.
Refresh the single system state after accepted tools; explicit search reset starts a
new read-view epoch while immutable history remains available for audit.
