# 历史材料恢复

历史开发计划、review、完成报告、测试报告、旧执行状态/任务清单和过时运行记录已移出当前源码树。领域合同、现行运行文档、自动化测试与必要框架输入继续保留。

归档前的完整版本是 [`cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae`](https://github.com/SuperSGAgent/Super-SG/tree/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae)。指向被移走报告的现行链接固定到该版本，不指向不确定的未来 main。

按原路径读取，不覆盖当前工作区：

```sh
 git show cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae:specs/094-multi-agent-stress/EVIDENCE.md
```

本机还保留逐文件 SHA-256 和原始字节归档：`~/.local/share/super-sg-deploy-cleanup-20261101/historical-documents/`，清单为同目录 `tracked-document-archive.json`。原始私有数据和验收记录不公开、不删除。

归档不是重新评分或撤销失败记录，不自动执行历史任务，也不恢复旧配置、数据库或模型授权。
