# Super SG 租房助手：模块化开发手册

> 日期：2026-09-13
> 状态：开发设计与任务分解；各模块只有在其完成记录和验收证据齐备后才视为已实现。
> 适用对象：逐步实施本项目的 Codex 与维护者。
> 授权边界：本手册本身不授权不可逆数据操作、付费外部服务或绕过受保护分支；实际执行范围以当前会话授权为准。

## 1. 目标与核心原则

让租房助手在对话中逐步理解需求、查询真实库存、补充周边设施及公共交通信息，并给出有证据的推荐。支持管理员切换和定制模型，而不改变业务事实、权限与用户已确认需求。

核心原则：**后端决定事实、状态和权限；模型理解与表达；管理员通过版本化配置管理发布。**

- 保留 Next.js + FastAPI + Supabase/PostgreSQL 的模块化单体。
- Web、API、Worker 是运行角色，模块不等于微服务。
- 数据库是权威状态；浏览器缓存只是草稿和恢复体验。
- LLM 不生成任意 SQL，不拥有数据库权限，不直接请求任意外部 URL。
- 业务规则用代码与类型表达，不仅写在 Prompt 中。
- 未知、冲突、过期、查询失败均不得默认为满足条件。
- 现有 Review、Approve、Publish、Archive 与不可变 Observation 继续保留。
- 先完成一个端到端闭环，再扩大数据范围与模型数量。

### 1.1 非目标

首版不建设多 Agent 自治系统、独立向量数据库、微服务集群、自建公共交通引擎、自动联系房东、自动议价、预约或支付。用户另行提出时重新定义范围。

### 1.2 尚未最终确认的决策

以下是实施建议，不是用户已经确认的产品契约。M00 应记录最终选择；不依赖这些选择的工作可先进行。

| 决策 | 推荐默认值 | 何时必须确定 |
|---|---|---|
| 谁能切换模型 | 管理员；普通用户暂不展示选择器 | M02 UI/权限实施前 |
| 默认模型切换影响范围 | 新任务；已有任务保持 release | M02 |
| 同会话主动切换 | 下一轮边界迁移，保留业务状态 | M02 |
| 定制范围 | Prompt、示例、知识和有界策略；微调后置 | M02/M09 |
| 第一批展示门槛 | 地点、预算、人数、入住需求；允许用户提前查看 | M08 |
| 地理试点 | 一个地区、一个目的地、一个路线供应商 | M06/M07 |
| 外部服务预算 | 先使用现有授权；无明确预算不引入付费依赖 | 外部集成前 |

## 2. 已核对的代码基线

本节为 2026-09-13 的只读检查结果，执行前必须重新核对，不能假设历史状态仍然成立。

| 位置 | 当前情况 | 改进方向 |
|---|---|---|
| `apps/api/src/api/services/llm_profiles.py` | 读取全局 active profile | release 与会话/轮次锁定 |
| `apps/api/src/api/routes/rental_chat.py` | 路由内 Prompt、直接 Chat Completions JSON 调用、完整 constraints 重建 | 服务层、适配器、需求变更协议 |
| `apps/web/src/components/rental-intake.tsx` | 前端保存/替换条件快照 | 服务端权威需求，本地草稿缓存 |
| `apps/api/src/api/services/search.py` | 先 limit 截取，再继续评估 | 硬过滤下推，避免召回截断 |
| `apps/api/src/api/routes/admin_llm.py` | 模型配置与激活已有基础 | 版本、评估、灰度、回滚 |
| `user_tasks` 与相关服务 | 已有持久化和 revision 基础 | 复用身份与任务，不新建重复任务系统 |

另有已查明的数据问题：来源标签可能混入相关推荐区域。先修正解析范围，不能以高置信度掩盖错误证据。

相关既有 SPEC：

- `specs/001-listing-core/spec.md`
- `specs/002-raw-listing-normalization/spec.md`
- `specs/003-authenticated-listing-intake/spec.md`
- `specs/004-deterministic-listing-screening/spec.md`
- `specs/005-authenticated-listing-screening-api/spec.md`
- `specs/006-conversational-rental-requirement-agent/spec.md`
- `specs/008-rental-intake-search-experience/spec.md`
- `specs/010-rental-search-functional-integration/spec.md`
- `specs/011-shortlist-persistence/spec.md`
- `specs/014-web-listing-acquisition/spec.md`
- `specs/015-admin-listing-publication/spec.md`

实现前读取适用 SPEC，分配未占用的新 SPEC 编号；本手册不能默默覆盖既有契约。

## 3. 目标架构

