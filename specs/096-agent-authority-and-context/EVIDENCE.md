# SPEC096 implementation evidence

Status: controlled regression passed; final full regression and real-model/browser
acceptance remain pending. Not merged or deployed to the formal service.

## Replaced authority paths

- `rental_goal_policy.current_goal_occurrence` is shared by V2 live binding,
  canonical acceptance and retained-goal origin restoration. V1 historical
  semantics remain separate. Original quoted, denied and reported goals remain
  non-authorizing.
- `RentalEffectPolicy` is consumed by planner readiness, tool admission, completion,
  price-example validation and factual presentation review. Existing owner/source,
  readiness, writer, budget and replay checks remain necessary downstream.
- `current_resume_scope` is shared by live and cold control reconstruction. It
  preserves whole original scope and requires an explicit resume atom and exact
  model-proposed request conjuncts; it cannot invent or clip permission.
- `TaskPresentationV2` replaces the mutation-capable final response contract in
  both transports. A separate pre-effect guard rejects mutations even from an
  unexpected internal step. Evidence fields remain intact.
- Shared semantic assessment revision is r11. Old identities remain stale rather
  than being restamped under changed provenance semantics.

## Measurements and controlled verification

Private logs and actual exit receipts are under
`~/.local/share/super-sg-system-repair-20261101/codex-system-096-v1/`.
They are not committed because runtime evidence may include private task data.

| Check | Actual result |
| --- | --- |
| Factored final response schema | 10,372 → 3,466 UTF-8 bytes (6,906 fewer; about 67%) |
| Goal/policy composition unit tests | 251 passed |
| Lifecycle/policy regression | 268 passed |
| Presentation contract regression | 91 passed |
| Delivery/continuation consistency unit regression | 192 passed |
| Database continuation/answer-review integration | 43 passed |
| Mixed-goal HTTP, database, cold restore and replay | 8 passed; native and Responses transports |
| Contact storage in unique disposable database | 7 passed; database removed afterward |
| Web tests | 172 passed; no skipped/cancelled tests |
| Web lint | Exit 0 |
| Isolated configured Web production build | Exit 0; Node 24.22.1; Next webpack; 17 static pages |
| Backend Ruff and diff whitespace check | Passed |

Counts overlap and must not be added together. These controlled model fixtures are
not evidence that a real provider or a fresh acceptance journey passed. The schema
measurement concerns final presentation only; the understanding schema and turn
budgets were not enlarged or claimed smaller.

## Failures preserved during development

- The first goal-origin negative test exposed past self-reported speech. Its
  original failure log is retained; shared occurrence semantics now reject it.
- Initial full-control integration executed tools but cold loading remained paused.
  The duplicate cold control validator was replaced with the shared policy.
- The diagnostic full run was intentionally interrupted to fix two independently
  reproduced policy mismatches (numeric factual delivery and retained-goal origin).
  It ended with exit 2, 4,920 passed and one failed; it is **not a full-suite pass**.
  Its source snapshot remained unchanged during execution.
- The failed comparison-presentation test supplied a `SimpleNamespace` missing the
  required `reason` field. It now uses the existing `ComparisonDeliveryStatus`
  interface; product behavior was not weakened to tolerate an invalid test object.

Original C41 failures and fixture bytes remain preserved. Suspended discovery is
reported pending, independent communication is validated and delivered, and replay
does not repeat requirement writes, provider calls or searches.
