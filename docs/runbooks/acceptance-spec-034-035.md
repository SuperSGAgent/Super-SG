# SPEC-034 / SPEC-035 隔离验收环境

创建日期：2026-10-11。已获用户授权建立并保留本地验收环境；禁止修改业务环境、推送、合并或部署。

## 地址与隔离

| 用途 | 地址 |
| --- | --- |
| 普通用户网页 | http://127.0.0.1:3100/rentals |
| 浏览已发布房源 | http://127.0.0.1:3100/rentals/browse |
| 管理员房源库 | http://127.0.0.1:3101/admin/listings |
| staging 预览 | http://127.0.0.1:3101/admin/acquisition → Review |
| API 文档 | http://127.0.0.1:8100/docs |
| 测试 Supabase Studio | http://127.0.0.1:55323 |

- 独立 Supabase 项目 `super-sg-acceptance-034-035`，拥有自己的容器、网络、持久卷、Auth 用户和数据库。
- PostgreSQL 端口 55322；Auth / Storage 端口 55321。该实例内的 `listing-media`（50 MiB）、`acquisition-staging`（20 MiB）均为私有桶，不与业务实例共享对象。
- 运行目录：`/Users/rookie/Projects/super-sg-acceptance-034-035`，仅当前用户可访问。
- 初始应用源码快照 `008554aecb21`，独立源码、环境变量文件和构建目录；后续视觉修复仅同步下文列明的服务、DTO、路由及房东界面文件。
- 原 `.env`、`.env.local`、`supabase/config.toml` 哈希和 DB/Auth/Storage 容器身份、启动时间保持不变。
- 只读复制现有模型配置到验收后端；真实 AI 对话使用原模型账户额度。未复制业务房源或用户数据。
- 不启动采集、清理、工作流 worker；历史 migration 内置采集源也已在测试库禁用。

## 测试账户与权限

密码见运行目录的 `验收账户与步骤.md` 或 `accounts.json`，不提交 Git。

| 身份 | 邮箱 | 用途 |
| --- | --- | --- |
| 房东 A | owner-a@acceptance.supersg.test | 上传、发布、重复投稿、自己的未发布预览 |
| 房东 B | owner-b@acceptance.supersg.test | 跨账户隔离，有独立未完成任务 |
| 租客 | tenant@acceptance.supersg.test | 浏览已发布且 active 的房源 |
| Guest | 无需账户 | 页面自动建立真实 Supabase 匿名会话 |
| 审核管理员身份 | reviewer@acceptance.supersg.test | 管理员测试令牌绑定此 subject |
| 仅采集权限身份 | collector@acceptance.supersg.test | HTTP 检查使用独立 listing:acquire 令牌，无 review 权限 |

管理员页面沿用当前产品的静态管理令牌机制：3101 是仅监听本机的专用验收入口，预置
`listing:review`、`listing:acquire`、`admin:data`、`admin:audit` 测试令牌；3100 不含管理令牌。
在 3100 登录 reviewer 邮箱不会自动开启管理后台。本轮不验证或改造管理员登录/RBAC。
两个角色令牌有效期 7 天；续期命令见下文。Storage 服务密钥和模型密钥仅存于后端运行文件，未进入网页或 Git。

## 样本与操作步骤

初始库有 5 套核心房源：`TEST A - Published image and video`、`TEST B - Published apartment`、
`TEST A - Admin draft`、`TEST A - Archived`、`TEST A - Unavailable`。
另有 3 个未完成房东任务、1 个离线 staging 预览，以及实际网页发布的 `TEST UI - Browser publication`。
全部为合成测试资料。媒体文件在运行目录 `fixtures/`：3 张 PNG、4 秒 H.264 的 `room-tour.mp4` 和用于拒绝测试的 `rejected.txt`。
`fixtures.json` 保存各样本 ID 和精确发布请求，不含签名读取 URL。

1. 以 Guest 打开 Browse listings：应只见 published 且 active 的房源；不见 draft、archived、unavailable。
   打开 A 的详情，检查图片与视频；Guest 选择发布房源应被提示先登录。
2. 登录 A，进入 Task history，恢复“验收：待发布图片视频房源”。预览图片视频，点击“确认并写入数据库”。
   应提示成功、禁用发布按钮；刷新并恢复任务后仍保留结果。
3. 点“新任务”，例如输入：`这是合成验收房源，标题 TEST MANUAL 001，地址 998 Acceptance Road Singapore，整租，月租 2500 SGD，其他字段未知。`
   上传 `room-1.png` 和 `room-tour.mp4`，等待回复与预览，然后确认发布。
   必需条件是地址、正数 SGD 月租、整租/合租模式、至少一张本人图片；可选未知字段可为空。