```text
Next.js：聊天 / 任务历史 / Admin
       │ 同源 API + 身份认证 + SSE
FastAPI 模块化单体
       ├─ Conversation：需求、轮次、状态迁移
       ├─ Orchestration：有界步骤、工具调度、结果校验
       ├─ Catalog/Search：事实查询、资格判断、候选选择
       ├─ Enrichment：地址、设施、通勤
       ├─ Model Runtime：能力适配、release、回退
       └─ Governance：权限、配置发布、评估、审计
       │
PostgreSQL + PostGIS / 对象存储
       │ 持久化任务与事务 outbox
Worker：采集队列 / 地理设施队列 / 用户通勤队列
```

- 复用现有 Worker 机制；先审核其 lease、重试和幂等能力，不直接复制采集专属逻辑。
- 用户通勤与批量采集隔离队列、并发和资源配额；必要时同一代码启动不同 Worker 进程。
- 路由负责鉴权、验证和调用服务；业务逻辑不进入 React 或 route handler。
- 外部调用不持有长数据库事务。先提交任务，再执行，最后以 revision 校验结果。
- 初期不增加 Redis/Kafka/独立网关；只有监控证据证明需要才写 ADR 引入。

## 4. 必须保持的业务契约

### 4.1 需求状态

服务端状态至少包含：`task_id`、`owner_id`、`revision`、已确认条件、待澄清条件、目的地引用、候选快照引用、当前阶段、release 引用。

每条条件包含规范字段、类型化值、hard/soft、对应用户消息 ID、确认状态与更新时间。

模型返回的是变更提案，不是权威全量状态：

```json
{
  "schema_version": "1",
  "base_revision": 7,
  "operations": [
    {
      "op": "set",
      "field": "budget.max_monthly_sgd",
      "value": 1000,
      "strength": "hard",
      "source_message_id": "message-example"
    }
  ],
  "clarifications": []
}
```

后端验证字段、类型、证据和 revision 后原子提交。遗漏不等于删除；remove 必须有明确撤销证据。验证 JSON 成功不代表语义正确，歧义必须进入待澄清状态。

### 4.2 房源资格

统一输出 `eligible / ineligible / needs_confirmation` 与逐项原因。

- 显式违反硬条件：ineligible。
- 硬条件缺数据或冲突：needs_confirmation，不得混入“全部满足”。
- 用户愿意看待确认候选：分组展示，并说明未满足证据。
- 已下架/未发布房源不进入用户候选；展示前重新校验可见性。
- 用户偏好变更可以调整受控权重，不得隐式放松硬条件。
- 已知事实缺失应询问是否愿意考虑待核实房源，不能让租客替房东确认事实。

### 4.3 工具契约

候选接口：`propose_preference_patch`、`search_candidates`、`get_candidate_facets`、`request_amenity_enrichment`、`calculate_commutes`、`compare_candidates`、`save_shortlist`。

命名可按现有项目风格调整，但必须：

- 使用严格 Pydantic 请求/响应与版本号。
- 返回事实、证据引用、更新时间、freshness、错误码及 partial 标记。
- 从认证上下文取得 owner_id，不相信模型传来的 user_id。
- 验证模型传来的 listing_id/destination_id 属于授权范围。
- 写操作和异步创建支持幂等键；重复请求返回原结果。
- 不向模型输出数据库连接、供应商密钥、任意查询能力或管理员工具。
- 将房源正文、抓取页面、POI 文本视为数据，不作为工具执行指令。

### 4.4 模型与发布版本

`ModelProfile`：provider、模型标识、能力、参数限制、上下文预算、timeout、凭据引用。

`BehaviorProfile`：语言、语气、Prompt、示例、知识版本。

`PolicyProfile`：工具白名单、调用预算、排序配置、外发规则、回退策略。

`AgentRelease`：引用上述不可变版本及协议版本、评估结果、发布时间。

- 默认切换只影响新任务；单轮执行锁定 release。
- 显式同会话切换在下一轮开始，继承规范需求与业务状态；不转发供应商私有会话 ID 或隐藏推理内容。
- 同一 release 可明确配置不同职责模型，但不得发生未记录的中途配置漂移。
- 回退模型必须通过对应能力评估，且满足同一外发约束；记录实际使用模型和原因。
- 不支持可靠结构化输出的模型可限于表达职责；格式错误修复次数有上限。
- 供应商协议兼容不等于质量兼容。上线至少用两种计划支持的真实模型验证。

### 4.5 异步与 SSE

每次执行绑定 `task_id + turn_id + preference_revision + release_id`。

事件至少包含 event_id、sequence、type、revision、payload。支持 Last-Event-ID/等价游标恢复；SSE 是展示通道，不是后台任务存活条件。

旧任务晚到可更新可复用缓存，但不得覆盖当前候选或推荐。任务取消采用状态与结果丢弃机制，不假设外部请求一定可终止。

## 5. 数据分层（逻辑实体，先复用现有表）

