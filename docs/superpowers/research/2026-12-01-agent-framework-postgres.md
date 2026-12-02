# Agent 编排框架与 PostgreSQL/pgvector 选型记录

> 日期：2026-12-01
> 方法：优先查阅官方文档和官方仓库；结论用于 Console Agent 设计，不代表已完成实施或性能验收。

## 结论

推荐 **LangGraph + FastAPI + SQLModel/SQLAlchemy + Alembic + PostgreSQL + pgvector**。

- LangGraph 只负责 Agent 图的状态和控制流。
- 业务 Run、审批、任务、题库和定时调度仍由应用自己的表与权限策略负责。
- PostgreSQL 成为 Agent 版本的生产主库；pgvector 是向量检索扩展，不替代业务表、全文检索或备份。
- 首版不同时引入 LlamaIndex、Haystack、CrewAI 等多个编排/RAG框架。
- 保留旧 SQLite 版本的兼容测试与 Anki 文件读取；当前部署不迁移 SQLite 测试数据，Agent 新功能以 PostgreSQL 为生产基线。

## 框架对比

| 选项 | 官方能力与本项目匹配 | 代价 | 决策 |
|---|---|---|---|
| 完全自研状态机 | 依赖少、控制最强；适合简单工具循环 | 持久化、中断恢复、流式事件和图分支都要持续自建 | 可作为 PydanticAI 替代路线，不再是首选 |
| **LangGraph** | 官方定位包含 durable execution、streaming、human-in-the-loop，并强调显式状态与控制流；可只使用 LangGraph 而不采用整套 LangChain | 引入图状态、checkpoint 和框架概念；需约束与业务表的边界 | **首选** |
| PydanticAI | Pydantic 团队提供类型化依赖、结构化结果、工具审批，并有多种 durable execution 集成 | durable execution 还要选择 Temporal/DBOS 等后端；与自研 worker 集成需额外验证 | 强备选，适合更重类型化依赖注入的小型 Agent |
| LlamaIndex Workflows | 文档/RAG生态丰富，工作流可用于检索和生成 | 与 LangGraph 同时引入会重叠编排、状态和文档抽象 | 不首版引入；若未来 RAG 成为核心再单独评估 |
| Haystack | 组件/pipeline 与 Agent 生态适合可组合 RAG | 与现有领域运行时另起一套 pipeline，运维和测试面增加 | 不作为首版主框架 |
| CrewAI/AutoGen 等多智能体框架 | 多角色协作 | 当前单管理员工具 Agent 不需要多角色协商，增加不确定性和成本 | 首版排除 |

### 为什么 LangGraph 匹配

本项目的核心不是一次性问答，而是“检索 → 工具 → 审批 → 恢复 → 文档生成 → 定时执行”。LangGraph 的显式控制流与中断/恢复适合该形状。官方文档也说明 LangGraph 不强制特定 prompt 或 Agent 架构，并可独立使用。

边界必须写死：

- LangGraph `thread_id` 映射到应用 `agentrun`/`agentsession`，但不暴露给客户端作为授权依据。
- `langgraph-checkpoint-postgres` 保存图状态；应用表保存权限、审批 payload、题库副作用、artifact 和调度事实。
- checkpointer 首次 `.setup()`、连接参数和版本升级纳入部署检查。
- 按官方安全说明启用 `LANGGRAPH_STRICT_MSGPACK=true` 或显式 `allowed_msgpack_modules`，限制反序列化类型。
- 图节点保持小且可测；节点只调用应用工具，不在节点内另写 SQL 绕过权限。

## PostgreSQL 匹配点

官方 `SELECT` 文档说明 `FOR UPDATE ... SKIP LOCKED` 适合多个消费者访问 queue-like table，可用于应用 worker 领取 Run/JobRun。相较 SQLite，单个 Postgres 主库更适合 API 与独立 worker 并发访问、行级锁、任务租约和向量索引。

仍需保留应用唯一约束、事务和幂等键；`SKIP LOCKED` 只解决并发领取，不会自动让副作用幂等。

## pgvector 匹配点

pgvector 官方 README：

- 支持 HNSW 与 IVFFlat；HNSW 无训练步骤，可在空表创建，通常有更好的 speed-recall tradeoff，但构建更慢、内存更多。
- 支持与 PostgreSQL full-text search 组合 hybrid search，并用 RRF 或 cross-encoder 融合。
- 支持 Python/Postgres 客户端；向量存储和查询可跨语言。
- 不同维度向量可存于无固定维度 `vector` 列，但索引需要相同维度，并可用表达式/部分索引区分模型。

