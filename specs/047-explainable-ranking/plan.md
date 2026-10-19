# Plan

1. Read existing evaluation/screening/ranking and snapshot contracts; define additive typed ranking/snapshot adapters.
2. Integrate importance-aware evidence grouping/ranking, explanations and bounded primary-goal tradeoff planning.
3. Strengthen catalog and immutable snapshot version/expiry identity; presentation-only historical guards.
4. Executable Phase-A golden suite, SQL/performance measurements and real-provider/Chrome qualification on isolated data.
5. Independent PR, four terminal CI gates, protected merge and formal-main wire verification.

Reuse the existing modular monolith and test/provider infrastructure. No new paid service or infrastructure.

Measured UAT exposed two prerequisites to completing the Phase-A gate: the old verbose model wire exhausted800 output tokens for11facts, and the deprecated budget-includes-utilities check duplicated the new typed field as unsupported. Compact unmanaged transport fixes the former without increasing budgets; canonical typed utilities fixes the latter. Managed published prompts remain immutable. Record both initial failure and final successful provider evidence, not only the passing run.
