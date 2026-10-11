# SPEC-036 Implementation Record

User confirmed the exact prepared package on 2026-10-11 (Asia/Singapore).
Contract freeze digest: `1be81597cae41616a69bcbbb5fecb578d8b18797358114910ab7fdb4a789a306`. Implementation is now authorized,
with local commits and isolated acceptance only; no business changes, history backfill, push, merge or deployment.
The frozen spec/plan/tasks below remain unchanged; their planning-status prose is historical.

# SPEC-036 Human Contract Review

Status: **待确认，尚未实施**。This is a planning package, not final implementation approval.

## 请确认的方案

1. **MRT／通勤硬条件**：本轮修复“条件被遗漏却标为确认匹配”。证据未形成可验证条件时，
   房源保留在“待确认”，明确显示原因；不冒充符合条件，也不误判为不符合。预算、卧室等
   已知硬条件失败的房源仍排除。软通勤要求不阻止候选，但不凭空加分。
2. **边界明确**：本轮不新增路线验证引擎、不自动调用地图、不定义“近 MRT”的距离阈值。
   现有路线仍供查看；即使存在参考缓存，也不会自动把未绑定目的地/时刻的要求升级为确认。
3. **地点软偏好**：“最好/优先住大巴窑”不排除其他区域，只按已验证地址增加至多 5 分的
   地点偏好分量；“必须/只能住大巴窑”仍过滤。复用现有地名目录，模糊软地点只提示，不误过滤。
4. **中文家具**：“家具齐全→全家具、部分家具→部分家具、无家具→无家具”；“有家具”可接受
   部分或全家具。未知、否定或冲突表达不得自动当成满足条件；保留原话和 hard/soft。
5. **历史与范围**：不回填历史记录；旧推荐显示历史版本，重新匹配后才使用新的确认标记。
   浴室数、面积、范围扩展、入住日期规则和目标预算排序不在本次修复范围。

## Evidence and baseline

- PR #62: `63bff43d69232d98958e562bd0ac09014e2e5d83`; reference only, stays OPEN.
- Current main and pre-edit baseline: `3802d86722ca064c157837757dab24816cc11df5`.
- Baseline tag: `codex/baseline-rental-constraint-fidelity-20261011`.
- Branch: `feature/SPEC-036-rental-constraint-fidelity` (schema-required branch prefix).
- Initial Git worktree was clean. No cherry-pick/merge of the old PR occurred.
- Previous read-only comparison found 104 existing tests passing and 13 isolated diagnostic checks.
  Those are baseline diagnostic evidence, **not** successful tests of this unimplemented repair.

## Package and validation

The five files are spec.md (11 invariants, 10 scenarios), plan.md, tasks.yaml (four sequential tasks),
state.json (PLANNING / CONTRACT_FREEZE_REQUIRED, null freeze) and this review record.
Planning validation passed: contract, task schema, four-wave DAG, pending-state schema and framework
validation; framework qualification **42 passed, 0 failed**, simulated providers only. The pending
semantic digest and these outcomes are recorded in state.json.
Product code/tests/build/browser acceptance have not been run for SPEC-036 because no product change
is authorized before confirmation. No business DB/bucket/configuration/process was accessed or changed.

## Delivery and rollback

Only this SPEC directory is part of the planning commit. Locate it with
`git log --oneline -- specs/036-rental-constraint-fidelity`.
Revert that documentation commit to withdraw the proposal; do not reset hard or force-push.
Planning did not sync/restart either business or acceptance apps. Existing acceptance environment remains.

No push, PR update/closure, merge, deployment or next optimization item has been performed or authorized.
Confirm the complete package before implementing, including the conservative transit-evidence boundary
and historical-result label. User confirmation must be explicitly recorded against the package digest.
