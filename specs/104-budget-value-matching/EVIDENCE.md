# Target-budget matching verification

The original extractor already kept approximate 1300 as a soft target. The
failure was downstream: fully satisfied budget groups always preceded soft price
misses, the shortlist penalized any recorded amount above target, and the final
portfolio lexicographically preferred no soft miss. The client then concatenated
primary cards before alternatives, independently of the backend selection order.

Changed those stages to share a continuous target premium / evidenced feature /
accepted soft requirement policy. Hard ceilings remain independent admission
constraints. Preserve economic references within the requested count and disclose
the premium without changing preferences or claiming acceptance. Retain the
evidence category; an upgrade does not gain a fully matched badge. Client code
only preserves backend order and renders labels; it performs no matching.

Validation:
- 1077 backend regression tests passed.
- 115 subsequent target-budget/delivery/selection/PostgreSQL tests passed.
- 173 frontend tests passed, including backend ranking-version compatibility
  and an above-target card preceding its within-target reference.
- The source-bound answer test verifies an advertised 1500 monthly quote,
  unchanged 1300 target, disclosed 200 premium, and deterministic replay.
- Scenario tests cover 1500 upgrade / 1300 reference, equal-quality price increases,
  excessive weak upgrades, hard ceilings, economy priority and unknown price.

Real provider task `e4ab96a2-9c96-49d6-9216-6631572f7683` retains the 1300 soft
target and does not invent a 1500 hard ceiling from examples. Continuation reaches
real inventory search and candidate-driven questions. Initial complex-input
requirement repair exhausted the existing model input allowance; a later turn had
an upstream model failure. These failed turns remain in the private evidence and
are not counted as successful full matching. Real inventory availability and
complete-fit recommendations are not certified by synthetic ranking scenarios.

Private tool/event/request evidence and build/deployment outcomes live under
`~/.local/share/super-sg-acceptance-104/`, not in Git. No database schema change,
model training, infrastructure addition or external communication.
