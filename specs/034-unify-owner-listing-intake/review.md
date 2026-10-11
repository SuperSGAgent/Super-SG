# SPEC-034 Human Review

Status: CONTRACT REVIEW ONLY — no implementation candidate exists.

## Objective

统一房东发布的标准化、校验、幂等回执及同用户完全重复投稿识别。

## Proposed behavior for approval

- 显式发布仍直接产生 active / published 房源，记录发布人和时间。
- 必填：地址、正数 SGD 月租、整租/合租模式及本人上传的至少一张图片；可选未知信息保持 null。
- 相同上传会话重试返回原结果；同一会话改变请求返回 409。
- 同用户、同来源、全部规范化字段与媒体字节相同的新投稿返回已存在房源，不重复创建、不重新上架。
- 同地址不同内容不自动合并；历史重复数据不回填，跨来源去重不在本次范围。
- 新增一个回执表，通过 Alembic 迁移；媒体仍使用现有存储，第 2 项未开始。

## Git traceability

- Baseline: `61944e8e4c4f7a3459bc6e8f4d2c427819f4de5a`.
- Baseline tag: `codex/baseline-owner-intake-20261011`.
- Branch: `feature/SPEC-034-unify-owner-listing-intake` (existing framework schema naming requirement).
- Planning commit: locate with `git log --oneline -- specs/034-unify-owner-listing-intake`.
- Implementation commits, remote PR, remote CI, independent candidate review: none.

## Validation

- Contract manifest: PASS; 12 invariants and 16 acceptance scenarios.
- Task JSON schema, executable DAG and pending-state JSON schema: PASS.
- `./devctl validate`: PASS (active Framework 0.3.13).
- `npm run framework:qualify`: PASS, 42 tests, 0 failures; simulated providers only.
- `git diff --check`: PASS during preparation; rechecked before the planning commit.
- Pending package digest: `15f4f020aa934a66f4ceecefe37dee0d937114ac1de802a7b905b8301a2062fc`.
- Product tests, migration execution, browser acceptance and business-code lint/build for this change
  are not yet applicable because implementation has not started. Prior audit test results are not
  relabeled as evidence for SPEC-034. No real database or model-provider calls were made.

## Scope / Non-Goals

Only item 1. No media migration, cross-source entity resolution, cleanup, matching changes,
framework edits, historical SPEC changes, push, remote PR, merge or deployment.

## Status

Pending the user's explicit Contract Freeze approval of the prepared spec/plan/tasks package.
The initiation request authorizes preparation but does not constitute approval of unseen contract hashes.

## Rollback

Currently only planning files have changed. The baseline tag retains all pre-change source code.
After implementation, prefer scoped `git revert` and preserve the additive receipt table until a deliberate
database decision; Git alone cannot reverse database writes. See plan.md for migration rollback safeguards.
