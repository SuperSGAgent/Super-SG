# Super SG API

FastAPI + Python3.13，PostgreSQL是业务状态权威。
项目准备及通用启动命令见[项目README](../../README.md)，
当前架构与合同见[租房开发指南](../../docs/rental-assistant-development-handbook.md)。

## API入口

- `GET /health`、`GET /ready`：存活及就绪；不能替代业务验收。
- `POST /api/v1/rental-chat`：租房任务对话入口。
- `GET/POST /api/v1/user-tasks`：当前用户的任务；具体操作需对应授权。
- `POST /api/v1/listings/intake`、`/screen`、`/search`：房源数据与搜索接口。
- `POST /api/v1/speech/transcriptions`：仅在独立语音配置、模型策略及凭据均满足时可用。

完整接口以路由源码和目标服务 `/openapi.json` 为准。
不要把存在某个路由等同于对匿名用户开放，或等同于当前提供商已获授权。

## 模型与凭据

- 活跃策略以服务实际启动环境、模型配置和不可变release为准；
  早期“任意provider默认fallback”说明不是当前本地配置。
- `LLM_MODEL_POLICY=gpt_only` 会限制模型；文字模型通过不证明语音或图片分析可用。
- 本地个人模型授权可能为 `task_allowlist` 或 `owner_account`；以当前明确授权为准，
  不因文档示例扩大账号、任务、环境或生产范围。
- 只保存后端凭据引用/私有配置，不向浏览器、Git或报告输出令牌。
- 参考[模型release合同](../../specs/018-model-agent-release/spec.md)和
  [GPT-only本地合同](../../specs/070-gpt-only-local/SPEC.md)。

## 验证

### 隔离开发／测试累计调用额度

以下累计配额支持显式环境值 `null`，表示不设累计上限；缺省值不变，
`0` 仍表示禁止调用，不使用超大整数代替无限：

```dotenv
ROUTE_TASK_CALL_BUDGET=null
ROUTE_DAY_CALL_BUDGET=null
ROUTE_MONTH_CALL_BUDGET=null
ENRICHMENT_DAY_CALL_BUDGET=null
ENRICHMENT_MONTH_CALL_BUDGET=null
```

只在明确隔离的开发／测试进程中配置上述覆盖，不修改生产环境。
缺省路由任务／日／月额度仍为20／100／1000，公开地址检索日／月额度为100／1000。
关闭累计配额不停止真实调用计数，不扩大提供商或模型授权，也不取消每轮调用、
令牌、截止时间、并发、熔断及提供商自身限流。健康接口以 JSON `null` 表示无限额度。

```bash
uv sync --locked
uv run ruff check .
uv run pytest
```

完整PostgreSQL／Storage测试必须配置隔离测试数据库和测试Storage，不能指向当前用户数据。
CI的具体环境及完整范围见[工作流](../../.github/workflows/ci.yml)。