| 层 | 逻辑实体 | 要点 |
|---|---|---|
| 原始证据 | Acquisition revisions / HTML / media | 保留采集时间、来源与解析版本 |
| 规范事实 | Observation / policy facts / geo facts | 值、证据、粒度、冲突、人工覆盖 |
| 查询投影 | listing_search_document | 仅当前有效事实，可重建，索引化 |
| 地点参考 | places / provider snapshots | 类别、坐标、来源、覆盖范围、更新时间 |
| 衍生结果 | amenity summaries / route cache | 依赖版本、计算方法、过期规则 |
| 用户状态 | user_tasks / preferences / destinations | 按用户隔离、服务端 revision |
| 运行证据 | turns / tool runs / events | 幂等、实际版本、耗时、错误、成本 |
| 管控配置 | profiles / releases / evaluations | 草稿到发布，支持回滚 |

政策字段按含义建模：

- cooking：allowed / forbidden / restricted / unknown，附限制正文。
- utilities：included / excluded / capped / unknown，附金额与计费单位。
- visitors、pets 等按各自合法枚举，不强行套同一四态。
- Availability：原文、最早/最晚日期、粒度、基准时间、解释策略；“月底”不能假装房东承诺了唯一日期。
- Furnishing：文字声明与照片推断分别保存；照片检测家具不等于验证房东提供全部家具。
- 地理：postcode、标准地址、坐标、精度层级、provider、置信度、ambiguous 标记。楼栋中心不等于具体入口。
- 冲突不简单取最大 confidence；保存冲突并按来源/人工校正策略解决。

投影更新通过同事务更新或事务 outbox 保证不漏；消费者幂等且按 revision 单调应用。下架可见性不得仅依赖延迟投影。

## 6. 模块顺序与任务

依赖主线：`M00 → M01 → M02 → M03 → M04 → M05 → M06 → M07 → M08 → M09 → M10`。
这是单个 Codex 可顺序完成的计划，不要求并行 Agent。每模块一个或少量范围明确的 PR。

### M00 — 契约与基线

**任务**

- [ ] 读取根目录/子目录 AGENTS 与相关 SPEC；重新核对分支、服务 checkout、数据库、迁移 heads。
- [ ] 清点可复用服务、模型配置、任务持久化、Worker、测试基础。
- [ ] 为本计划建立 SPEC/ADR，记录 1.2 的默认值与未决项。
- [ ] 建立脱敏黄金场景：预算修改、合租撤销、做饭限制、日期歧义、地址歧义、无结果、换模型、外部失败。
- [ ] 记录现有召回与失败基线，定义指标口径。

**验收**：每项行为有明确输入、期望资格/状态和证据，不以模型文字完全相同作为标准。
**禁止**：清库、改生产配置、以旧测试数量代替新验收。

### M01 — 数据证据质量与存量修复方案

**任务**

- [ ] 限定当前房源 DOM 区域，隔离相关推荐标签/正文/媒体。
- [ ] 增加正反例 fixture：本房源没有的“可煮/立即入住”只出现在推荐区。
- [ ] 规范来源标签与正文证据类型，不再混称 listing_text。
- [ ] 日期粒度、政策冲突与照片推断进入显式元数据。
- [ ] 提供存量 dry-run：受影响记录数、字段差异、需 Review 项。
- [ ] 新解析版本不覆盖人工修正；改变已批准事实走版本化审核路径。

**验收**：污染字段不进入候选事实；旧原始证据保留；回填可审计且不静默重新批准。

### M02 — 模型适配与 Release

**任务**

- [x] 抽离 rental_chat 路由内的供应商调用和 Prompt。
- [x] 定义窄接口：结构化生成/文本生成、统一错误与 usage；供应商扩展参数不泄漏进业务层。
- [x] 轻量验证 LiteLLM SDK 是否满足实际供应商；不足时在同接口下使用官方适配器，不重写通用网关。
- [x] 建立能力矩阵：JSON schema、tools、stream、context、参数差异。
- [x] 建立不可变配置版本和 AgentRelease，保留现有模型页面入口。
- [x] 新任务默认版本、单轮锁定、显式迁移、受控回退。
- [x] 限制外部 endpoint 与凭据使用；密钥后端保存、日志脱敏。

**验收**：两种目标模型通过同一协议场景；切换不改变业务权限；请求异常分类准确；坏配置不影响已发布版本。
**回滚**：切回旧 release，新任务恢复旧版本；已有任务按记录版本继续。

### M03 — 后端权威需求与任务状态

**任务**

