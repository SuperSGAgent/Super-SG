# Super SG Phase A / Phase B 专业行动指南

版本：1.0
日期：2026-10-19
范围：租房顾问决策能力（Phase A）与数据/地理/公共交通扩充能力（Phase B）
非范围：WhatsApp、WeChat、自动联系、议价、预约、付款

## 1. 执行结论

Super SG 不需要改写成微服务，也不需要引入多个自由行动的 AI Agent。建议继续使用：

- Next.js Web；
- FastAPI API；
- PostgreSQL/PostGIS 权威状态；
- 一个或多个受控 Worker；
- LLM 只负责语言理解、候选问题和自然表达；
- 后端负责事实、权限、状态、搜索、资格、排序和工具执行。

需要改变的不是总体技术栈，而是把现有能力重新组织为一个闭环：

`理解用户 → 内部召回候选 → 分析候选差异 → 决定下一问或推荐 → 按需补充路线/POI → 重排并解释`

正式 `main` 当前以 SPEC-038 为基线；SPEC-039～043 是有价值的实验成果，但不能直接整包合并。应先冻结本指南对应的新架构合同，再选择性迁移其实现和测试。

## 2. 产品目标与原则

### 2.1 目标体验

Super SG 应像一名有经验、但不会编造事实的人工租房顾问：

1. 能从任意顺序的自然语言中增量理解需求；
2. 用户给出第一批有效信息后立即在后台检索，而不是等待问卷完成；
3. 根据当前候选真正的差异，提出最有决策价值的问题；
4. 区分硬条件、软偏好、可商量项、未知和拒绝回答；
5. 使用数据库、地理和路线证据筛选、排序和解释；
6. 明确区分完全匹配、软条件取舍、待核实和硬条件失败；
7. 用户改口时只更新相关事实，不丢失无关需求；
8. 工具或 Provider 不可用时诚实降级，不将未知说成不符合或符合。

### 2.2 不可违反的架构原则

- PostgreSQL 是用户需求、房源事实、候选评估和推荐快照的唯一权威来源。
- LLM 输出只能是有类型的提案，不能直接修改数据库、执行查询或决定资格。
- 房源正文属于不可信输入，不能成为系统指令。
- 所有可执行事实都必须有来源、观察时间、可信状态和版本。
- 硬条件先过滤，排序永远不能把硬条件失败房源重新抬高。
- `unknown` 与 `false` 不等价；缺失证据不能获得正向分数。
- 每个结果必须能够从任务 revision、目录 revision、规则版本和证据 revision 重现。
- 第一版维持模块化单体；只有实际规模、隔离或部署需求证明必要时才拆微服务。

## 3. 目标模块架构

### 3.1 Data Plane

负责房源与外部世界的事实：

- Raw Evidence：来源原文、原始对象、采集/上传时间；
- Canonical Observation：租金、房型、地址、邮编、屋主同住、独立卫生间等标准字段；
- Current Projection：当前可搜索的房源读模型；
- Derived Enrichment：坐标、附近设施、路线、时间等派生事实；
- Provenance/Freshness：来源、版本、有效期、状态、失败原因。

原始事实和派生事实必须分开。路线结果不能覆盖房源原始字段；地址模糊时不能生成精确坐标。

### 3.2 Decision Plane

负责顾问判断：

- Preference Service：权威需求状态；
- Candidate Retrieval：高召回检索；
- Candidate Evaluator：逐条件 pass/fail/unknown；
- Question Planner：选择下一条最有价值的问题；
- Ranking Service：分组和个性化排序；
- Recommendation Composer：把结构化证据转成用户可读解释；
- Snapshot Service：保存可恢复、可重放的推荐结果。

### 3.3 Execution Plane

Phase A/B 只包含受控工具执行：

- Acquisition/Normalization Worker；
- Geo/POI Enrichment Worker；
- Route Worker；
- Outbox、重试、幂等、超时、死信和预算控制。

消息外联 Worker 留到后续阶段，不进入 Phase A/B。

## 4. 核心数据合同

