# SPEC-037 兼容性修复与隔离验收记录

2026-10-12（Asia/Singapore）。本轮是 SPEC-036 验收发现问题的后续修复，不是下一项优化。
用户明确授权：“修复，实际用户问题是非常多样，需要提升系统的兼容性”。

## Git 与范围

- 修改前基线：`799e33e`，tag `codex/baseline-rental-language-compatibility-20261012`。
- 独立分支：`codex/rental-language-compatibility`。
- 实施工作树：`/Users/rookie/.codex/worktrees/spec036-implementation/super-sg-agent`。
- 代码及回归提交：`0a0f8a43a547b46515cbcc87c7a7a7856a510c68`。
- 原项目目录仍停留 `ecc6a41`，产品源文件未改；无业务数据、桶、配置、迁移或历史回填。
- SPEC-036 冻结文件不改；没有读取/合并 PR #62 代码，没有推送、合并、部署或外发审查。

## 修复内容

1. 模型继续负责语义提取；增加准备阶段的逐字段校验恢复。语义错误不会使其他独立有效字段全部丢失。
   只在当前消息有明确依据时修正强度或采用文字规则，最终仍重新校验并一次原子提交。
   revision 错误不保留旧模型操作，未知字段/类型错误/无依据内容不放行，无额外模型重试。
2. 共用有限的时长/房间识别函数：数字、中文数字、半小时、小时、中英文、全角数字；
   “租一个房间/租一间房/租个房间/普通房/主人房/rent a room”对应 shared，不推断整套卧室数。
   明确“一年/半年/12个月/one year”等租期保留原文；范围、否定、冲突保持澄清。
3. 模型漏掉的明确字段可由文字规则补齐。模型成功处理的词表外语义仍可保留，例如“两个学期”、宠物要求；
   不要求用户只使用给定句式，也不宣称能覆盖所有自然语言。
4. 脱敏诊断含封闭字段名、expected/actual strength 和固定原因码，不写入原文、值或供应商响应。
5. 前后端均传递租期要求。当前无租约期限验证能力，因此硬租期只能待确认；软通勤显示“通勤偏好”。
   结果版本更新为 `m05-score-v3`，旧 v1/v2 快照按既有历史提示展示，不自动重算或修改历史。
6. 新增 SPEC-037 独立验收回退日志，复用已有同步保护；白名单为 11 个运行副本源文件。

## 自动检查

| 检查 | 结果 |
| --- | --- |
| 修改前自然语言回归 | 34 failed / 6 passed，复现原话及变体缺失 |
| 后端相关领域、API、偏好、筛选、搜索、推荐、通勤与媒体测试 | 317 passed |
| 独立 PostgreSQL 完整对话、回放、权限及旧回归 | 16 passed |
| 验收同步与漂移保护 | 13 passed |
| 前端 lib 测试 | 132 passed |
| Ruff、ESLint、TypeScript、Next webpack 构建 | PASS；14 个页面 |
| Git whitespace / 源文件隔离哈希 | PASS |

后端在工作树 apps/api 下使用原仓库虚拟环境运行，显式设置：
`APP_ENV=test DATABASE_URL=sqlite+pysqlite:///:memory: FRONTEND_ORIGIN=http://127.0.0.1:3100 PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1`。
测试文件：`test_rental_language_compatibility.py`、`test_rental_constraint_fidelity.py`、
`test_rental_extraction_repair.py`、`test_authoritative_preferences.py`、`test_screening.py`、
`test_listing_search_api.py`、`test_progressive_recommendations.py`、`test_rental_chat_consistency.py`、
`test_commute_routes.py`、`test_media_access.py`。

PostgreSQL 入口：`python scripts/acceptance/language_compatibility.py test-postgres`。
验证隔离环境身份后在 55322 创建 `acceptance_spec036_tests_<uuid>` 临时库，复用旧迁移，
运行完删除临时库。验收 public schema 不做迁移。新增四种完整 API 场景：正常、强度错误、
漏字段、模型格式错误；每种均检查重复请求不再调用模型、他人账户拒绝、旧轮次保持原状。

