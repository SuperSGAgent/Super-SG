# SPEC-034 Product Contract — Unified Owner Listing Intake

Status: READY FOR HUMAN CONTRACT REVIEW; implementation is not authorized until Contract Freeze.

# Objective

让已登录房东通过当前上传/聊天界面确认发布时，统一调用已有标准化入库服务，
确保非法输入不会入库、网络重试不会重复建房源、同一房东的完全重复投稿可被识别，
并保留规范化证据、媒体归属和可追溯的发布结果。

# Scope

- 复用 `normalize_single_listing`、现有 Property / Unit / Listing / Observation 模型和数据库事务。
- 为 owner draft、发布请求和响应提供有界 Pydantic 类型与服务端校验；路由只负责鉴权、事务和错误映射。
- 保持 `/owner-listings` 的现有请求字段以及成功响应中的 `listing_id`、`media_count`、`status`；新增明确的 `created` / `duplicate` outcome 和 `replayed` 标记。
- 以认证用户及 `upload_session_id` 作为一次发布操作的幂等身份，不要求旧客户端增加随机请求键。
- 使用数据库记录发布回执和内容摘要，在同事务中完成规范化写入、媒体关联和回执保存。
- 仅识别同一用户、同一手工来源、相同规范化房源内容及相同媒体内容集合的重复投稿。
- 保持房东显式发布后房源 `active` / `published` 的现有行为，同时明确记录发布人和时间；不改变管理员采集审核规则。
- 最小调整房东界面的字段错误、重试、重复提示和任务完成反馈。
- 通过一个新增 Alembic migration 实施回执存储与约束，不回填、不清理、不自动合并历史房源。

## Product decisions proposed for this freeze

1. 地址、正数 SGD 月租、整租/合租模式和至少一张本人上传的图片是确认发布的必要条件。
   未知卧室数、房产类型、面积、卫浴、入住时间、家具、租期保留为空，不从模型输出缺省值补造。
   标题缺失可使用已确认地址作为展示标题；这是展示回退，不代表新的房源事实。
2. 同一操作、相同有效请求：返回已保存结果，不新增 Observation 或重新关联媒体。
   同一操作、更改内容：返回 409 `OWNER_INTAKE.IDEMPOTENCY_CONFLICT`，要求开始新的发布操作。
3. 新操作、同一房东的完全重复投稿：返回现有房源及 `outcome=duplicate`，
   不更新原房源、不新增 Observation、不重新发布已归档房源、不把新上传文件附到原房源。
   UI 明确显示“已存在，未重复发布”；新上传文件保留现状，清理属于后续工作。
4. 地址相同但描述、价格、房型或媒体不同，不能仅凭地址自动合并；跨用户和跨来源关联留到第 5 项。
5. 本次仅完成本地分支及提交。禁止推送、创建远程 PR、合并和部署；流程不得标为已合并或 DONE。

# Invariants

## INV-001 — Authenticated ownership

所有发布和回执查询均由认证上下文取得 owner；请求不能指定另一个用户。
缺失、不属于本人、不属于上传会话、已绑定其他房源的媒体均拒绝，错误不能泄露他人房源身份。

## INV-002 — Existing normalization authority

新房源的 Property / Unit / Listing / Observation 创建必须通过 `normalize_single_listing`。
路由和 UI 不另写标准化规则，不直接创建核心实体。房东服务仅补充已校验的租赁模式、租期和显式发布信息。

## INV-003 — Bounded validation and honest unknowns

禁止空白地址、非正数/非有限月租、不支持的枚举、重复媒体 ID、越界数值、超长文本和多余字段。
数值必须适合现有数据库精度，不接受会被数据库静默舍入的金额或面积。
已提供但无效的可选字段明确报错；未提供字段保留 null，不编造 0、1 或默认房产类型。
`ready` 由服务端校验结果约束，模型的布尔值不能绕过发布校验。

## INV-004 — Stable request identity

数据库唯一约束保证每个 `(owner_user_id, upload_session_id)` 只有一个已提交回执。
幂等请求摘要由版本化、确定性的有效载荷序列化产生，包含媒体 ID 顺序；排除时间戳和模型信息。
首次请求失败并回滚不消耗这个操作身份，修正后可重试。

## INV-005 — Exact replay and conflict

相同身份、相同摘要重放已存发布结果，仅将 `replayed` 改为 true。
媒体已被首次成功请求关联后，相同请求仍可重放；不得先以“媒体已使用”拒绝正常重试。
身份复用但摘要不同返回明确冲突；不覆盖回执、核心字段或历史。
回执是历史发布结果，不表示房源当前仍在售；重放不能改变当前 publication status。

## INV-006 — Conservative duplicate scope

重复投稿指纹使用版本化的全部有效草稿字段及排序去重后的服务端媒体 SHA-256，
按用户和来源隔离。仅规范化无语义差别的空白、Unicode 形式和数值表示，不丢弃房号、标点或描述。
不能用地址相同、租金接近或模型判断替代完全重复条件；不宣称完成物理房源实体识别。

## INV-007 — Atomicity and concurrency