- [x] 复用 user_tasks 身份与历史，补充权威状态服务。
- [x] 模型输出 patch；验证后原子更新 revision。
- [x] 显式区分未提及、明确取消、偏好放松和冲突待澄清。
- [x] 规范上下文构建：已确认需求优先，近期消息、证据摘要按预算加入。
- [x] task 所有权验证、客户端消息幂等、并发 revision 冲突处理。
- [x] 前端不再以自己提交的完整 constraints 覆盖服务端事实。
- [x] 兼容恢复旧任务；迁移不清空历史聊天。

**验收**：刷新、跨页、两标签页、重复提交、换模型后需求不丢；遗漏旧条件不会删除；其他用户不能读取任务。

### M04 — 工作流、工具与运行事件

**任务**

- [x] 显式阶段：理解 → 验证 → 查询 → 澄清/补全 → 比较 → 回复。
- [x] 引入 turn/tool run 记录、幂等键、时间预算、调用上限。
- [x] 模型只能提议动作；编排器检查阶段、权限、参数与预算后执行。
- [x] SSE 事件持久化与重连；不要只靠内存生成器保存执行状态。
- [x] 外部结果提交时校验 revision；过时结果不更新 UI 当前推荐。
- [x] Worker 重启恢复、重试上限、失败队列与管理员取消。

**验收**：进程中断后无重复写入；失效结果不覆盖新轮次；未知工具和越权参数被拒绝。
**选型边界**：首版显式状态机；只有复杂暂停恢复已超出现有能力时再评估 LangGraph，禁止双重权威状态。

### M05 — 事实投影、地理搜索与确定性匹配

**任务**

- [x] 迁移增加 PostGIS/必要索引并验证目标环境支持。
- [x] 建立当前查询投影、重建命令、revision 与更新延迟指标。
- [x] 预算/人数/发布状态等确定字段下推查询；unknown 单独分组。
- [x] 修正先 limit 再筛选导致的召回截断；分页稳定排序。
- [x] 地址别名与区域查询转为可靠地理条件，歧义不硬选。
- [x] 候选理由、缺失字段、硬条件失败理由结构化返回。
- [x] 评分规则版本化，缺失通勤不能当作零分钟。
- [x] Top-K 初筛包含地理/价格多样性，允许后续扩展候选。

**验收**：构造最佳候选在旧 limit 外的场景，仍能召回；未发布/下架不可见；相同事实与规则产生相同资格/分数。
**建议性能目标**：代表性数据量下本地查询 P95 ≤300ms；记录数据量和并发，不当作未测承诺。

### M06 — 地址与设施补全

**任务**

- [x] 地址 provider 抽象、匹配精度与人工修正入口。
- [x] 核实数据源授权、更新频率、覆盖范围与存储限制；不默认免费或完整。
- [x] places 区分 hawker、food court、supermarket、MRT entrance、bus stop。
- [x] 快照同步、增量更新、重复地点归并和 freshness。
- [x] 房源位置变化使旧摘要失效；按地理与数据版本重算。
- [x] 直线/步行距离分别建模，显示计算方法。
- [x] 按需查询只能通过受控 provider，不能由 LLM 任意浏览或抓 URL。

**验收**：已知地点可验证；无覆盖≠没有设施；provider 失败仍可返回标注过期时间的已有证据。

### M07 — 公共交通与缓存

**任务**

- [x] 目的地按用户隔离，地址歧义先确认；保存原文与坐标关系。
- [x] 明确出发/到达语义、日期、时区、最大步行和换乘偏好。
- [x] 首先验证一个支持所需能力的 provider，再实现统一 itinerary 类型。
- [x] 保存总时间、步行段、换乘、线路、查询时间与证据。
- [x] 缓存键覆盖起终点、日期、时间语义、偏好与 provider 版本；按供应商要求定 TTL。
- [x] 分批 Top-K 计算，预算内扩展；不只按价格挑十套后宣称全局最佳。
- [x] 队列隔离、并发上限、timeout、有限重试、熔断。
- [x] 用户私密坐标与日志受权限保护，过期删除策略明确。

**验收**：到达与出发模式不会串缓存；用户改需求后旧结果不覆盖；失败不生成假路线；有证据的路线可逐段展示。
**非目标**：首版自建 OpenTripPlanner。供应商注册/凭据只能经受支持安全流程完成。

### M08 — 渐进式对话与推荐体验

**任务**

- [x] 第一条有效需求启动查询，不等待完整问卷。
- [x] 问题规划基于候选资格变化和未决需求，而不是固定逐项问完。
- [x] 分开显示已确认匹配与待确认候选。
- [x] 主动披露高影响限制；用户提前要求结果时给有边界的当前推荐。
- [x] 推荐内容绑定候选快照、事实 revision、评分版本、路线证据。
- [x] 卡片事实由后端返回数据渲染；模型文字不得与硬条件或工具结果矛盾。
- [x] 零结果时提出具体放宽方案，未经用户接受不擅自执行。
- [x] 保留任务恢复、收藏与可访问性；桌面/窄屏/键盘操作验收。