4. 恢复“验收：完全重复投稿”并确认，应恢复原重复结果，不新增原房源或媒体。
   自动验收已记录一次 duplicate 回执。相同聊天文字可能被模型生成不同描述，因此精确去重应使用此预置任务或 HTTP 脚本。
5. 退出 A，登录 B。Task history 应只见 B 的未完成任务，恢复后只有 B 的私有图片。
   租客和 Guest 仍可查看 A、B 已发布房源。
6. 打开管理员房源库，检查 draft、archived、unavailable 的详情图片；Acquisition → Review 可预览离线 staging 图片。
   staging 样本用于媒体权限预览，无需启动任何采集。
7. 可在管理员详情 Edit 中归档一个 TEST 已发布样本，填验收原因并保存。普通用户刷新后不应再搜索到它。
   旧签名链接最多仍可使用 300 秒；验收重点是不能再申请新链接，不要求已签发链接立刻失效。
8. 重试、冲突、精确去重和存储绕过不能只靠按钮验收。准备状态下执行下面的自动检查。
   人工修改样本状态后，固定权限矩阵可能按设计失败；脚本不会重置你的验收数据。

## 检查与已知限制

在仓库目录执行：

```sh
apps/api/.venv/bin/python scripts/acceptance/verify.py
apps/api/.venv/bin/python scripts/acceptance/environment.py check-isolation
```

本轮已完成：77 项真实 Auth/API/PostgreSQL/Storage 检查；115 项相关回归测试（2 条 Alembic 配置弃用警告）；
私有桶配置检查；验收工具 Ruff/格式检查；独立目录 Next.js 生产构建。
浏览器验证了真实登录、登出、账户切换、历史恢复、图片加载、视频解码播放、聊天、文件上传、确认发布、
Guest 浏览、管理员草稿及 staging 图片预览。

初次验收的浏览器发布出现一次 `Failed to fetch`，保留同一会话重试后成功，数据库只有一条对应发布回执。
当时 Qwen 文本对话成功、视觉描述未返回；下述限定修复已解决视觉模型调用与失败提示。
AI 文案仍可能追问可选字段、要求真实照片；本轮不扩展修改发布规则或声称完成聊天质量评估。

证据保存在运行目录：`verification.json`、`logs/regression.log`、`logs/storage-check.log`、
`logs/web-build.log`、`ui-publication.png`、`ui-acceptance.png`。凭据、签名 URL 不提交 Git。

## 保留、重启与停止

本轮结束保留数据库、对象、账户、任务和三个服务进程。关机后启动 Docker Desktop，再执行：

已实际验证测试角色令牌续期及三个应用停止/重启，数据与用户会话保留，重启后 77 项 HTTP 检查再次通过。

```sh
cd /Users/rookie/Projects/super-sg-agent
apps/api/.venv/bin/python scripts/acceptance/environment.py supabase-start
apps/api/.venv/bin/python scripts/acceptance/environment.py start
```

仅停止测试网页/API，保留 Supabase：

```sh
apps/api/.venv/bin/python scripts/acceptance/environment.py stop
```

另需停止测试 Supabase 时，必须指定测试目录（默认保留卷）：

```sh
node_modules/.bin/supabase stop --workdir /Users/rookie/Projects/super-sg-acceptance-034-035
```

管理员测试令牌 7 天后过期，以下命令只续期已有角色并重启三个测试应用：

```sh
apps/api/.venv/bin/python scripts/acceptance/environment.py renew-roles
```

## Git 追溯与复建

基线 `codex/baseline-acceptance-034-035-20261011` → `008554a`；分支 `codex/acceptance-spec-034-035`。
本次提交只增加验收工具、手册与记录，不修改应用服务代码。撤销时 `git revert <本轮提交号>`，
不要 reset。Git 回退不会删除外部验收数据或停止进程，先按上文停止即可。

从零复建仅限运行目录不存在时：依次运行 `environment.py init`、`environment.py supabase-start`、
`provision.py`、`environment.py start`、`seed.py`、`verify.py`（均在 `scripts/acceptance/` 下）。
禁止对保留环境重复初始化或 seed；脚本拒绝覆盖已完成环境。
数据库迁移明确使用规范链 `20261011_0036`，没有合并历史 Alembic 分支。

## 视觉描述限定修复 — 2026-10-11

用户已明确批准诊断后的限定方案。基线 tag `codex/baseline-vision-analysis-20261011` → `5e34e0f`，
独立分支 `codex/fix-vision-analysis`。变更及批准记录见 SPEC-035 `review.md`，冻结的原合同未改写。