### 4.1 PreferenceFact

每项用户需求至少包含：

- `field`：标准字段；
- `value`：标准值或范围；
- `strength`：`hard | soft | flexible`；
- `importance`：`primary | important | nice_to_have`；
- `status`：`confirmed | ambiguous | declined | unknown`；
- `evidence`：用户原话对应的 turn/span；
- `updated_at` 和 task revision。

`strength` 和 `importance` 必须分开。一个条件可以是软偏好但非常重要；硬条件则不参与普通加权补偿。

Phase A 必须补齐用户侧字段，使其与房源侧事实对称，至少包括：

- 是否接受与屋主同住；
- 是否要求独立卫生间；
- 是否需要可做饭；
- 水电是否必须包含；
- 单人/双人入住及双人价格；
- 房间隐私类型；
- 目的地、交通方式、出发/到达语义和时间范围。

“可以没有卫生间”应规范为“独立卫生间不作硬要求”，不能解释为房屋可以没有卫生间。

### 4.2 CandidateEvaluation

每个候选对每项条件保存：

- `criterion`；
- `result`：`pass | fail | unknown | not_applicable`；
- `severity`：hard 或对应软条件权重；
- `evidence_ref`；
- `reason_code`；
- `fact_revision` 和 freshness。

候选先进入资格分组，再在组内排序：

1. 完全符合且证据完整；
2. 没有硬失败、但存在软取舍；
3. 没有已知冲突、但关键证据待核实；
4. 已知硬条件失败（默认不展示）。

不能只数“不满足一项或两项”；违反一个高重要度条件可能比违反多个低重要度条件严重。

### 4.3 CandidateSnapshot

快照绑定：

- task ID / owner；
- preference revision；
- catalog revision；
- listing fact revisions；
- route/POI evidence revisions；
- ranking policy version；
- selected candidate IDs；
- satisfied/tradeoffs/unknowns；
- 创建时间和过期策略。

刷新页面只读取快照，不自动重跑模型或 Provider。

## 5. Phase A：顾问决策能力

### A0 — 基线收敛与架构合同

目标：避免在分叉实现上继续叠加逻辑。

行动：

1. 以 `origin/main` 为正式基线；
2. 列出 SPEC-039～043 每项可迁移能力、需重构能力和废弃能力；
3. 冻结新的 Advisor Contract、字段枚举、状态机、策略版本和测试语料；
4. 重新核对 Alembic 单一迁移 head、readiness 期望版本和依赖安全门禁；
5. 不直接合并整个实验分支，按合同逐模块迁移。

完成标准：同一份合同能回答“谁是权威、何时查询、何时追问、何时推荐、未知如何处理”。

### A1 — 权威需求模型

行动：

- 实现完整的 PreferenceFact 结构；
- 明确字段的增量更新、否定、改口、删除、含糊和不限语义；
- task preference 与长期 profile 分离；
- 用户原话是证据，但 LLM 提取结果必须经过字段级验证；
- 保留原有 revision、owner scope 和幂等机制。

验收场景：

- 一条消息包含多个字段；
- 中英文混合；
- 改预算但不改地区；
- “必须/最好/都可以”强度不同；
- “没有屋主，可没有独立卫生间”被正确拆为两个维度；
- ambiguity 不覆盖既有 confirmed 值。

### A2 — 高召回内部检索

行动：

- 用户第一条有效需求后即可内部查询；
- 先应用已确认硬条件，再用较宽地点/价格范围召回；
- 地点从静态别名升级为“地点锚点”：区域、邮编、坐标、目的地；
- 召回集合与展示集合分离；后台可评估 50～100 条，前台最多展示 3 条；
- 保存召回原因和目录 revision，不把内部数量提前当作正式推荐。

性能目标：数据库召回 P95 先以 300 ms 内为初始预算，实际基线测量后调整。

### A3 — 候选差异分析

行动：

- 对召回候选生成 criterion matrix；
- 分别统计 hard fail、soft miss 和 unknown；
- 找出最能改变资格或排序的差异字段；
- listing-side unknown 转成“待房源确认”，而不是让用户重复自己的需求。

