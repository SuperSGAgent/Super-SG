# SPEC-013 Plan

1. Freeze the contract and executable DAG.
2. Add a bounded matching domain/service boundary over existing requirements, screening, search, and provider abstractions.
3. Add authenticated conversation matching API carrying the existing RequirementState and deterministic ranking.
4. Integrate the existing rental chat UI with the matching endpoint and result states.
5. Run backend, frontend, Framework, security, and authenticated real-provider/database smoke validation.
6. Freeze, independently review, merge, and close the SPEC.

The implementation must not alter the existing canonical requirement or screening schemas, provider routing, or database identity semantics. Soft location is a ranking signal only; hard location alone may filter candidates.