首版策略：

1. 默认 HNSW + cosine，先用真实查询评估 recall 和延迟，不凭空承诺性能。
2. embedding 配置记录 `provider/model/dimensions/version`；换模型不原地混写，按 profile 重建索引。
3. owner/document/bank 元数据过滤与权限在 SQL 中执行；关注近似索引先扫描后过滤造成的召回损失，必要时使用官方 iterative scans 等策略。
4. 混合检索使用 PostgreSQL FTS + 向量，再用 RRF；后续可增加 cross-encoder。
5. 中文/代码混合资料增加 `pg_trgm` 辅助子串与相似度检索。内置 FTS 配置需用真实中文样本评估，不能默认英文分词适合中文。
6. embedding 服务未配置时保留关键词/ trigram 检索，题库管理 Agent 不因此不可用。

## 切换到 Postgres 前必须处理的本仓库事实

当前代码不是纯 SQLModel 可无缝切换：

- `mtt/db.py::_migrate` 使用 `PRAGMA table_info`；应保留为 SQLite legacy 分支，新功能走 Alembic。
- `mtt/data/service.py` 使用 SQLite online backup API，备份文件名和启动检查都假定 `.db`。
- `tests/conftest.py` 默认临时 SQLite，迁移测试直接使用 `sqlite3`、`sqlite_master` 和 PRAGMA 语义。
- `schedule` 有 SQLite autoincrement 表参数；需要验证 Postgres 序列、显式 ID 插入和后续自增行为。
- `mtt/anki/service.py` 读取 `.apkg` 内部 SQLite，这是 Anki 文件格式，**不随主库迁移**。

因此需要独立备份适配器、Postgres 集成测试和全新 Postgres baseline，不可只修改 `MTT_DATABASE_URL` 后继续依赖 SQLite 专用备份与启动逻辑。

## 当前部署的切换方案（已确认不迁测试数据）

1. 保留旧 SQLite 文件作为本地备份，不接入新服务，不执行清空或删除。
2. Postgres 使用 Alembic baseline 全新建 schema，并创建 `vector`、`pg_trgm` 扩展。
3. API/worker 指向新 Postgres；启动验收确认连接、扩展、迁移版本和健康检查。
4. 如需示例题，使用独立、可重复的 seed 命令生成，并明确标记为开发数据。
5. Postgres 备份采用 `pg_dump` custom format 与 `pg_restore` 演练；artifact 目录继续独立备份。
6. CI 使用 Postgres + pgvector 跑完整集成测试；SQLite 只保留旧版本兼容测试和必要的纯领域测试。

## 部署建议

Compose 从单应用容器升级为：

- `db`：固定 major 的 Postgres + pgvector 镜像，独立 `mt-pgdata` volume 和健康检查。
- `moneytotip`：FastAPI/Console/App。
- `moneytotip-agent-worker`：Agent 与定时任务。
- `mt-data`：继续保存上传文档、导出 artifacts 和旧环境 SQLite 备份。

数据库凭证来自未提交的环境变量；使用连接池、`pool_pre_ping`、UTC、语句超时和迁移健康门禁。生产外部数据库按网络要求启用 TLS。

## 官方来源

1. LangGraph 官方概览（durable execution、streaming、human-in-the-loop、显式控制）：https://docs.langchain.com/oss/python/langgraph/overview
2. LangGraph Postgres checkpointer 官方仓库（用途、setup、psycopg、strict msgpack 安全说明）：https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres
3. PydanticAI 官方文档（类型化 Agent、工具审批与 durable execution 集成）：https://ai.pydantic.dev/
4. LlamaIndex Workflows 官方文档：https://docs.llamaindex.org/en/stable/module_guides/workflow/
5. Haystack Agents 官方文档：https://docs.haystack.deepset.ai/docs/agents
6. pgvector 官方 README（HNSW/IVFFlat、hybrid search、语言绑定、维度与索引）：https://github.com/pgvector/pgvector
7. PostgreSQL `SELECT` 官方文档（`FOR UPDATE` / `SKIP LOCKED` 与 queue-like table）：https://www.postgresql.org/docs/current/sql-select.html
8. PostgreSQL Full Text Search 官方文档：https://www.postgresql.org/docs/current/textsearch.html
9. PostgreSQL `pg_trgm` 官方文档：https://www.postgresql.org/docs/current/pgtrgm.html
