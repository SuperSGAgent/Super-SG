# 文档索引

日常开发从此页进入。历史设计、验收记录和当前操作指南分开；
文件日期或“测试通过”字样不代表当前运行配置、授权范围或生产资格。

## 当前入口

- [项目README](../README.md)：技术栈、环境准备、通用启动示例。
- [开发规则](../AGENTS.md)：项目边界与工程约束。
- [租房Agent开发指南](rental-assistant-development-handbook.md)：架构、当前合同与验证流程。
- [SPEC导航](../specs/README.md)：按主题查合同和对应证据。
- [API说明](../apps/api/README.md)、[Web说明](../apps/web/README.md)。

## 操作与授权

- 当前保留的本地入口为 Web3300／API8300；实际进程、环境及数据库仍须现场核对。
  本机入口记录是 `~/projects/SUPER-SG-CURRENT.md`，不是仓库内的配置或凭据。
- [运维指南](production-runbook.md)：部署、备份、回滚及上线门禁；不是已获生产准入的证明。
- [媒体存储访问](runbooks/media-storage-access.md)：权限与对象完整性。
- [个人本地模型比较](runbooks/personal-chatgpt-model-comparison.md)：SPEC059 的可选受限流程；
  任务或账号范围以当前明确授权和 [SPEC070](../specs/070-gpt-only-local/SPEC.md)为准，不能照旧例扩权。

## 架构依据

- [迁移所有权 ADR](adr/0001-application-schema-migration-ownership.md)。
- [早期控制面 ADR](adr/0002-rental-assistant-control-plane-and-model-boundary.md)：历史设计脉络。
- [模型主导咨询 ADR](adr/0003-model-led-consultation.md)：当前咨询架构入口。
- [通用能力/业务适配架构](../specs/079-modular-capabilities/ARCHITECTURE.md)。

## 开发框架与历史

- [开发框架指南](ai-development-framework.md)：以 `.ai/config.yaml`、
  `.ai/framework-freeze.json` 和对应运行源码为准。
  框架的 BUILD/REVIEW 提供商与 Super 面向用户的模型策略是两套不同配置。
- [历史文档归档](archive/README.md)：旧行动计划、模块计划、早期端口验收及版本证据。
- [SPEC001框架复盘](retrospectives/SPEC-001-framework-retrospective.md)：历史材料。

文档归档不删除历史合同、失败证据、存储对象或数据库；不执行 Git/容器清理。
