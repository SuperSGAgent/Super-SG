# SPEC-035 Human Contract Review

Status: CONTRACT REVIEW ONLY. Implementation has not started. User confirmation is required
for the prepared spec/plan/tasks package; no Contract Freeze approval is inferred from preparation.

## Decision summary

1. **统一存储**：房东新增图片/视频与已审核采集媒体使用同一个私有 listing-media 桶；
   staging 保持单独私有。移除公开本机 /media，不再拼接 Storage public URL。
2. **按当前权限读取**：本人预览自己的未发布媒体；Guest/普通租客只能看 published + active；
   listing:review 管理员预览采集 staging 和已关联房源的草稿/归档媒体。
   管理员不会因此获得批量浏览所有用户未关联私人上传的能力。
3. **短期链接**：后端按媒体 ID 授权签发，最长 5 分钟。归档/登出/撤权后停止新签发；
   已签发链接在剩余有效期内可能继续访问/被转发，已经下载的字节无法撤回。
4. **历史与缓存**：持久任务/推荐只保留媒体 ID；展示时刷新临时 URL。恢复旧记录不复用旧公开
   链接，不改变历史推荐排序/分数。不可恢复或未迁移的媒体明确显示不可用。
5. **安全迁移**：默认 dry-run，校验本机文件、复制验证后逐条更新存储指针，保留原文件和清单。
   媒体 ID、上传会话、所属房源、SHA、顺序及 SPEC-034 回执保持不变。不自动删除孤儿文件。
6. **执行边界**：确认后只实现本地代码/工具并在隔离环境验证。业务桶切换、现有媒体真实迁移、
   推送/合并/部署须另行授权。本次准备阶段不做这些操作。

## Why these changes are needed

Code inspection found local owner uploads behind an unauthenticated StaticFiles mount, a public canonical
Storage bucket, two different URL builders, and persisted preview URLs in owner/recommendation history.
Merely changing bucket visibility would break existing UI and old task previews. Therefore this contract
also covers reference restoration, expiry handling, copy verification and the ordered future cutover.

Details and exact acceptance rules are in [spec.md](spec.md); implementation/file boundaries, official
Supabase references, commands, migration strategy and rollback are in [plan.md](plan.md) and [tasks.yaml](tasks.yaml).

## Git evidence

- Baseline: `829723cd0490fb7cb9a19ee655d649f419ea0d63` (SPEC-034 final local acceptance).
- Included item 1 implementation: `881c260094e9d82a5b7701b0c8d0405282edf0a9`.
- Baseline tag, created before edits: `codex/baseline-media-access-20261011`.
- New branch: `feature/SPEC-035-unify-media-storage-access`.
- Planning-only commit: locate with `git log --oneline -- specs/035-unify-media-storage-access`.
- Prior branch, main, item 1 baseline tag and SPEC-034 files remain unchanged.

## Preparation validation

- SPEC contract: PASS, 13 invariants and 15 acceptance scenarios.
- Executable task schema/DAG and pending-state schema: PASS.
- Framework validate: PASS, existing version 0.3.13.
- Framework qualification: **42 passed**, 0 failed; simulated providers only.
- Scoped artifact check and git diff --check: PASS before planning commit.
- Pending semantic digest: `6d269398dc2de41fa26d73445721a132cbbba569251ca7429a789e13fdda18c9`.
- Business lint/tests/build, real Storage permission verification, migration and browser acceptance for
  SPEC-035 have **not run**: product code has not changed. Item 1 test counts are not reused as item 2 evidence.
- No business DB access/mutation, bucket changes, real media reads/copies, external model calls or deployment.

## Scope / rollback

Only the five SPEC-035 planning artifacts changed. No infrastructure, RLS policy, Alembic migration,
framework edit or product behavior was implemented. App schema changes are not currently required.

Revert the planning-only commit to withdraw this proposal; item 1 remains intact. Do not reset --hard or
force-push. After a future implementation, maintain private buckets during rollback; returning to old public
URLs is not the default recovery. Git cannot undo Storage changes or file copies. See plan.md for the
manifest-based migration/rollback limits and future cutover prerequisites.

## Approval requested

Confirm SPEC-035 as a complete package, including the access matrix, the 300-second bearer-link window,
no-public-fallback behavior for legacy files, and the separate authorization boundary for real migration.
Until that confirmation, state.json remains PLANNING / CONTRACT_FREEZE_REQUIRED with contract_freeze=null.
