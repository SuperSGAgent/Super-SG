# SPEC-036 本地实施与验收记录（2026-10-12）

已按确认方案完成三项修复。代码提交 `b88732e608966b1b6eb4ba78ae253dc5fbf5a5fd`，
保留在独立分支 `codex/spec036-implementation` 和附加工作树：
`/Users/rookie/.codex/worktrees/spec036-implementation/super-sg-agent`。
原目录的 `feature/SPEC-036-rental-constraint-fidelity` 保持批准记录 `ecc6a41`，未同步产品代码，
避免影响原目录可能运行的业务进程。基线 tag `codex/baseline-rental-constraint-fidelity-20261011`
仍指向 `3802d86722ca064c157837757dab24816cc11df5`。未推送、合并、部署或处理 PR #62。

## 变更

- MRT/通勤硬条件进入后端筛选，缺乏验证依据时仅列入待确认；已知预算、卧室和家具硬条件失败仍排除。
  软通勤保持未验证，不凭空加分；现有路线缓存不能解除未绑定条件。
- 地点 hard/soft 分开传递；只有 hard 参与地址过滤。软地点复用地名目录，先评分再分页，
  使用已确认的 `0.95 × base + 5 × matched` 公式与 `m05-score-v2`，同义地点不叠加。
- 中文/英文家具要求共用后端精确词表，保留原文证据；未知、否定、矛盾与不明确取消进入澄清/待确认。
  降级解析识别明确的地点强度、MRT、通勤上限和家具要求。大小写不同的证据不能隐藏“prefer”等软强度。
- 聊天与结果页保留后端分类、显示待确认原因；旧版恢复显示历史提示，明确操作后才重新匹配。
  完整结果的条件行使用唯一条件标识，避免多个条件的 React key 冲突。
- PostgreSQL 回归发现旧格式投影缺少字段状态时，后端已经排除房源但排除计数为零；同步修复这条统计路径。
- 新增只允许指定源文件的验收同步助手、环境身份检查、哈希漂移保护及回退日志。
  无迁移、无历史事实/需求/描述回填，无业务配置或桶修改。

## 本地验证

| 检查 | 结果 |
| --- | --- |
| 修改前的三项缺陷回归 | 3 failed，成功复现条件丢失/强度丢失/家具未筛选 |
| 后端领域/API/偏好/推荐/通勤/媒体相关测试 | 262 passed |
| 独立 PostgreSQL：60 条房源、分页、计数、家具和对话重放 | 12 passed |
| 同步助手白名单、漂移与目录逃逸保护 | 7 passed |
| 前端全部现有 lib 测试（含新增行为测试） | 131 passed |
| Ruff `src tests`、助手 Ruff、ESLint | PASS |
| TypeScript、`next build --webpack` | PASS，14 个页面 |
| SPEC 合同、框架校验、框架资格测试 | PASS，42 tests；冻结摘要未改变 |
| Git diff whitespace | PASS |

后端命令在独立工作树 `apps/api` 下运行，明确设置 `APP_ENV=test`、
`DATABASE_URL=sqlite+pysqlite:///:memory:`、`FRONTEND_ORIGIN=http://127.0.0.1:3100`，
使用原仓库 `.venv/bin/python`，不读取业务 `.env`。测试文件为
`test_rental_constraint_fidelity.py`、`test_rental_extraction_repair.py`、
`test_authoritative_preferences.py`、`test_screening.py`、`test_listing_search_api.py`、
`test_progressive_recommendations.py`、`test_rental_chat_consistency.py`、
`test_commute_routes.py`、`test_media_access.py`。

数据库测试入口：
```sh
/Users/rookie/Projects/super-sg-agent/apps/api/.venv/bin/python scripts/acceptance/constraint_fidelity.py test-postgres
```
该入口先验证验收项目/端口/桶/凭据，再创建 `acceptance_spec036_tests_<uuid>` 临时数据库，
复用现有迁移在独立 schema 运行测试，最后删除该临时数据库。验收数据库本身不运行迁移。
仍有依赖原有的 Starlette/httpx 弃用提示、Node 模块类型提示；没有测试失败。
初期新增测试曾因缺少测试请求 base_revision、旧通勤测试在 /tmp 找不到相对文件而失败，
已修正测试构造及运行目录；未修改这些既有业务规则来迎合测试。

