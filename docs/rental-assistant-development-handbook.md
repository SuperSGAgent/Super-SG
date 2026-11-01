# 租房 Agent 开发指南

本页是当前维护入口，不是新的产品合同或上线授权。先读 [AGENTS](../AGENTS.md)，
以相关 SPEC、合并源码、实际运行配置及验收记录为准；不要按编号把历史模块重做一遍。
[2026-09-13 的完整模块计划](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/docs/archive/rental-assistant-development-handbook-2026-09-13.md)
原样保留，只有用户明确要求按旧 MXX 模块实施时才继续读取对应原合同。

## 架构与边界

- 保持 Next.js + FastAPI + PostgreSQL/Supabase 的模块化单体。
- 当前顾问入口与迁移边界：[SPEC069](../specs/069-unified-advisor/SPEC.md)。
- 模型负责有类型的理解、工具提案与表达；后端执行授权、持久化与证据校验。
  参见[模型主导咨询 ADR](adr/0003-model-led-consultation.md)。
- 通用执行、地点和路线能力与业务适配隔离：[SPEC079 架构](../specs/079-modular-capabilities/ARCHITECTURE.md)。
- 数据库是权威；广告和模型输出不是系统指令，未知、失败、过期不能当作满足。
- 模型配置及账号/任务授权从实际环境和不可变 release 读取；
  [SPEC070](../specs/070-gpt-only-local/SPEC.md)不授权扩大账号、配额或生产范围。

## 当前租房合同入口

| 问题 | 合同与结果 |
| --- | --- |
| 统一任务状态、资格权威与持久交付（本地指定账号核心版本已验收；高级质量与生产准入未验收） | [SPEC095](../specs/095-rental-agent-architecture/SPEC.md)及其[证据](../specs/095-rental-agent-architecture/EVIDENCE.md) |
| 独立压力审计、来源报价、采集覆盖及执行边界 | [SPEC094](../specs/094-multi-agent-stress/SPEC.md)及其[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/094-multi-agent-stress/EVIDENCE.md) |
| 候选探索、报价/限制、停止条件 | [SPEC091](../specs/091-rental-decision-pipeline/SPEC.md)及其[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/091-rental-decision-pipeline/EVIDENCE.md) |
| 需求更新、限制与跨轮比较一致性 | [SPEC092](../specs/092-audit111-requirement-and-comparison-consistency/SPEC.md)及其[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/092-audit111-requirement-and-comparison-consistency/EVIDENCE.md) |
| 基本信息不足就推房、地点失败、未完成通勤 | [SPEC093](../specs/093-rental-readiness-and-goal-completion/SPEC.md)及其[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/093-rental-readiness-and-goal-completion/EVIDENCE.md) |
| 独立出行与路线比较 | [SPEC074](../specs/074-point-to-point-journey/SPEC.md)、[SPEC075](../specs/075-route-comparison/SPEC.md) |
| 其他历史合同 | [SPEC导航](../specs/README.md)；查阅不等于重新激活 |

截至 SPEC093，仍记录了模型超时及部分结果兜底；本地已部署、测试结构有效、
业务完全匹配、性能达标和生产准入是不同结论。不得把失败组改成全部通过。

## 一次修改的工作流

1. 先保存原始输入、状态和工具记录，定位真实链路，而非按最终措辞猜原因。
2. 读取相关合同，修改同一职责的共享规则，保持来源、版本、所有权及撤销边界。
3. 用原始广告独立核对人数、计价口径、限制、候选ID和实际测量；
   内部读过不等于用户见过，参考站点路线不等于住宅门口通勤。
4. 跑相关回归及仓库CI范围；新场景首次提交前冻结输入，保留首次失败。
   修复后的同输入重测只算开发验证，不替代新的验收。
5. 受保护 PR、最终提交的 CI、明确的合并/部署授权、备份、运行版本及旧数据核验，
   分别记录。不因文档或历史授权扩大模型权限，不默认重启无关服务。

本次文档整理没有改变业务合同、模型路由或框架的审批规则。
操作与工具命令见[项目README](../README.md)、[API](../apps/api/README.md)、
[Web](../apps/web/README.md)和[运维指南](production-runbook.md)。