已有 Starlette/httpx 弃用提示不影响结果。本轮为本地验证及实现者自检，未冒充独立审查或远程 CI。

## 实际网页验收

保留地址：前台 http://127.0.0.1:3100/rentals；后台 http://127.0.0.1:3101/admin/acquisition。
API 8100、数据库 55322、Auth/Storage 55321 保持不变，复用既有 owner-a 验收账户。
只创建新的测试对话，不修改原来失败的用户对话、不新增或重抓房源。

### 原始两轮对话

1. 新任务输入 `我想在NUS找房`。
2. 输入 `预算1500左右，最好通勤30分钟，租一个房间，租期一年`。

任务 `963f991c-9b39-4605-9697-3c873884d0f5`。实际模型正常完成，extraction=model。
保存 NUS、预算1500 soft、通勤30 soft、shared、一年五项需求；无 pending clarification。
直接进入推荐，没有重复问最长通勤。聊天/完整结果页/刷新一致为 0 确认、5 待确认。
待确认原因包含租期缺少证据；软通勤保留未验证说明，不成为硬筛选阻塞。
完整结果展开明细已验证，两种软条件显示 Preference。

### 自然表达变体与模型故障

新任务输入 `我想在NUS附近租个房间，预算1500左右，希望通勤半小时，打算租半年。`。
任务 `61e68042-eb70-44a3-a04d-5935b4382ddc`。本轮模型实际输出截断：
`LLM.MALFORMED_RESPONSE / output_truncated`。
文字降级仍保存 NUS、预算1500 soft、通勤30 soft、shared、半年，无待澄清字段；
显示降级提示后正常进入推荐，不要求重复提供已表达的条件。

打开初始旧 v2 任务时明确显示历史提示，没有自动重新匹配。
验收期间结果页收藏读取以及变体任务首次创建各出现一次 `Failed to fetch`；后端和前台健康检查
均为 200，浏览器控制台未捕获详细错误；刷新后恢复。未将此瞬时连接现象冒称已修复。
变体第二次发送才进入模型，实际验收共三个已接受模型轮次。原有采集媒体部分不可用、
短租源数据的租金周期质量仍是既有库存问题，本轮未修改、回填或扩展采集范围。

证据在 `/Users/rookie/Projects/super-sg-acceptance-034-035/spec037-evidence/`：
`exact-dialogue.png`、`variant-recovered.png`、`exact-dialogue-verification.json`、
`variant-verification.json`、`before.json`。凭据不写入仓库。
所有预先存在的对话、推荐快照及工作流行哈希不变；业务配置/容器身份保护通过；
采集 worker PID 不变；定时采集启用数仍为 0。

## 回退（当前未执行，保留修复版供验收）

先回退运行副本，再撤销 Git，顺序不能颠倒：

```sh
cd /Users/rookie/.codex/worktrees/spec036-implementation/super-sg-agent
/Users/rookie/Projects/super-sg-agent/apps/api/.venv/bin/python scripts/acceptance/language_compatibility.py rollback
git switch -c codex/revert-rental-language-compatibility
git revert 0a0f8a43a547b46515cbcc87c7a7a7856a510c68
```

助手验证 `spec037-before/manifest.json` 的基线与逐文件哈希，恢复上一版 SPEC-036 源文件，
仅重启验收 API/前台/后台，保留数据库、对象、采集 worker 与本轮对话。发现漂移时拒绝覆盖。
本轮通过保护测试验证回退路径，未在用户验收期间实际切回旧版。
若还要撤销 SPEC-036，必须先撤销本次运行副本和代码，再按 SPEC-036 原回退步骤操作。
Git revert 不自动改变已经运行的副本，也不删除本验收文档所在的后续记录提交。