原因：原配置与验收配置均未显式设置视觉模型，默认 `qwen-vl-max` 在当前接口返回
`404 model_not_found`。当前账户的 `/models` 列出 `qwen3-vl-plus`，真实图片/视频对照调用均成功。
现在仅验收目录 `backend-env.json` 显式设置 `LLM_VISION_MODEL=qwen3-vl-plus`；业务 `.env`、
全局默认值、文本模型、密钥、DB/Auth/Storage 配置保持不变。

代码把视觉调用移入服务层，返回有界 Pydantic 状态及 `analysis_error_code`，拒绝将空值、非字符串、
畸形/超长响应视为成功；视频 `fps=0.5` 放在 `video_url` 同级。失败日志仅含安全模型名、媒体类型、
HTTP 状态、白名单上游错误码、内部类别和耗时，不记录密钥、媒体、完整 URL、异常正文或描述。
页面显示每个文件的分析状态，可展开描述；分析失败仍保留已上传文件，状态随新任务快照保存。
没有新增分析重试接口、历史描述回填、数据库迁移或自动任务。

### 本轮验证与保留样本

- 后端相关回归 **151 passed**；环境更新/回退工具 **4 passed**。
- 前端全部现有测试及新增反馈测试 **118 passed**；Ruff、ESLint、TypeScript/Next 生产构建通过。
- 冻结合同校验通过且摘要不变；开发框架资格检查 **42 passed**。
- 隔离环境真实 HTTP/Auth/Storage **77 checks passed**，原访问权限矩阵保持通过。
- 网页真实登录房东 A、上传 PNG 和 4 秒 MP4：均返回非空中文描述，进入后续对话，刷新可恢复。
  视频完成解码（960px 宽、4 秒）；成功任务名为“视觉验收：图片和视频成功”。
- 短暂在验收后端用原不可用模型复现真实 404：上传文件保留，页面显示模型不可用，日志含
  `model_not_found`。随后恢复 `qwen3-vl-plus`；任务名为“视觉验收：模型失败提示（故障已恢复）”。
  该任务保留当时的失败状态作为证据，不自动重新分析；新任务上传会使用已恢复的模型。
- 原有 **13 条媒体描述哈希全部不变**，只新增本轮 3 个测试上传；未发布新的房源。
- 实际执行运行目录的 rollback → apply，恢复过程保留数据/对象；最终仍运行修复版本。
  业务配置哈希及 DB/Auth/Storage 容器身份、启动时间核验通过。
- 故障测试的一次后续聊天任务同步出现 `Failed to fetch`；刷新后文件及失败状态仍从任务恢复。
  不将这次同步失败记为通过，也未扩大修改历史已有的任务同步行为。
- 后端有两条现有依赖弃用警告（Starlette TestClient、Alembic path_separator）；无失败或跳过。

用既有房东 A 账户进入 Task history，选择上述任务的 Resume；也可点“新任务”上传 `fixtures/`
中的图片/视频进行新验收。本轮样本明确标注为合成图，因此 AI 可能提醒并非真实房源照片；
它们用于验证传输、描述返回和状态展示，不用于证明真实房源判断质量。

证据位于验收目录：`vision-verification.json`、`vision-success.png`、`vision-failure.png`、
`logs/vision-regression.log`、`logs/vision-web-tests.log`、`logs/vision-web-build.log`、
`logs/vision-permissions.log` 和 `logs/api.log`。凭据及运行备份留在仓库外，不提交 Git。

### 本轮回退（先运行环境，再 Git）

在仓库目录、尚未撤销本轮提交时执行：

```sh
apps/api/.venv/bin/python scripts/acceptance/vision_update.py rollback
git revert <本轮视觉修复提交SHA>
```

第一步使用验收目录 `vision-repair-before/` 中的精确备份，恢复受影响的源码文件和原视觉模型设置，
重启三个验收应用；不写数据库或 Storage，不删除上传或历史任务。若其他工具已改过这些文件/模型，
脚本会拒绝覆盖。回退会恢复原先视觉模型不可用的问题；不会为了恢复预览而公开任何桶。
第二步保留 Git 追溯记录，不使用 reset。单独 `git revert` 不会自动更新仓库外的运行快照。

若只演练了第一步且仍保留本轮代码，可重新应用：

```sh
apps/api/.venv/bin/python scripts/acceptance/vision_update.py apply
```

本轮保留环境，未修改业务数据、业务桶或业务配置，未回填历史描述，未推送、合并、部署或开始下一项。