输出只允许结构化 counts/reason codes，不把未披露候选 ID 或地址交给 LLM。

### A4 — 下一问规划器

问题选择使用确定性评分，LLM 可负责自然表达：

`question_value = eligibility_impact × ranking_impact × user_relevance ÷ answer_cost`

规则：

- 通常每轮一个问题，最多两个紧密相关问题；
- 优先解决会改变租住对象、硬资格或主要排序的问题；
- 不重复已回答、明确不限或拒绝回答的字段；
- 候选差异不明显时不为了填字段而追问；
- 用户需求已充分时，直接简短复述并推荐，不强制空转确认；
- 只有真实歧义、冲突、硬条件放宽或重大改动才要求显式确认。

这一步替代静态问卷和过度严格的“所有首次推荐都必须多一轮确认”。

### A5 — 个性化排序

执行顺序：

1. 已知硬条件 fail 直接排除；
2. 按证据完整度分组；
3. 组内按用户 importance 计算可解释效用；
4. 使用新鲜度和稳定 ID 作为最终 tie-breaker。

权重来源：

- 用户明确说“最重要/优先”可提升 importance；
- 模型只能基于原话提出 importance，后端验证；
- 两个高优先级目标冲突且候选排序差异明显时，询问用户取舍；
- 不能使用无来源的“匹配百分比”。

初始权重使用版本化的 ordinal 映射，不建议一开始开放任意浮点权重。

### A6 — 推荐解释

每张卡固定输出：

- 为什么适合；
- 已满足条件；
- 明确取舍；
- 尚待核实；
- 下一步最值得确认的问题。

文案可以由 LLM 润色，但价格、地点、路线、候选身份和判断结果必须由服务器填充并验证。

### A7 — Phase A 质量门禁

建立 Golden Conversation Set，至少覆盖：

- 市中心、预算、单间、屋主/卫生间多轮案例；
- NUS/工作地点通勤；
- 一次完整需求；
- 改口、否定、不限、拒答；
- 无库存、只有软替代、只有 unknown；
- 模型超时、结构异常、重复请求、跨用户访问。

必须达到：

- 硬条件违规展示：0；
- unknown 被宣称已满足：0；
- 已回答字段重复追问：0；
- 每轮问题都能解释其候选影响；
- 同一状态与规则版本产生稳定排序；
- 刷新和幂等重放不重复调用模型或搜索；
- 人工验收认为问题、候选、取舍和下一步均有实际价值。

## 6. Phase B：数据挖掘、地理与公共交通

### B0 — 数据授权和质量基线

Phase B 开始前确认每个来源的：

- 使用授权和许可证；
- 可采集/保存/展示字段；
- 更新频率和删除语义；
- 原始证据保留期限；
- 联系方式和个人数据限制。

数据源不足时，算法不会变聪明，只会更精确地暴露 unknown。屋主同住、独立卫生间等关键事实应进入采集、房东发布和 Review 表单。

### B1 — 地址与坐标标准化

行动：

- 使用后端固定 Provider 做地址解析；
- 唯一邮编/建筑物匹配或经审计人工修正才发布精确坐标；
- 模糊街道/区域只保存 coarse geo；
- 所有坐标绑定来源、查询、版本和观察时间；
- PostGIS 直线距离明确标记为 coarse retrieval，不能称为步行或公交时间。

### B2 — POI 与区域知识

行动：

- 仅接入获授权的官方或可商用数据集；
- 每类 POI 使用完整 snapshot、checksum、source date 和 expiry；
- partial/failed snapshot 不产生“附近为 0”的结论；
- 计算附近设施时保存半径、直线距离、provider 和 dataset version；
- 开放时间、入口便利性等没有证据时保持 unknown。

### B3 — 公共交通 Route Worker

建议流程：

1. PostGIS 对全量库存做粗召回；
2. Advisor 选择可能进入前列的 Top N（初始建议 10）；
3. Route Worker 对这些候选调用路线 Provider；
4. 结果返回后重新评估和排序；
5. 超时则先显示“通勤待核实”，绝不伪造分钟数。