回执、核心实体、Observation、媒体关联和发布元数据在同一个 PostgreSQL 事务提交。
数据库唯一约束及有序锁协调相同操作、跨会话相同内容、媒体争用的并发请求。
任意阶段失败均回滚，不留下孤立 Property / Unit、重复 Observation 或半成功回执。
不依赖进程内字典或单 worker 实现幂等。

## INV-008 — Source and provenance

来源由后端配置取得，只允许现有 manual / user_import 来源及 `user_provided` provenance。
错误配置、来源缺失、来源类型不允许均返回有界错误且不写核心数据。
规范化 metadata 和 rule-set version 保留现有标准化结果，不能继续伪造 `owner-chat-v1` 字段状态。

## INV-009 — Media order and association

首次成功发布按用户请求顺序关联已授权媒体，每个媒体只属于一个房源。
重复投稿不追加另一套相同媒体，也不重新分配已绑定媒体。
本次不迁移媒体文件、不改存储后端、不删除上传对象。

## INV-010 — Publication compatibility

首次发布明确设置 `active` / `published`、认证发布人和服务端时间。
租赁模式、租期、租金、可选字段及媒体在搜索读取时保持正确。
采集的 draft / review / publish 边界不受影响；重试和重复投稿不能恢复已下架或归档房源。

## INV-011 — Safe transport and traceability

响应与错误不泄露 SQL、堆栈、凭据、他人回执或完整请求内容。
回执记录 owner、操作身份、摘要、指纹版本、结果关联和时间，不额外保存整段聊天或隐藏推理。
变更、验证、迁移与回退证据保存在本 SPEC 的五个文件及 Git 提交中。

## INV-012 — Scoped delivery

遵守模块化单体与 Alembic 迁移归属；无新基础设施、不修改开发框架或历史 SPEC。
不得自动清库、回填归并、推送、合并或部署；本次不启动第 2 项及以后工作。

# Scenarios

## SCN-001 — Valid whole-unit and room publication

有效整租/合租请求各自创建一套核心记录、一条 Observation 和一个回执；返回可被搜索读取的房源。

## SCN-002 — Missing optional facts

只提供必要字段和图片也可以发布；未知字段保持 null，租期若明确提供则完整保留。

## SCN-003 — Invalid input

空白地址、零/负数/非有限/精度越界租金、无效可选字段、重复媒体 ID、非法枚举和超长内容均不能写核心记录。

## SCN-004 — Model readiness is not authority

模型返回 ready=true 但内容缺失或无效时，后端给出可理解的字段问题，不允许借 ready 绕过校验；无数据库写入。

## SCN-005 — Lost response and retry

首次提交成功但客户端未收到响应，重发相同请求返回相同房源/回执结果；核心实体、媒体和 Observation 数量不变。

## SCN-006 — Request-key reuse conflict

成功后用同一上传会话更改价格、草稿或媒体顺序请求发布，返回 409 且原房源不变。

## SCN-007 — Concurrent identical requests

两个独立数据库连接并发提交同一操作，最终仅一次创建，其余重放已提交结果。

## SCN-008 — Cross-session duplicate submission

同一用户以新上传会话上传相同媒体字节及相同规范化内容，返回 duplicate；不增加核心实体、Observation 或原房源媒体。

## SCN-009 — Concurrent duplicate submissions

同一用户的两个不同会话同时提交完全重复内容，最终仅一个 created、一个 duplicate；两份回执均正确关联。

## SCN-010 — Distinct listings remain distinct

同地址但房号、模式、租金、描述或媒体不同，不自动合并；不同用户/来源的相同内容不互相命中，也不泄露身份。

## SCN-011 — Media authorization and order

缺图、外人媒体、错误会话、已绑定媒体被拒绝；有效多个媒体严格按请求顺序保存。

## SCN-012 — Transaction failure and recovery

在规范化写入后、媒体关联中、回执保存前或提交时注入失败，事务无残留；随后重试可成功且只产生一套结果。

## SCN-013 — Configuration and permission errors

未登录、游客/无 intake 权限、错误 source UUID、来源缺失或来源类型不允许，均得到稳定错误且不发生发布。

## SCN-014 — Archived listing is not republished

已发布房源后来归档或下架，原操作重放只返回历史回执；新会话完全重复投稿提示已存在，不重新上架。

## SCN-015 — UI and compatibility

现有前端请求仍可使用；UI 分别呈现创建成功、请求重放、重复投稿及字段/冲突错误，刷新后保留上传会话以支持重试。

## SCN-016 — Migration and existing pipeline regression

新增迁移可在隔离 PostgreSQL 中 upgrade / downgrade / upgrade，既有房源和 Observation 不变。
原手工 intake、SPEC-012 会话、采集审核发布及搜索测试保持通过。

# Out of Scope

- 跨网站、跨用户实体解析，模糊相似度判定、历史数据合并或既有重复房源回填。
- 已发布房源编辑、删除和重新上架流程；完整的房东聊天权威状态/逐字段证据系统。
- Supabase Storage 媒体迁移、公开媒体权限修复、文件内容检测和文件清理（第 2 项及以后）。
- Mock 结果移除、需求匹配扩展、新采集来源、worker 调度或定期清理。
- 微服务、Redis、Celery、Kafka、外部消息、支付、预约与自动联系。
- 框架升级、历史 SPEC 修改、远程 PR/CI、推送、合并或部署。
