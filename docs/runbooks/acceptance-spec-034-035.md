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
- 初始环境不启动采集、清理、工作流 worker；后续已按用户授权启用下文列明的手动采集，清理和工作流处理仍关闭。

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

### 从找房前台进入采集后台（2026-10-11 修复）

刷新 3100 `/rentals`，在顶部“验收环境”栏点击 **数据采集后台**，会在新标签页打开
3101 `/admin/acquisition`。桌面与窄屏均显示；前台原有账户和聊天不切换、不复制管理员令牌。
这个入口由仅验收前台配置的 `NEXT_PUBLIC_ACCEPTANCE_ADMIN_URL` 开启，默认未配置时不显示。
这不是账号角色授权改造，`reviewer` 的密码登录仍不自动授予管理权限。

入口修复当时的 `No acquisition sources are configured` 表示测试库没有启用采集源，并非入口缺失。
入口修复本身没有启动 worker；后续手动采集启用状态及操作见下一节。

Git 基线 `codex/baseline-acceptance-admin-entry-20261011` → `e7e5ff8`，
分支 `codex/fix-acceptance-admin-entry`；范围及验收记录见
`specs/007-ui-foundation-application-shell/acceptance-entry-review.md`。
125 项前端测试、ESLint、独立 Next/TypeScript 构建、Ruff 和业务隔离检查通过。
实测 390/1280 像素布局、点击打开新标签页、API 权限边界以及回退后重新应用。

仅同步 3100 的 `app-shell.tsx` 和本地环境文件中的公开导航 URL；Next dev 自动重载，
无须重启 API 或后台。备份和哈希留在验收目录 `admin-entry-before/`，发现他人修改会拒绝覆盖。
重新应用已记录的版本：

```sh
apps/api/.venv/bin/python scripts/acceptance/admin_entry_update.py apply
```

回退时先恢复运行环境，再撤销对应 Git 提交（保留此前找房和视觉修复）：

```sh
apps/api/.venv/bin/python scripts/acceptance/admin_entry_update.py rollback
git revert <本轮导航修复提交SHA>
```

当前配置不涉及业务网页、业务数据库或业务桶。

### 手动采集已启用 — 2026-10-11

用户随后明确选择 3101 隔离环境。首次启用了 RentInSingapore 和 Hozuko；随后按用户要求
补齐遗漏的狮城租房 Shichengzufang，当前共三个来源。专用 worker
只连接测试 PostgreSQL 55322、Storage 55321；两个私有桶仍为 `acquisition-staging`
和 `listing-media`。没有给 3100 增加管理令牌，也没有改原 3000/8000 环境。

所有定时开关保持关闭。这个验收 worker 还在执行层禁用定时入队，不处理工作流或访客清理。
99.co 已按 SPEC-033 退役，离线 fixture 非真实来源，均保持停用。原有来源参数保持：

| 来源 | 默认条数 | 默认页数 | 间隔 |
| --- | --- | --- | --- |
| Shichengzufang（狮城租房） | 不设固定上限 | 不设固定上限 | 250 ms（沿用原配置） |
| RentInSingapore | 20 | 2 | 3000 ms |
| Hozuko | 最多 20 | 固定 1 个 sitemap | 3000 ms |

操作步骤：

1. 刷新 http://127.0.0.1:3101/admin/acquisition，进入 **Sources**，确认三个来源显示 **Source active**。
2. 要复现原来的采集方式，选择 **Shichengzufang**，模式为 **New and updated listings**，
   确认 **Publication window** 的起止时间（默认最近 24 小时）；保持条数和页数空白、原间隔 250 ms。
   这表示按既有时间窗口算法采集，不保证今天仍有与历史相同的数量。
   若只验收少量数据，可自行设置条数和页数上限，此时结果只代表局部采样。
   对 RIS/Hozuko 首次可把 Item safety limit 设为 5；保持间隔 3000 ms。
   RIS 可把 Page safety limit 设为 1，并检查 Publication window 的起止时间；Hozuko 页数固定为 1。