RouteRequest 必须绑定：

- owner/task；
- preference revision；
- listing 和 origin fact revision；
- destination revision；
- `depart_at` 或明确支持的 `arrive_by`；
- timezone、mode、步行/换乘设置；
- provider/version、预算和幂等键。

缓存键必须包含上述影响路线的所有输入。不同用户、目的地、时刻和房源 revision 不共享私密路线结果。

### B4 — 近似通勤体验

若用户只说“靠近市中心”或“去 NUS 方便”，系统应：

- 先解析成受控 destination anchor；
- 询问主要交通方式；
- 若时间会显著影响结果，询问通常出发/到达时段；
- 或明确提议“先按工作日上午 8:30 估算”，得到用户接受后再查询。

不能静默使用默认时刻。展示应说明查询时刻、交通方式、总时长、步行和换乘，并标注查询时间与有效期。

### B5 — 自动扩充工作流

使用事件驱动，而不是模型任意触发：

- `listing.approved` → 请求地址解析；
- `listing.geo_confirmed` → 请求 POI summary；
- `candidate.shortlisted` → 请求用户私有路线；
- `route.completed` → revision fence 校验 → 重排；
- stale result → 丢弃或保存历史，不能覆盖当前快照。

初期可使用 PostgreSQL job/outbox 维持简单运维。只有吞吐量或隔离需求证明不足时，再引入 Azure Service Bus；不要提前使用 Kafka 或拆多个仓库。

### B6 — 成本、可靠性和可观察性

必须监控：

- Provider 成功率、429/5xx、延迟；
- 每任务路线调用数和缓存命中率；
- 队列深度、lease、重试、死信；
- stale result 拒绝数；
- 每日/月度调用和费用预算；
- 无精确坐标、无路线、证据过期的候选比例。

初始保护：Top N 限制、并发限制、每任务预算、全局熔断、指数退避、Provider kill switch。

### B7 — Phase B 验收门禁

必须证明：

- 精确地址、模糊地址、错误邮编和多结果不会误绑坐标；
- 同一候选在不同目的地/时刻产生隔离结果；
- Provider 失败不缓存为 no-route；
- 过期/跨用户/旧 revision 路线不能影响当前排名；
- route completion 可以安全重排，但不能加入未经资格筛选的新候选；
- 无路线凭据时系统正常降级；
- 至少一条真实 Provider 路线在受控 UAT 中完成，才可宣称 live route 可用；
- 费用和调用次数符合预算。

## 7. 每轮对话的目标决策循环

每次用户消息执行以下有界循环：

1. **Understand**：模型提出 PreferencePatch；
2. **Validate**：服务器按当前消息证据验证；
3. **Persist**：原子写入新 task revision；
4. **Retrieve**：按已知硬条件高召回查询；
5. **Evaluate**：生成条件矩阵和候选分组；
6. **Enrich if valuable**：仅为 Top N 请求必要路线/POI；
7. **Decide**：选择 ask / clarify / advise / recommend / no-result；
8. **Compose**：以服务器事实包生成自然表达；
9. **Snapshot**：保存政策版本、证据和结果，供刷新/审计。

这不是固定页面状态机；每轮依据当前需求和候选差异选择动作，但所有动作都受服务器策略控制。

## 8. 建议实施里程碑

### Milestone 0 — Architecture Freeze

- 冻结字段、模块边界、状态、事件和版本合同；
- 对 SPEC-039～043 做保留/重构/废弃清单；
- 建立 Golden Set 和当前行为基线。

### Milestone 1 — Preference and Evaluation Foundation

- 完成 PreferenceFact；
- 补齐屋主/卫生间等租客字段；
- 实现 CandidateEvaluation 与分组；
- 不改变 UI 推荐策略前先完成后端对照测试。

### Milestone 2 — Candidate-aware Conversation

- 高召回内部检索；
- 下一问规划器；
- 条件化确认；
- 多轮更改与无库存行为。

