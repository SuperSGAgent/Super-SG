# SPEC-006 Final Candidate Review

The tracked review package is complete at candidate freeze.
Deterministic checks run in parallel; CI and independent review bind to the same immutable candidate SHA.
Candidate check plan: {"candidate_sha":"0a3247e742185b7de621c89962e38a8dd230aa4c","deterministic_checks":["ruff","tests","frontend","security","framework","contract-traceability"],"review_provider":"qwen","parallel_groups":["deterministic_checks","ci_and_independent_review"]}
CI, independent review, Human Approval, provider accounting, timestamps, and closure are recorded in the non-HEAD-mutating evidence ledger and GitHub evidence.