这些是本地验证与实现者自检；不冒充独立审查或远程 CI。状态停留 REVIEW，未进入已合并 DONE。

## 隔离网页验收

保留前台 `http://127.0.0.1:3100/rentals`、后台 `http://127.0.0.1:3101/admin/acquisition`、API 8100、
数据库 55322、Auth/Storage 55321。未重启采集 worker，数据库检查定时采集启用数为 0。
业务配置文件与业务容器启动身份前后哈希/快照一致。

添加的 6 条新记录均有 `[SPEC036 验收样本]` 标识，租金 1236（超预算样本 3500），没有联系信息或媒体对象。
未复制业务房源或修改原有验收房源。私有记录与截图在：
`/Users/rookie/Projects/super-sg-acceptance-034-035/spec036-evidence/`。

1. 旧 v1 对话刷新，在聊天和完整结果页均显示“历史推荐 · 请重新匹配”；未重写旧快照或自动调用模型。
2. 新任务输入：
   `一家三口，整租两房，最好住大巴窑，预算最多1300，必须家具齐全，必须靠近 MRT，通勤最多30分钟。直接推荐房源。`
   实际模型输出被截断，现有脱敏日志记为 `output_truncated`；界面明确提示降级。
   文字规则保留所有上述条件，得到 0 确认 / 5 待确认。
   A 大巴窑全家具、B Jurong East 全家具和 D 家具未知均可见；C 部分家具、E 超预算、F 卧室不足被排除。
   两个额外待确认来自原有验收库存的缺失事实，未修改它们。
3. 输入：`取消 MRT 要求，取消通勤限制，其他条件不变。直接推荐房源。`
   该轮模型解析成功；A/B 变为确认匹配，D 仍明确提示家具证据缺失。
   聊天、完整结果与 API 均为 2 确认 / 3 待确认，保留原预算/人数/卧室/家具与软地点。
4. 当前 v2 对话刷新后保持同样分组；展开完整依据检查 MRT/通勤说明。
   最终代码的新浏览器标签页再次展开条件明细，控制台 error 列表为空；最终汇总截图为 `final-results.png`。
5. 其他测试账户访问该任务、推荐、未公开私有媒体被拒绝。
   重放第一轮相同 message ID 返回原推荐；读取前后全部已存在对话/快照/工作流行哈希一致。
6. 3101 采集后台正常显示三个现有来源和手动创建入口，定时启用框均未选中；没有创建采集任务。

应用两轮 AI 验收使用既有验收配置；没有修改模型、限额或供应商配置，没有运行独立模型审查流水线。
精确通勤验证引擎与“靠近 MRT”阈值仍按 SPEC 留待后续；这一版保证未验证条件不会成为确认匹配。
旧采集库存中部分媒体显示不可用，属于原有数据/权限边界，未回填、重抓或修改媒体配置。

## 回退（需要时执行；当前保留修复版）

在上述实施工作树运行，**先回退验收副本，再回退 Git**：

```sh
/Users/rookie/Projects/super-sg-agent/apps/api/.venv/bin/python scripts/acceptance/constraint_fidelity.py rollback
git switch -c codex/revert-spec036
git revert b88732e608966b1b6eb4ba78ae253dc5fbf5a5fd
```

助手只恢复 `spec036-before/manifest.json` 中的 15 个源文件，验证修改前后哈希后只重启
验收 API/前台/后台；保留数据库、桶、采集 worker、所有既有记录和六条合成记录。
回退/重新应用在本轮已实际演练，最后状态为 after（修复版）。
若文件被其他工具更改，助手会拒绝覆盖；先检查漂移，不能强制绕过。
Git revert 仅撤销本次产品/测试/助手提交，不删除本验收记录；若要恢复修复版，先撤销该 revert，
再运行助手 `apply`。旧版仍有原来的误判问题，回退后不能把旧界面的“匹配”当作已修复结论。

---

以下为原冻结与规划历史记录，保留用于追溯；“待确认/尚未实施”描述不代表当前交付状态。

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
