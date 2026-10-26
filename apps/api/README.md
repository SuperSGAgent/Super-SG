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

```bash
uv sync --locked
uv run ruff check .
uv run pytest
```

完整PostgreSQL／Storage测试必须配置隔离测试数据库和测试Storage，不能指向当前用户数据。
CI的具体环境及完整范围见[工作流](../../.github/workflows/ci.yml)。