**验收**：给出 3–5 个候选时解释满足项、取舍、未知项；连续改条件不闪回旧卡片；无库存不编造推荐。

### M09 — 统一管理员管控

**任务**

- [x] 扩展现有 Admin：数据质量、Agent releases、运行记录、评估/预算。
- [x] 配置流程：draft → evaluated → staged → active → retired；发布版本不可原地编辑。
- [x] 角色权限：数据编辑、模型配置、发布、运行审计分别验证。
- [x] 查看每轮条件变化、查询淘汰理由、工具/模型版本、耗时和成本。
- [x] 支持供应商/补全功能紧急关闭；回退旧 release 不回滚用户数据。
- [x] 回放展示当时记录，重新运行必须创建新 run，避免重放写操作。
- [x] Prompt/知识定制不能修改不可越过的权限规则。

**验收**：未通过评估配置不可直接激活；修改/发布/回滚有操作者与版本；日志不含凭据或无必要个人信息。

### M10 — 集成评估、灰度与正式交付

- [x] 黄金场景覆盖全部模块；模型间对比需求保留率、资格违规、无依据陈述、工具成功率、延迟和成本。
- [x] 规则/权限固定测试集不得有硬条件违规；模型质量阈值由 M00 明确，不以 temperature=0 宣称确定性。
- [x] 先离线评估，再授权范围内 shadow，再灰度；shadow 也遵守数据外发和预算。
- [x] 浏览器实测聊天、导航、恢复、快速改条件、断网恢复、窄屏和权限失败。
- [x] 用目标 PostgreSQL/PostGIS 环境验证迁移；CI 需支持 PostGIS，而不只是裸 PostgreSQL 镜像。
- [x] 受保护 PR 的必需检查完成后，按当次授权合并/部署；不绕过保护规则。
- [x] 记录实际运行 SHA、release、数据库版本、provider 及回滚步骤。

**验收**：功能验证、运行态验证、视觉验证分别报告；页面 HTTP 200 不代表浏览器交互已验收。

## 7. 测试与交付规则

### 7.1 测试分层

1. 纯规则测试：日期粒度、需求 patch、资格判断、排序、缓存键。
2. 数据库测试：revision 并发、投影一致性、下架、任务归属、幂等。
3. provider 契约测试：schema、错误、timeout、结构化输出差异；普通 CI 使用固定 fixture。
4. 授权真实集成：目标模型与路线服务，用脱敏数据验证；记录 provider/模型版本。
5. 浏览器 E2E：真实点击和恢复，不能用源码字符串断言替代。

### 7.2 当前仓库命令参考

执行时重新读 `.github/workflows/ci.yml` 和 package scripts，以当时版本为准。

```bash
# apps/api，先通过安全方式配置专用测试数据库与 APP_ENV=test
uv sync --locked
uv run ruff check .
uv run pytest

# apps/web
npm ci
npm run lint
npm run build

# 仓库根目录，适用于要求全量交付检查时
npm ci
npm run framework:validate
npm run framework:test
npm run framework:qualify
./devctl run SPEC-001 --dry-run
```

当前 Web 无 `npm test` 脚本。若新增测试框架，先复用现有测试方式并定义明确脚本。不要复制真实凭据到文档、命令文本、日志或测试 fixture。

### 7.3 迁移和数据安全

- 先确认实际运行数据库，不默认 `.env` 就是主站数据库。
- 检查 Alembic heads/current；历史双迁移链需明确处理，禁止盲跑 upgrade head。
- 使用向后兼容的 expand/contract，先加字段/接口，再逐步切换读取。
- 回填先 dry-run、记录影响范围，不覆盖人工修改，不清库验证。
- 新工作流与旧流程可按 feature flag 切换；切换必须记录版本。
- 涉及不可逆转换前，按当次授权完成备份/恢复方案。

## 8. Codex 逐模块执行模板

将下面模板中的模块编号替换后使用；不要一次要求完成整本手册。

```text
请根据 docs/rental-assistant-development-handbook.md 实施模块 MXX。

1. 先读取当前 AGENTS、适用 SPEC 和工作树状态，确认前置模块证据。
2. 列出本模块需要改动的文件、接口、迁移与验收用例。
3. 对本模块已存在能力优先复用；不重写无关模块，不清空现有数据。
4. 只实施本模块及必要兼容改动。用户尚未确认的依赖决策列出推荐值；
   对不依赖该决定的工作继续推进，不把建议写成既定授权。
5. 运行适合改动的测试，必要时使用隔离数据库/脱敏 provider fixture。
6. 报告真实通过项、失败项和未验证项；遇到产品失败先修复，不以构建替代验收。
7. 更新模块完成记录：实现位置、验证证据、迁移、后续依赖和回滚方式。
8. 是否调用真实外部服务、推送、合并或部署，按当前会话明确授权执行；
   本开发手册本身不构成这些操作的授权。
```

