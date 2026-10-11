# SPEC-035 Product Contract — Unified Media Storage and Access

Status: READY FOR HUMAN CONTRACT REVIEW. No implementation is authorized until the
user approves this spec/plan/tasks package. This is optimization item 2, based on SPEC-034.

# Objective

统一房东上传与管理员采集的媒体存储和访问授权，消除公开本机目录及公开桶对未发布、
归档和他人媒体的绕过访问；保留找房、发布、审核和恢复历史任务时正常展示图片/视频的能力。

# Scope

- 新增房东媒体只写入现有 Supabase Storage 的私有 `listing-media` 桶；采集原始证据仍在
  私有 `acquisition-staging`，经既有审核流程复制到同一私有正式媒体桶。
- 抽取/复用已有 Supabase 存储适配器，统一媒体写入和读取授权服务；PostgreSQL 保留身份、
  归属、房源关联、路径、哈希和大小，是访问决策的权威。无第二套存储或新基础设施。
- 移除 FastAPI 无鉴权 `/media` 静态目录；停止生成 Storage public URL。
- 后端按媒体 ID 和当前权限发放短时读取 URL；前端保留稳定媒体 ID，在需要显示时取得 URL。
- 处理房东预览、浏览/搜索/聊天推荐、管理员审核、历史任务和缓存中的旧媒体链接。
- 提供默认只读盘点/演练的历史本机媒体迁移工具：校验、复制、验证、逐条条件更新；不删除原文件。
- 准备可审计的私有桶配置检查/应用工具与切换手册。修改代码和配置文件不等于修改正在运行的桶。
- 本次确认后的默认实施范围仍是本地代码、隔离验证和 Git 提交；不自动迁移现有业务数据、
  更改运行中业务桶、清库、推送、合并或部署。

## Decisions proposed for approval

| 资源 | 可申请读取的人 |
| --- | --- |
| 尚未关联房源的房东上传 | 具有 intake 权限的原上传者；其他用户和 Guest 不可读 |
| 房东自己上传并关联的 draft/archived 媒体 | 原上传者（仍有 intake 权限）及 listing:review 管理员 |
| published 且 active 的房源媒体 | 具有 listing:search 的永久账户或 Supabase Guest；原上传者及 listing:review 管理员 |
| 采集 staging 媒体 | listing:review 管理员；采集权限本身不授予预览权限 |
| 采集导入的 draft/archived/inactive 媒体 | listing:review 管理员；不得从客户端宣称 ownership |
| 无有效登录会话 | 不可申请读取；网站的 Guest 由既有 Supabase 匿名登录提供 |

补充规则：

1. 签名链接默认且最长有效期为 300 秒，由后端决定，客户端不能增加时长。链接是一项短时
   bearer capability：持有人在有效期内可能转发使用。归档、下架、登出或权限撤销后停止新签发，
   不承诺立即撤回已签发链接或用户已经下载的字节；页面清除本账户的内存预览。
2. 使用两个私有桶的职责划分，不把 staging 与正式媒体合并。服务凭据仅在后端；浏览器不直接
   上传/列举/修改 Storage 对象。不新增直接客户端 RLS allow policy。
3. 新房东上传继续允许 JPEG/PNG/WebP/HEIC 和 MP4/WebM/QuickTime，单文件上限 50 MiB；
   正式桶兼容已有采集 AVIF。staging 的原有 20 MiB 限制和采集规则不改变。内容深度检测、转码、
   杀毒及 HEIC 浏览器兼容转换不在本项内；不把 Content-Type 白名单宣称为完整文件安全检测。
4. 历史本机文件不通过公开回退路径继续提供访问。上线前须完成所需历史迁移及验证；若个别记录
   缺失/损坏/尚未迁移，界面显示媒体不可用，不删除房源、不阻塞文字信息、不伪造图片。
5. 已公开分发的旧字节无法追回。切换须验证公开路径失效及缓存行为，不能只修改 config.toml
   就声称当前业务环境已安全。需要立即逐次授权/撤销的媒体代理属于另一项产品决策，未在此引入。

# Invariants

## INV-001 — Database identity and ownership

授权只使用已验证的 principal 与 PostgreSQL 媒体/房源关联；不信任客户端的用户、bucket、path、
URL、SHA 或 publication 状态。NULL/历史采集上传者不等于当前用户；关联到房源不代表拥有该房源。
未授权媒体与不存在媒体对外不可区分。上传者权限只覆盖本人上传的媒体，不覆盖同房源所有对象。

## INV-002 — Private storage and backend credentials

正式与 staging 桶都必须私有，anon/authenticated 不能绕过 API 直接列举/写入/读取私有对象。
签名 URL 是唯一对浏览器发放的短时字节读取能力。凭据、签名 token 和完整带签名 URL 不写入日志、
Git、数据库历史、任务状态或客户端持久缓存。不可回退到 public bucket 或本机公开目录。