3. 保持 **Continuous collection → Enabled** 不勾选。点击所选来源的 **Collect publication window**。
4. 页面转到 **Jobs**，查看 queued/running/completed 或明确失败原因；活动任务每两秒刷新。
   原来已有的一条 completed 记录是离线媒体样本，不是新抓取结果；不要重复执行这个旧样本。
5. 完成后点击 **View results** 或进入 **Review** 审核。批准后进入 draft，发布是独立操作；
   所有操作只写入验收库和测试桶，不同步原业务库。

本轮没有代用户创建任何采集任务，也未验证真实来源当前的网络返回。
验证了按钮可用、Jobs 列表、私有桶、worker 心跳、手动模式、回退/重启和权限/隔离配置。
Jobs 曾因离线样本缺少 executor 字段报错，已改为显示 `Executor not recorded`，样本数据未改。

Git 基线 `codex/baseline-acceptance-acquisition-20261011` → `df5b9f4`，
分支 `codex/enable-acceptance-acquisition`；记录见 SPEC-014 `acceptance-enable-review.md`。
检查结果：54 项后端采集测试、20 项验收工具测试、126 项前端测试、Ruff、ESLint、独立 Next 构建通过。

重启已有验收服务（已启用标记存在时会一并启动采集 worker）：

```sh
apps/api/.venv/bin/python scripts/acceptance/environment.py start
```

仅停用本轮采集并恢复来源开关和相关运行文件，保留采集任务/证据/房源，再撤销 Git 提交：

```sh
apps/api/.venv/bin/python scripts/acceptance/acquisition.py disable
git revert <本轮手动采集启用提交SHA>
```

代码仍在时，可执行 `apps/api/.venv/bin/python scripts/acceptance/acquisition.py enable` 重新启用。
这个初始化启用命令会拒绝已有 runnable 任务或未知配置变动；普通重启使用 `environment.py start`。
修改其他验收后端配置或回退旧修复前，先停用本轮采集，避免覆盖或混用配置。
运行目录中的 `acquisition-before.json`、`acquisition-worker-before.py` 和
`acquisition-enabled.json` 提供配置/源码追溯；凭据不提交 Git。

### 补齐狮城租房来源 — 2026-10-11

原业务库存在过去 24 小时采集 213 条狮城租房房源的任务；独立验收库没有该来源。
初始化只运行迁移，未补齐原来通过配置创建的来源；此前启用脚本又只列出另外两家。
本轮修复验收工具，保留原有适配器、日期解析、去重和采集算法。没有复制业务房源、用户、
历史任务、发现水位或对象；新增独立来源 ID，全部定时开关仍关闭。

基线 tag `codex/baseline-acceptance-shicheng-source-20261011` → `a827cb7`，
分支 `codex/restore-acceptance-shicheng-source`。重试不会重复创建来源：

```sh
apps/api/.venv/bin/python scripts/acceptance/acquisition.py enable
```

本轮运行回退（仅停用狮城租房，保留其他来源、worker 和全部任务/证据）及代码回退：

```sh
apps/api/.venv/bin/python scripts/acceptance/acquisition.py disable-shicheng
git revert <本轮补齐来源提交SHA>
```

有 queued/running/retryable 狮城租房任务时，先在网页暂停或取消，回退脚本会拒绝直接停用。
回退不删除来源行；`shicheng-source-before.json` 记录新增来源 ID 和此前完整的采集回退文件。
全局 `disable` 会停用三个来源；代码仍在时，`enable` 可重新启用。

41 项测试通过（13 项临时 PostgreSQL 来源修复、10 项隔离检查、18 项适配器/worker），
Ruff、格式、Python 编译检查通过。网页已验证三个来源、手动按钮和默认参数；实际演练
单来源停用/重新启用和幂等启用。未新建采集任务，未重启任何现有进程；原验收房源、媒体、
用户任务、采集任务及记录逐行哈希不变，其他来源及业务隔离核验通过。前端无代码变更，
本轮没有重复构建。截图、测试日志和校验结果保留在验收目录的 `shicheng-source-*` 文件中。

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

## 找房需求提取限定修复 — 2026-10-11