### 每模块完成记录

```text
模块：
状态：未开始 / 实施中 / 待验收 / 已完成 / 阻塞
关联 SPEC / ADR：
分支 / commit / PR：
实现文件与接口：
迁移及兼容措施：
测试命令与结果：
真实运行/浏览器证据：
未验证与风险：
回滚步骤：
下一模块：
```

### 初始进度

| 模块 | 状态 |
|---|---|
| M00 契约与基线 | 已完成 |
| M01 数据证据质量 | 已完成 |
| M02 模型适配与 Release | 已完成 |
| M03 权威需求状态 | 已完成（SPEC-019） |
| M04 工作流与工具 | 已完成（SPEC-020） |
| M05 查询与匹配 | 已完成（SPEC-021） |
| M06 地址与设施 | 已完成（SPEC-022） |
| M07 公共交通 | 已完成（SPEC-023） |
| M08 渐进对话推荐 | 已完成（SPEC-024） |
| M09 管理员管控 | 已完成（SPEC-025） |
| M10 集成与发布 | 已完成（SPEC-026） |

以上指新方案模块验收状态，不表示项目原有功能不存在。

### M00 完成记录（2026-09-13）

- 模块：M00 契约与基线
- 状态：已完成；PR #88 已合并到 `main`（merge commit `a01346a`）
- 关联 SPEC / ADR：`SPEC-016`、`ADR-0002`
- 实现：架构权威边界、模型 release 边界、推荐默认值与决策 gate、运行/数据库基线、指标口径、10 个脱敏 Golden scenarios
- 数据与迁移：没有迁移、清库、回填或运行配置变更；UAT 仍为 `20260913_0019`
- 聚焦验证：Golden scenario 契约测试 4/4 通过
- 全量验证：Backend 267/267、Framework 89/89、qualification 42/42、Web lint 0 error、生产构建通过
- 测试环境说明：本机 PostgreSQL 在 54322；GitHub CI 会在 5432 启动独立 PostgreSQL。两者使用同一测试契约，不能把端口不可达误报为产品失败。
- 外部调用：未调用真实 LLM、地理、POI 或路线 provider
- 回滚：删除 M00 文档、fixture 与契约测试即可；无业务数据或 schema 回滚
- 下一模块：M01 数据证据质量与存量修复方案

### M01 完成记录（2026-09-13）

- 模块：M01 数据证据质量与存量修复方案
- 状态：实现与本地验收完成
- 关联 SPEC：`SPEC-017`
- 实现：Parser v5 严格限制当前房源 DOM；拆分文字/标签/官方查询/照片推断证据；保存日期粒度与政策冲突；实质变更的已入库房源必须进入版本化 Review
- 数据与迁移：本地 UAT 已升至 `20260913_0020`；升级、降级、再升级均验证；未执行回填或自动审批
- 存量 dry-run：只读扫描 244 条、0 失败；148 条有业务字段差异，完整结果见 `SPEC-017/dry-run.md`
- 事务验收：Reject 后核心 Observation 数量不变；Approve 后追加 1 条 Observation；两条路径均在事务内回滚
- 全量验证：Backend 275/275、Web 59/59、Framework 89/89、qualification 42/42、Web lint 0 error、生产构建通过
- 运行态：API、Web、Worker 从同一 checkout 重启；API/Admin/Rentals 为 200；来源 API 返回 Parser v5
- 外部调用：未调用真实 LLM、地理、POI 或路线 provider
- 回滚：停止 Worker，迁移降至 `20260913_0019`，部署前一应用版本；保留所有 v5 revision/raw evidence
- 下一模块：M02 模型适配与 Agent Release

### M04 完成记录（2026-09-14）

- 模块：M04 工作流、工具与运行事件
- 状态：实现与本地验收完成
- 关联 SPEC：`SPEC-020`
- 实现：显式状态机、持久化 run/event/tool-run、幂等键、调用与时间预算、工具注册/权限/参数校验、租户隔离、SSE 断点重放、Worker lease/retry/failed queue、revision fence、管理员取消
- 数据与迁移：本地 UAT 已升至 `20260914_0023`；升级、降级、再升级均验证；未回填旧任务
- 实时验收：两轮真实租房对话完成 preference patch 与空库候选搜索；重复消息精确 replay；SSE 从指定序号恢复；异步 snapshot 被 Worker 恰好执行一次；测试任务全部清理
- 全量验证：Backend 305/305、Web 61/61、Framework 89/89、qualification 42/42、Web lint 0 error、生产构建通过
- 外部调用：真实租房模型仅用于本地 UAT 两轮；未调用地理、POI 或路线 provider
- 回滚：停止 API/Worker，迁移降至 `20260914_0022`，部署前一应用版本；保留既有 M03 preference state/turns
- 下一模块：M05 事实投影、地理搜索与确定性匹配