## INV-003 — Publication-aware read authorization

严格执行上表。租客读取要求当前 Listing 同时 published/active；历史推荐快照、已收藏记录、
曾成功发布的回执不能授予当前读取权。管理员沿用 listing:review，不扩展普通用户或采集权限。

## INV-004 — Bounded signed access

仅通过有界媒体 ID 请求发放 URL，最长 300 秒，返回 expires_at；不提供任意路径签名接口。
配置缺失、意外公开桶、未知 backend/bucket、权限未知、对象缺失或存储故障均失败关闭。
混合批次不泄露拒绝对象的路径/owner/关联；重试次数、批量大小和上游超时有界。

## INV-005 — Unified writes and compatible limits

新媒体均通过共享适配器写 Supabase；不再创建 local_dev 对象。先鉴权，再有界读取请求流，
验证白名单/实际字节上限，以服务端生成的对象 key、SHA-256 和实际大小保存元数据。
文件名仅作展示，不能决定存储路径或返回响应类型；禁止路径逃逸/覆盖别人的对象。

## INV-006 — Honest cross-system failure semantics

Storage 与 PostgreSQL 不宣称跨系统原子事务。只有对象上传成功且元数据提交成功才返回上传成功。
Storage 失败不写可发布媒体；DB 失败不能留下可读取/可发布的假成功记录。可能遗留的私有孤儿对象
通过有界盘点报告，不自动清理或删除共用对象。失败错误不含凭据、内部路径或上游原始正文。

## INV-007 — SPEC-034 publication identity remains stable

迁移保留 media ID、upload_session_id、uploader、字节 SHA、大小、position、listing_id 与媒体类型。
发布幂等回执和内容指纹不因存储 backend/path 改变；同一发布请求仍返回原结果。
不重建房源、不新增 Observation、不重发已有发布、不改变去重范围。

## INV-008 — Stable references, ephemeral presentation

新持久任务/推荐/浏览器缓存保存媒体 ID 和非敏感展示元数据，不把带 token 的 URL 作为长期身份。
展示时重新按当前权限请求 URL；过期后有界刷新，不进行无限 onError 循环。
恢复旧 owner 任务优先利用已有媒体 ID；旧推荐按其已绑定的 listing ID 从当前库补齐媒体引用。
旧 URL 仅能按受控兼容逻辑解析/忽略，不可任意 fetch、签名或用作授权依据。
保留推荐快照的历史排序、分数和业务事实，不借本项重新匹配。

## INV-009 — No unsigned alternate path

`/media/...`、`/storage/v1/object/public/...`、旧缓存 URL 和来源 URL 不得成为失败时的图片加载后门。
source_url 只保留为来源溯源链接，不作为私有媒体不可用时的自动加载地址。
公开静态目录挂载必须删除，而非仅在前端隐藏其链接。

## INV-010 — Acquisition review boundaries

采集 staging 对象仍由既有 worker 保存，审核复制到正式桶仍保持 draft；publish 仍是独立动作。
共享存储改动不改变采集解析、过滤、调度、自动审核或发布规则。原始 HTML 不通过媒体签名 API 提供。

## INV-011 — Safe and restartable legacy migration

迁移默认 dry-run；apply 需要明确目标、批次/媒体 ID 清单和已审核的清单摘要。仅处理数据库登记的
local_dev 媒体；验证根目录边界/符号链接、文件存在、大小和 SHA；目标复制后验证字节一致再条件更新。
并发改变的行跳过/冲突，不覆盖。可中断恢复；保留原文件与迁移 manifest，不自动删除旧或孤儿对象。
已有 Supabase 采集对象不复制、不改内容；NULL backend 的旧采集记录只在已知合法 bucket 下解释为 Supabase。

## INV-012 — Explicit configuration and migration ownership

运行中 bucket 通过明确配置工具检查/应用；默认只读，只允许本项列明的桶和属性，不创建新权限。
不直接改写 storage.objects 系统表。应用 schema 如确需变化只使用 Alembic，在计划范围内新增迁移。
本方案不新增 RLS policy；若发现必须改变 RLS/策略管理才能达到目标，依 ADR-0001 先提出 ADR 和 SPEC delta。

## INV-013 — Scoped and reversible delivery

仅第 2 项。保留第 1 项基线与提交；不改框架或历史 SPEC。检查仅针对隔离数据库/存储/合成媒体，
不复用业务桶作破坏性测试。回退优先保持桶私有；不能把恢复公开访问当作默认回退。
未获单独授权不执行真实迁移、运行中桶变更、发布、推送或合并。