用户确认四项诊断修复后，按 SPEC-019 实施；批准范围、代码变更和测试记录见
[SPEC-019 review](../../specs/019-authoritative-preference-state/review.md)。基线 tag
`codex/baseline-rental-preference-repair-20261011` 指向 `aaffdc2`，独立分支为
`codex/fix-rental-preference-extraction`。没有改写历史 SPEC 合同或搜索准备条件策略。

修复包括完整字段类型/枚举/范围提示、脱敏的校验错误路径与原因、复用区域目录的保守降级规则、
人数/卧室数与预算弹性识别，以及可恢复的解析状态提示。约 3000 元显示为“预算参考 / 约
S$3000 / 月（可浮动）”；明确上限保留“最高月租”。模型格式不合格不会绕过证据校验，
也不会增加模型重试。否定、多选、数字范围和含歧义的 HDB 房数保留为待确认。

### 手动验收

打开 `http://127.0.0.1:3100/rentals`，继续使用现有房东 A 测试账户。Task history 保留：

- **找房验收：三轮真实模型**：最终真实 `qwen-plus` 三轮原文对话，家庭场景、人数 3、卧室 2、
  整租、大巴窑和软预算 3000 都已确认；第二轮开始检索，第三轮重复输入不再追问地点。
- **找房验收：降级与重复失败提示（故障已恢复）**：可查看规则降级提示、识别失败提示、
  重复失败后的引导，以及刷新后保留的状态。这些是当时故障验收的记录；当前接口已恢复正常模型。
- **找房验收：三轮真实模型（初次）**：首次对照验证记录，同样不再循环追问；最终版本额外明确
  “一家三口”到 family 的映射，新对话以最终版本为准。既有对话不回填。

新任务可依次发送：

1. `一家三口想整租两房`
2. `想住大巴窑附近，预算3000左右`
3. 再次发送第 2 句，随后刷新页面。

应保留已确认条件，不再追问地点，预算显示可浮动。当前合成库存没有满足这些硬条件的房源，
应如实显示无匹配，不应凭空推荐。若测试修改条件，可另开新任务并发送“区域改成宏茂桥，最多3500”。

### 验证证据与环境边界

- 后端相关回归 **232 passed**，包含独立临时 PostgreSQL 数据库中的真实 API 测试；临时库已清理。
- 前端 **125 passed**；运行目录更新/回退工具 **10 passed**；框架资格检查 **42 passed**。
- Ruff、Python 格式、ESLint、TypeScript/Next.js 生产构建通过。
- 真实模型三轮网页与故障夹具五轮网页均验证；故障夹具只对带 `【验收降级】` 前缀的新测试消息
  模拟畸形 JSON，未调用模型供应商。夹具仅存在于临时验收进程中，已停止，应用代码没有故障开关。
- 原有 **8 个任务、4 条找房对话记录、16 条媒体记录**逐行哈希不变；只新增 3 个本轮测试任务。
  之前的视觉图片/视频仍可通过授权私有地址读取。业务隔离检查通过。
- 验收 `backend-env.json` 字节哈希不变，文本模型仍为 `qwen-plus`，视觉模型仍为 `qwen3-vl-plus`。
  业务数据、业务桶、业务配置未修改，没有历史描述/需求回填，没有推送、合并或部署。

仓库外证据：`rental-verification.json`、`rental-model-success.png`、`rental-fallback-warning.png`、
`logs/rental-repair-tests.log`、`logs/rental-web-tests.log`、`logs/rental-web-lint.log`、
`logs/rental-web-build.log`、`logs/rental-framework.log`、`logs/rental-browser-fault.log`。
这些凭据、任务和运行快照不提交 Git。

### 回退与再次应用

在撤销代码提交前，在仓库根目录执行：

```sh
apps/api/.venv/bin/python scripts/acceptance/rental_update.py rollback
git revert <本轮找房修复提交SHA>
```