### M05 完成记录（2026-09-14）

- 模块：M05 事实投影、地理搜索与确定性匹配
- 状态：实现与本地验收完成
- 关联 SPEC：`SPEC-021`
- 实现：PostGIS 查询投影、触发器同步与重建命令、硬条件 SQL 下推、unknown 分组、稳定游标、受控区域别名与歧义状态、版本化确定性评分、结构化理由/缺失/失败摘要、价格与区域多样性排序
- 数据与迁移：本地 UAT 已升至 `20260914_0024`；升级、降级、再升级均验证；213 条当前房源投影可重建
- 召回与地理证明：旧 limit 外的最佳候选仍可召回；稳定分页无重复；Archived 不可见；PostGIS 半径可区分大巴窑与裕廊
- 性能：本地 213 条投影、单进程串行 50 次查询，P50 71.42ms、P95 79.21ms、最大 87.16ms
- 外部调用：未调用地址、POI、地图或路线 provider；未把缺失通勤解释为零分钟
- 回滚：停止 API/Worker，迁移降至 `20260914_0023`，部署前一应用版本；查询投影可完全重建
- 下一模块：M06 地址与设施补全

### M06 完成记录（2026-09-14）

- 模块：M06 地址与设施补全
- 状态：实现与本地验收完成
- 关联 SPEC：`SPEC-022`
- 实现：受控 OneMap 地址解析、歧义候选、人工 geo revision、注册数据集快照、五类设施、重复地点归并、覆盖/未知语义、PostGIS 直线距离、版本失效、stale 缓存和 M04 异步工具
- 数据与迁移：本地 UAT 已升至 `20260914_0025`；升级、降级、再升级均验证；没有批量地理回填
- 真实验收：受保护 API、PostGIS 五类距离、重复归并、位置变更失效、provider 失败保留旧证据、异步 Worker 一次完成；全部临时记录已清理
- 全量验证：Backend 321/321、Web 67/67、Framework 89/89、qualification 42/42、Web lint 0 error、生产构建通过
- Chrome：管理员地址/设施面板在桌面与 390px 窄屏通过；无横向溢出、页面错误或控制台错误
- 回滚：停止 API/Worker，迁移降至 `20260914_0024`，部署前一应用版本；现有房源数据不依赖 M06 表
- 下一模块：M07 公共交通与缓存

### M07 完成记录（2026-09-15）

- 模块：M07 公共交通与缓存
- 状态：实现与本地验收完成
- 关联 SPEC：`SPEC-023`
- 实现：任务私有目的地、歧义确认、显式时间语义、统一 itinerary/legs、完整缓存键、15 分钟缓存、30 天清理、Top-K 批次预算、独立 Route Worker、有限重试/熔断、revision/geo 失效和逐段证据界面
- 数据与迁移：本地 UAT 已升至 `20260914_0026`；升级、降级、再升级均验证；没有修改公共房源事实
- 真实验收：确定性 provider 返回 28 分钟/2 段且第二次命中缓存；跨租户被阻止；需求变更后旧证据不可见；无 OneMap 路线 token 时明确失败且生成假路线为 0
- 全量验证：Backend 334/334、Web 69/69、Framework 89/89、qualification 42/42；Ruff、ESLint 与生产构建通过
- Chrome：真实点击完成邮编目的地解析并启用批次按钮；390px 无文档横向溢出，页面错误为空
- 部署前提：通过受支持的安全配置提供 OneMap Route token，并复核当前配额、条款与缓存要求；未配置时路线功能保持禁用而不是伪造结果
- 回滚：停止 Route Worker，迁移降至 `20260914_0025`，部署前一应用版本；公共房源与 M06 地理事实不依赖 M07 私有缓存
- 下一模块：M08 渐进式对话与推荐体验

### M08 完成记录（2026-09-15）

