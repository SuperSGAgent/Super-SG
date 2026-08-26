# SPEC-011 Final Candidate Review

The tracked review package is complete at candidate freeze.
Deterministic checks run in parallel; CI and independent review bind to the same immutable candidate SHA.
Candidate check plan: {"candidate_sha":"9e26ba242d35395193715f477cc87dec903a453d","deterministic_checks":["ruff","tests","frontend","security","framework","contract-traceability"],"review_provider":"codex","parallel_groups":["deterministic_checks","ci_and_independent_review"]}
CI, independent review, Human Approval, provider accounting, timestamps, and closure are recorded in the non-HEAD-mutating evidence ledger and GitHub evidence.
