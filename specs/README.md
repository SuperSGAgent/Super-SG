# SPEC导航

SPEC是版本化合同，不是待办列表。历史报告已移出当前树，旧合同保留原路径，
避免破坏迁移、测试、框架状态和审计引用。编号较大也不等于整体验收通过。

## 当前维护优先入口

- [SPEC095 租房 Agent 统一状态与资格架构](095-rental-agent-architecture/SPEC.md)
  ／[本地核心已交付；高级质量及生产准入未通过](095-rental-agent-architecture/EVIDENCE.md)。
- [SPEC094 多 Agent 压力审计与任务完成加固](094-multi-agent-stress/SPEC.md)
  ／[证据与未通过项](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/094-multi-agent-stress/EVIDENCE.md)。
- [SPEC093 推荐准入与任务完成](093-rental-readiness-and-goal-completion/SPEC.md)
  ／[证据及未通过项](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/093-rental-readiness-and-goal-completion/EVIDENCE.md)。
- [SPEC092 需求与比较一致性](092-audit111-requirement-and-comparison-consistency/SPEC.md)
  ／[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/092-audit111-requirement-and-comparison-consistency/EVIDENCE.md)。
- [SPEC091 租房决策管线](091-rental-decision-pipeline/SPEC.md)
  ／[证据](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/091-rental-decision-pipeline/EVIDENCE.md)。
- [SPEC089 地点与需求探索](089-location-and-demand-exploration/SPEC.md)。
- [SPEC080 延迟管线](080-latency-pipeline/SPEC.md)
  ／[测量](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/080-latency-pipeline/MEASUREMENTS.md)。

## 共享架构与证据合同

- [SPEC069 统一顾问](069-unified-advisor/SPEC.md)。
- [SPEC070 GPT-only本地授权](070-gpt-only-local/SPEC.md)。
- [SPEC079 模块化能力](079-modular-capabilities/ARCHITECTURE.md)。
- [SPEC074 独立出行](074-point-to-point-journey/SPEC.md)、[SPEC075 多路线比较](075-route-comparison/SPEC.md)。
- [SPEC018 模型release](018-model-agent-release/spec.md)。
- [SPEC022 地址与设施证据](022-address-amenity-enrichment/spec.md)、
  [SPEC023 路线证据](023-public-transit-route-cache/spec.md)。

其他目录按编号和主题检索；按需读对应 `spec.md`/`SPEC.md` 及其完成、review或证据文件，
不要自动把历史计划当成当前任务，也不要把仍有失败的 evidence 当成生产资格。
回到[文档索引](../docs/README.md)。