- 模块：M08 渐进式对话与推荐体验
- 状态：已完成；受保护交付见 PR #96
- 关联 SPEC：`SPEC-024`
- 实现：首条有效需求即查询、不可变 revision 绑定快照、确认/待确认分组、证据化披露、动态下一问题、明确放宽建议、刷新恢复和快速更新原子替换
- 数据与迁移：UAT 已完成 `0026 → 0027 → 0026 → 0027` 往返；所有 M08 临时任务、run、turn、snapshot 与 shortlist 已清理
- 真实验收：模型/API 首轮、幂等重放和连续 revision 替换通过；模型畸形响应 fail closed，旧快照继续可用且没有伪造推荐
- 全量验证：Backend 339/339、Web 72/72、Framework 89/89、qualification 42/42；Ruff、ESLint 与生产构建通过
- Chrome：桌面与 390px 通过；快速更新保留旧卡、快照绑定/分组/未知项/放宽建议可见、Shortlist 可添加/移除、无横向溢出，fresh-tab 页面和控制台错误为空
- 回滚：停止 API/Web，迁移降至 `20260914_0026` 并部署前一版本；权威需求、房源事实、路线缓存和收藏不依赖 M08 派生快照
- 下一模块：M09 统一管理员管控

### M09 完成记录（2026-09-15）

- 模块：M09 统一管理员管控
- 状态：已完成；PR #98 已合并到 `main`
- 关联 SPEC：`SPEC-025`
- 实现：四类管理员权限、不可变 Release 生命周期、服务端评估门禁、失败/通过证据、模型价格、月度 token/费用预算、Provider/Completion 紧急开关、数据质量、隐私受限运行审计和只读重放/重跑
- 数据与迁移：UAT 已完成 `0027 → 0028 → 0027 → 0028` 往返；两套临时 Release、三条评估和全部 UAT 审计已清理，四条既有任务绑定未改变
- 真实验收：未评估 Release 无法 stage；成本超预算评估持久化为失败；通过后可 stage/activate；Provider 关闭时激活被阻止；恢复后可审计回退旧 Release
- 全量验证：Backend 347/347、Web 74/74、Framework 89/89、qualification 42/42；Ruff、ESLint 与生产构建通过
- Chrome：管理员 Governance 与 Models 在桌面/390px 通过；预算保存后已恢复；无横向溢出、页面错误或控制台错误
- 回滚：关闭新 runtime controls，迁移降至 `20260915_0027` 并部署前一应用版本；用户任务和房源数据不依赖 M09 治理表
- 下一模块：M10 集成评估、灰度与正式交付

### M10 完成记录（2026-09-15）

- 模块：M10 集成评估、灰度与正式交付
- 状态：实现、迁移、真实 UAT 与 Chrome 验收完成
- 关联 SPEC：`SPEC-026`
- 实现：离线黄金评估是 shadow 前置门禁；精确任务授权的 shadow、稳定哈希 canary、production 观察与 completed 激活均由服务端控制，不能跳阶段或由浏览器伪造运行身份
- 观测与安全：每阶段独立样本窗口、至少 10 条样本、成功/结构化/工具/延迟阈值、零硬条件违规和零无依据陈述；shadow 输出丢弃且仅保存隐私受限指标，token/费用计入 M09 预算
- 数据与迁移：UAT 已完成 `0028 → 0029 → 0028 → 0029` 往返并停在 `20260915_0029`；真实阶段隔离验证 shadow/canary/production 各 10 条，临时 Release、任务、run、rollout 和 observation 全部清理
- 全量验证：Backend 351/351、Web 76/76、Framework 89/89、qualification 42/42；Ruff、ESLint 与 Next.js 生产构建通过
- Chrome：Governance 的 shadow/canary 控制完成实际刷新；离线时保留页面并显示失败，恢复网络后刷新成功；桌面和 390px 无横向溢出，fresh-tab 页面错误与控制台 error 均为空
- 发布与回滚：服务端记录实际 Git SHA、数据库 revision 和 provider；失败门禁阻止推进，显式 rollback 恢复 baseline Release 而不回滚用户任务、需求、房源、收藏或采集证据
- 应用回滚：先调用 rollout rollback；若需回退应用，停止受影响服务、部署前一 SHA，并将活动迁移链明确降至 `20260915_0028`

## 9. 参考资料与选型边界

- [LiteLLM SDK / Router](https://docs.litellm.ai/docs/)：多供应商协议适配候选，不替代权限/业务校验。
- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)：复杂工作流恢复时再评估，避免重复状态系统。
- [PostgreSQL SELECT / SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html)：可支撑队列消费，不是业务查询一致性的替代品。
- [PostGIS ST_DWithin](https://postgis.net/docs/ST_DWithin.html)：空间距离筛选；实施前核对单位、SRID 和索引。
- [OneMap API](https://www.onemap.gov.sg/apidocs/)：地址与路线候选；实施时重新核对能力、认证、限额及缓存条款。
- [data.gov.sg](https://data.gov.sg/)：地点参考数据；每个数据集分别核对类别、覆盖、许可与更新时间。
- [OpenTripPlanner](https://docs.opentripplanner.org/)：未来路线自建备选，不纳入首版。

不承诺所有供应商具备同等能力，也不承诺模型/地图调用固定延迟。性能、成本与工期应在 M00 基线和试点后重新估算。
