# SPEC-039–043 selective migration map

| Experiment | Retain | Refactor before use | Discard / defer |
| --- | --- | --- | --- |
| 039 listing facts/profile | Nullable canonical room facts, evidence, two-person acceptance/price distinction, owner publication fingerprint and isolation tests | Align renter PreferenceFact symmetry, task revision, new importance/status contract; rebase schema changes onto sole active head in M1 | Automatic long-term inference; profile UI is not a prerequisite for Phase A |
| 040 dialogue | Atomic patches, independent parse repair, ambiguity/failure distinction, owner/replay/history safeguards | Candidate-aware deterministic question selection and conditional confirmation under M2 | Mandatory extra confirmation before every first recommendation or material correction regardless of ambiguity |
| 041 geo/POI/commute | Unique-address evidence, fixed provider/dataset registry, complete snapshot coverage, private route cache, Singapore-aware time and failure tests | Route all eligible internal Top-N before final disclosure; add budgets/fence/outbox; verify live provider in M5 | Claims that fixtures prove live official data or live transport; unsupported arrive_by |
| 042 ranking/explanations | Hard screen first, fact-grounded satisfied/tradeoffs/unknowns, comparable evidence, stable ties | Per-fact importance, versioned snapshot and internal Top-N re-ranking under M3/M5 | Mandatory separate consent for every soft alternative; ranking restricted to already-disclosed shortlist |
| 043 proactive dialogue | Read-only exploratory area query, exact aliases, hard privacy guard, useful inventory-gap explanation | Generalize aggregate candidate-difference question planner; explicit provisional/unknown group under M2 | Accumulation of static phrases as the primary planner; unconditional summary gates |

Reference checkout: experiment `37e6136`, 102-file / 10,753-addition diff from
formal baseline `696a135`. This is an audit source, not a cherry-pick list.
Every retained capability needs tests against the new contract and current main.
Do not copy legacy SPEC state/authorization flags into new evidence.