# Scenarios

## SCN-001 — Owner upload through shared storage

永久用户上传受支持图片/视频，得到稳定媒体 ID；私有对象及正确元数据存在，本机无新增文件。
视频/HEIC 的 50 MiB 上限与正式桶一致；采集 AVIF 不退化。

## SCN-002 — Upload rejected before publication

缺少/无效登录、Guest、超限请求流、空文件、不支持的声明 MIME、恶意文件名均得到有界错误；
未授权时不调用存储/媒体分析，不产生可发布记录。

## SCN-003 — Owner isolation

A 的未发布上传仅 A 可预览；B、Guest、单独 acquisition 权限用户和猜测 media ID 均不可读。
未关联上传不授予管理员批量查看所有用户私人草稿的额外权限。

## SCN-004 — Current publication gates renter access

Guest/永久租客可看 published/active 媒体；draft/archived/unavailable 不签发。
同一房源改状态后，旧推荐、收藏或发布回执不能取得新 URL。

## SCN-005 — Reviewer and staging access

listing:review 可预览 staged 图像及关联房源的 draft/archived 媒体；普通租客/owner 无 staging 权限。
原始 HTML 及非媒体对象不可通过媒体 ID 接口签发。

## SCN-006 — No public bypass

实际隔离 Supabase 中，未签名 public 路径、anon/authenticated 的直接对象读取/列举/写入均失败；
FastAPI `/media` 不再返回本机文件。已授权短时 URL 正常读取；错误签名/过期 URL 失败。

## SCN-007 — Expiry, refresh and logout

打开页面超过链接寿命、重载或换设备后重新授权取得 URL；一次自动刷新失败后显示重试状态。
登出/换账户清空媒体 URL 内存；不会给新账户复用旧预览。已发链接的 300 秒窗口明确可测试。

## SCN-008 — Restored history is not an access grant

旧 owner 任务仍用 media ID 恢复；旧推荐按合法 listing ID 恢复当前媒体引用。无法解析的旧URL显示不可用。
快照排序/分数/事实不变，归档后的媒体不再续签。

## SCN-009 — No durable signed URL leakage

新 owner 任务、推荐快照、sessionStorage/localStorage 及日志检查不含签名 URL/token；
API 不返回服务密钥、SQL、文件系统路径或他人对象身份。来源链接不自动充当图片地址。

## SCN-010 — Storage and commit failures

模拟上传失败、DB 提交失败、签名失败、对象缺失、错误 host/bucket 和公开桶；失败不放宽权限，
文字房源仍可展示。DB 失败后的对象只作为私有孤儿盘点，不自动删除；已有对象不被错误覆盖。

## SCN-011 — Migration dry run and no data changes

dry-run 输出有界 manifest/摘要和计数；不上传、不改数据库、不改桶、不删除任何文件。
缺失/哈希不符/越界路径/符号链接/未知 backend 均明确阻断相关记录，不假定迁移成功。

## SCN-012 — Migration apply, resume and rollback evidence

在隔离环境用审核 manifest 执行复制及逐条条件更新，中断后可重跑；目标字节与源匹配。
原文件与所有媒体身份/业务关联保持不变；并发记录变更不被覆盖；可按 manifest 审计和恢复指针。

## SCN-013 — Existing acquisition and owner regressions

采集图片仍先 staging 再审核复制为 draft，显式发布后可读。SPEC-034 并发去重、幂等重放、
媒体归属顺序及失败回滚保持通过；存储迁移不改变其指纹和回执。

## SCN-014 — Runtime configuration is explicit

只改 config.toml 不会被报告为运行时已完成。检查工具能发现公开桶、大小/MIME 不一致和直连权限问题；
apply 只操作明确允许的隔离目标，运行中业务环境保持不变。配置回退不自动恢复 public=true。

## SCN-015 — Cross-surface browser acceptance

房东上传/刷新预览/发布，租客浏览/推荐图片和视频，管理员审核/草稿预览，过期刷新/登出/失败提示
均有可执行验收；手机尺寸无新增溢出。不以仅有源码字符串断言替代用户交互验收。

# Out of Scope

- 自动迁移现有业务文件、生产桶变更、已有文件删除、定期孤儿清理、历史房源合并。
- 新采集来源/worker、实体解析、匹配排序、支付预约或外部通信。
- 媒体编辑、视频转码、病毒扫描、OCR/水印/隐私内容审核、图片语义判断变化。
- 即时撤销已签发链接/已下载内容、独立 CDN、媒体流代理、分片断点续传、新 Storage 服务。
- 新客户端直连 Storage 的 RLS 权限策略、修改 Supabase 系统 schema、架构/框架升级。
- 推送、远程 PR/CI、合并、部署或开始第 3 项。
