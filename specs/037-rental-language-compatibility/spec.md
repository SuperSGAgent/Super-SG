# SPEC-037 — Rental language compatibility repair

Status: implementation authorized by the repository owner in this chat on 2026-10-12:
“修复，实际用户问题是非常多样，需要提升系统的兼容性”.
This follow-up preserves the frozen SPEC-036 contract and extends its extraction repair.

## Contract

- Reuse SPEC-019 authoritative, owner-scoped, revisioned preferences and SPEC-036 evidence boundaries.
- The model remains the primary semantic extractor. No extra provider calls, model/configuration changes,
  infrastructure, schema changes, historical backfill or business-environment changes.
- Prepare one new validated patch before any persistence. A semantic failure in one proposed operation
  must not discard independently valid operations. Global revision failures cannot salvage stale proposals.
- Every retained/repaired operation still passes existing type, current-message provenance, strength and
  cancellation checks. Deterministic repair is permitted only for unambiguous explicit current-message
  evidence; conflicting, negative or unsupported phrases remain unresolved. Never trust ungrounded values.
- Expand literal fallback for soft commute targets (minutes, half an hour, Chinese/English durations),
  common room-rental expressions and explicit lease durations. Keep original lease text/evidence;
  do not turn ambiguous ranges or negated durations into exact values or derive bedroom count from rooms.
- Supplement omitted fields only when the existing bounded literal parser can establish them. Preserve
  model-supported expressions beyond the literal vocabulary; do not replace the model with phrase lists.
- “最好通勤30分钟” is a soft numeric target, not a mandatory maximum and not verified route evidence.
  “租一个房间” is shared rental; “租期一年” is a lease preference. Lease evidence unavailable in inventory
  must be disclosed through existing unsupported screening, never silently counted as satisfied.
- Failure diagnostics may include closed-enum field, expected/actual strength and static failure codes;
  never log raw messages, evidence, values, provider responses or credentials.
- Recovery is visible without asking users to repeat fields already parsed. Only unresolved fields prompt
  clarification. Idempotency, ownership and one atomic revision per accepted turn stay unchanged.
- The derived soft commute display says preference, not a mandatory maximum. Lease criteria also reach
  frontend pagination. Version results as m05-score-v3 because eligibility now includes missing lease
  evidence; v1/v2 restored recommendations remain historical until explicit rematching, without rewriting
  them. Ranking weights and the existing hard/soft transit boundary remain unchanged.

## Acceptance

1. Replay the exact NUS two-turn dialogue with successful, semantically invalid, omitted-field and
   malformed model output. Retain NUS, soft budget 1500, soft commute 30, shared rental and lease 一年.
2. Test Chinese/English equivalents, punctuation/case/full-width text, explicit hard vs soft conditions,
   corrections, negation, alternatives, ranges, invalid values, stale revisions and ungrounded evidence.
3. A bad field does not erase an independently valid lease/mode/other proposal. False/ambiguous values
   must not be accepted merely to avoid a clarification. Persist no partial intermediate state.
4. Logs identify the specific closed field and strength mismatch without sensitive content.
5. Disposable PostgreSQL verifies full API flow, replay, owner isolation and unchanged prior turns.
6. Verify exact dialogue and a natural-language variant in retained isolated web 3100/API 8100;
   keep database 55322, Storage/Auth 55321, private buckets and worker unchanged.

## Non-goals

No promise to understand every possible sentence; no new routing or lease verification engine,
no changes to other ranking rules, no imports from PR #62, push, merge, deployment or next optimization.