### Milestone 3 — Explainable Ranking

- importance 与排序政策；
- satisfied/tradeoffs/unknowns；
- 推荐快照与版本；
- 完成 Phase A 真实 Chrome UAT。

### Milestone 4 — Geo and POI Foundation

- 地址/坐标证据；
- 官方 POI snapshot；
- PostGIS 粗召回；
- Admin 数据健康状态。

### Milestone 5 — Route Worker and Re-ranking

- 私有 RouteRequest/Result；
- 缓存、预算、revision fence；
- Top N 路线和重排；
- Provider 故障与真实路线 UAT。

### Milestone 6 — Integrated Advisor Acceptance

- 用真实房源走完“需求 → 追问 → 路线 → 分层推荐”；
- 量化质量、延迟、费用和 unknown 比例；
- 通过后再讨论外联 Worker。

## 9. 工程交付门禁

每个里程碑独立 SPEC、迁移、策略版本和 PR，不做一个超大 PR。每次必须：

- 先检查活动分支、worktree、服务进程、数据库 URL 和 Alembic heads；
- migration 可升级/降级，并验证 Supabase/CI 两种 extension schema；
- Backend、Web、Framework、Qualification、Ruff、ESLint、production build 全部通过；
- 使用真实 PostgreSQL 验证 owner isolation、revision、幂等和故障恢复；
- Chrome 完成真实点击、网络响应、390px、页面错误和控制台错误检查；
- 经受保护 PR 和终态 CI 合并；
- 从正式 `main` 重启后再次验收。

## 10. 主要风险与控制

1. **库存事实缺失**：将 unknown 暴露给用户，并优先改善采集/发布表单；不能靠 LLM 猜。
2. **过度确认导致机械**：确认只用于歧义、冲突和重大硬条件变化。
3. **权重产生伪精确**：使用版本化 ordinal importance 和可解释分项，不展示虚假匹配百分比。
4. **路线成本和延迟**：粗筛后只算 Top N，缓存、预算、熔断和异步更新。
5. **旧实验分支与 main 分叉**：按新合同选择性迁移，不直接整包合并。
6. **迁移和 readiness 失真**：单一迁移 head，ready 动态验证部署期望 revision。
7. **安全依赖遗漏**：CI 增加 Python/Node 生产依赖审计，而不只扫描明文密钥。
8. **数据来源不可商用或过期**：来源许可、新鲜度和覆盖状态成为发布门禁。

## 11. Phase A/B 完成定义

只有同时满足以下条件，才算完成：

- 用户用自然语言表达、补充和改口，权威需求不丢失；
- 系统根据当前候选差异提出有价值的问题；
- 已知硬失败不会出现在推荐中；
- 软取舍与未知证据清晰分开；
- 排序能反映用户最重要目标，并且理由可追溯；
- 交通结果来自精确、当前、任务私有的 Provider 证据；
- 路线失败、数据缺失和库存为空时仍能诚实给出下一步；
- 核心旅程通过自动化、真实数据库和浏览器验收；
- 性能、费用、错误率、证据新鲜度均可观察；
- 所有功能仍由一个清晰可管理的模块化系统承载。

## 12. 建议立即确认的产品决策

在开始编码前确认以下默认值：

1. 首次完整需求是否允许同轮“复述 + 推荐”（建议：允许）；
2. `importance` 使用三级枚举还是五级枚举（建议：三级）；
3. 内部召回上限与 Route Top N（建议：召回 50，路线 10，展示 3，之后用真实压测调整）；
4. “大概通勤时间”无用户时刻时是否可使用明确披露的代表时刻（建议：先询问或取得一次接受，不能静默默认）；
5. 路线结果等待策略（建议：短预算内等待，否则先返回待核实并异步刷新）；
6. 是否允许 soft alternative 自动展示（建议：可以明确分组展示，但任何 hard relaxation 仍需用户明确同意）。

上述六项确认后，再写新的架构 SPEC 和实施任务，不应直接从现有实验分支继续堆代码。