第一步从 `rental-repair-before/` 恢复受影响的验收源码，重启验收应用；不修改数据库、对象或配置，
保留上一轮视觉修复。若别的工具改过源码、配置或备份，脚本会拒绝覆盖。Git 回退本身不会更新
仓库外运行快照。若只演练了运行回退且仍保留本轮代码，可用 `rental_update.py apply` 重新应用。
本轮已实际演练回退和重新应用；最终保留正常运行的修复版供验收。

## 狮城租房联系方式修复（2026-10-11）

已在保留的隔离环境使用 `shichengzufang-html-v6`，分别采集电话、WhatsApp 和微信；
仅 `listing:acquire` 管理员可以在采集证据中按需查看。租客端、搜索、公开描述和 AI
输入不包含这些联系方式。详情见 [SPEC-014 变更记录](../../specs/014-web-listing-acquisition/acceptance-enable-review.md)。

操作：

1. 打开 `http://127.0.0.1:3101/admin/acquisition`，刷新页面。
2. 在 Sources 中找到 Shichengzufang，设置日期范围，手动点击 Collect publication window。
   旧任务的快照仍为 v5；升级后应从 Sources 新建任务，不用旧任务的 Repeat exact window。
3. 完成后 Jobs → View results → Review evidence → 查看联系方式。
   三类分别保存；网页没有提供的字段显示“未提供”，不会把 WhatsApp 猜作电话。
4. Review 中保留 `CONTACT ACCEPTANCE - synthetic room`，可直接查看三个合成字段及隐藏按钮；
   此项仅用于验收，不是真实房源，不需要批准或发布。

旧记录不会自动补全。需要更新时手动新建覆盖相应房源的采集任务；保留历史版本，并生成新的
联系方式版本。定时采集继续关闭。数据库、桶、账户均保留供验收。

本轮基线 tag `codex/baseline-shicheng-contacts-20261011` 指向 `78555a6`，分支为
`codex/fix-shicheng-contacts-20261011`。回退前完成或取消未结束的验收采集任务，在仓库根目录执行：

```sh
apps/api/.venv/bin/python scripts/acceptance/contact_update.py rollback
git revert <本轮联系方式修复提交SHA>
```

先恢复运行快照和验收来源的 parserVersion，再撤销代码。回退不会删除新旧采集记录、
原始证据或联系方式，不使用 `reset --hard`。如其他工具已修改运行文件、来源配置或环境配置，
工具会拒绝覆盖，需要先检查差异。

## 推送与合并准备（2026-10-11）

用户明确授权推送当前整版并合并；目标为远端默认分支 `main`。原候选 `f187a1e` 包含
15 个尚未合入主分支的提交，包括 SPEC-034/035 和后续已验收修复。通过 PR 保留提交历史，
等待 framework/backend/frontend/security 四项检查，不直接推送 main，不部署。

合并准备分支 `codex/merge-acceptance-20261011`；基线 tag
`codex/baseline-release-integration-20261011` 指向 `f187a1e`。
预检查发现新增真实 Storage 测试需要 CI 提供 Supabase；因此仅在 GitHub 临时 runner 中
启动独立 `super-sg-ci` 项目，将临时凭据遮蔽后写入步骤环境，测试完成后销毁。
联系方式数据库测试额外允许 GitHub Actions 的独立 PostgreSQL 服务，同时保留本机
55322 临时测试库限制，拒绝业务 54322、验收主库及远程地址。

本机检查：后端 Ruff 通过；625 个后端测试通过，另 2 个依赖相对路径的迁移检查在
API 工作目录重跑通过；127 个前端测试通过；CI YAML 解析和 Git 空白检查通过。
临时测试数据库和临时测试桶已清理，现有业务和保留验收服务未改动。
实际远端 CI 与合并结果以关联 PR 为准；不通过关闭检查、管理员绕过或强制推送完成合并。

首次远端 CI 已通过 framework/frontend/security；backend 的完整迁移初始化暴露出
原 PostgreSQL CI 服务没有 Supabase `anon` / `authenticated` 角色。仅在该临时 CI 服务
初始化两个 NOLOGIN 角色，使既有 REVOKE 迁移真实执行；不删减迁移或权限断言，不改变
业务数据库角色。修复提交后重跑全部必需检查。
