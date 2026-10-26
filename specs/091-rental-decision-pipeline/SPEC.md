# SPEC091 — Rental decision pipeline and recommendation-quality gate

User4783 authorizes the proposed structural remediation, limited to the rental
agent. Audit109 is the frozen baseline, not a passing recommendation benchmark.
Retain its ten first submissions and source/criteria/measurement ledger.

## Boundary and preflight

Reuse the existing modular monolith, advertised offers, screening, source spans,
ranker, candidate pool, budget controller, OneMap and PostgreSQL. These existing
components already cover the infrastructure; another agent, vector database,
paid service or generic optimizer does not repair missing offer provenance or
execution gates. No new dependency, provider, model scope, budget or task type.
Independent journey and secondhand behavior must not change. No acquisition or
original-observation edits. Additive read models do not assert current vacancy.

## One decision evidence contract

Compile a rental-only, typed decision record from the same current listing,
observation and accepted needs. Bind price variants to their existing source
spans/party/period, retaining a separately labelled normalized advertised field
when it cannot establish a comparable party-month total. A normalized amount is
not silently lost or promoted to a household price. Missing, contradictory,
negotiable and multi-offer associations remain distinct unknowns.

Source-grounded restrictions are assessed before paying for routes and reused
in cards, pool selection and final validation. Known hard conflicts are excluded
from automatic exploration; uncertain or multi-offer restrictions remain pending.
Do not infer tenant attributes from a landlord, hypothetical example or a name.
No ethnicity-based eligibility/ranking is introduced. Explicit user inspection
of a conflicting item is still supported and labelled, not silently rewritten.

## Demand-driven bounded exploration

Use all retrieved ranked rows to form a diverse observed shortlist; do not let
the first three compact cards become the implicit candidate universe. Preserve
the source identity of every automatically exposed shortlisted item. Prioritize
user goals, comparable prices and evidenced quality within proximity tiers;
budget is a ceiling, not a minimum/spending goal or cheapest-first rule.

Retain original tool/model/token/deadline limits and final-answer reserve. Once
a batch is measured, inspect whether enough nonconflicting, comparable leads
exist, rather than stopping merely because any route succeeded. If evidence is
insufficient, advance to a distinct useful batch only with original remaining
budget. No repeated attempts in the same state; no shared-destination failure
fan-out. Stop reasons distinguish sufficient options, evidence pending, catalog
exhaustion, unavailable provider and budget limit. None means market absence or
doorstep compliance. Preserve earlier useful offers across later batches.

## Quality gates

Fixtures and frozen real-inventory baselines separately test price variants,
structured-price/body conflicts, negations, conflicting/unknown restrictions,
changed occupants and soft preferences, pause, replay and owner fencing. Verify
actual active entrypoints, not legacy helpers. Prove known-conflict automatic
route attempts are zero while explicit inspection is still available. A new
independent first-submit rental cohort must retain every failed result, source
comparability table, complete read-only inventory replay and per-item route
alignment. Format validity is not goal completion/global optimality.

Full backend/Contacts/Ruff and Web lint/tests/build; verify source/hot projection
equality before any cutover if derived dependencies changed. Final-head four CI,
protected merge receipt, backup/rollback and real3300/browser acceptance required.
No production/default promotion, credential or quota expansion. Old data remain
unchanged; new QA tasks are labelled. Unsupported legacy code cannot be used to
roll back newly persisted typed payloads without compatibility verification.

## Validation versus utility

Hard gates enforce ownership, source/amount/party binding and known requirement
conflicts, not a mandatory preference winner. A nearer unknown-price reference
cannot establish dominance over a priced alternative. Preserve those tradeoffs
as review evidence without exhausting correction budget or aborting useful new
options. Explicit more-options discovery excludes previous hard/catalog/epoch-
fenced details AND exposed shortlists, including when soft preferences change.
Poster attributes must not become occupant attributes after a role correction.

Keep decision diagnostics in internal workflow events. Validate the established
public trace contract before persisting a completed response; additive internal
read metadata must not poison replay or break older public snapshot readers.
Compact duplicate cards/policy paragraphs, retaining every unique price, party,
period, source span and restriction. Never raise quotas to hide larger prompts.

## Execution control is separate from accepted housing facts

Use a source-grounded transient resume proposal for explicit resumption, not an
ordinary budget/date edit or a broad inferred intent. Current pause wins over a
compound resume; hypothetical, negative and question clauses cannot authorize
new discovery. Persist the execution decision in internal workflow events,
without introducing a synthetic renter preference.

While paused, an explicitly requested source consultation may read only already
owned historical listing IDs through existing publication/current-state gates.
It cannot discover new listings, measure routes, resume search or authorize a
foreign listing. Verify actual controller execution and idempotent replay,
not just recognition helpers. Preserve failed live cohorts when these controls
were previously conflated, then qualify a fresh first-submit cohort.
