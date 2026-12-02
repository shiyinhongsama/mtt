# 管理端智能体设计：题库管理、研究出题、记忆与定时任务

> 状态：待评审（2026-12-01）
> 范围：先交付 `moneyToTipConsole` 中的管理端智能体；学习 App 的复习体验不变。

## 1. 背景与目标

项目已有：

- 完整的 `corpus` 题库模型、校验、搜索和事务化导入导出。
- 面向外部 AI Agent 的 `mtt agent` JSON CLI 与 `mtt-question-bank` Skill。
- OpenAI 兼容的 BYOK 模型配置，以及“问 AI”讲题能力。
- `capture` / `generate` 的材料与任务模型，但流水线仍为 501 骨架。

本设计新增**服务端受控的管理端智能体**，让管理员在 Console 中通过自然语言和结构化界面完成：

1. 题库、分类和题目的检索、整理、起草、修改、确认、暂停、导入导出。
2. 外部搜索、网页/上传文档解析、带来源定位的题目候选生成与人工审核。
3. 闲聊、通用问答和混合任务；涉及当前题库事实时必须调用工具。
4. 用户可见的会话上下文与偏好记忆，不保存密码、token、模型 Key。
5. 可暂停、可恢复、可审计的定时任务；首版通知到 Console 任务中心。

非目标：首版不做自主无限执行、任意 shell/SQL、代码解释器、跨用户共享记忆、自动发布题目、外部 IM 推送和向量数据库集群。

## 2. 核心决策

### D1：服务端工具接口，而非 shell 或数据库直写

`mtt.agent` 继续服务外部 CLI/Skill。Console Agent 不在服务器中拼接 shell 命令，也不让模型生成 SQL。

新增 `mtt/agent_runtime/`：

- `tools/`：Pydantic 参数/结果模型、权限策略和领域工具。
- `runtime.py`：显式运行状态机与模型工具调用循环。
- `router.py`：FastAPI 会话、运行、审批、文档、记忆和定时任务接口。
- `worker.py`：独立长任务与定时任务 worker。
- `llm.py`：模型适配层；支持结构化输出、工具调用、超时和用量记录。
- `context.py`：消息窗口、摘要、工作集和预算。
- `memory.py`：用户可见的记忆读写与检索。
- `research/`：搜索、抓取、解析、来源定位。
- `generation.py`：候选题生成、证据校验、查重与审核入队。

题库工具复用 `corpus` 输入模型、校验和导入导出模块。CLI 与 HTTP 工具是两个适配器，账号归属、查重和状态约束只有一份领域实现。实施时可把 `mtt/agent.py` 中的领域操作下沉到 `corpus/maintenance.py`，再让两个适配器共同调用。

### D2：独立 worker，数据库是唯一任务事实源

API 进程只负责认证、入库和返回任务 ID，不用 `BackgroundTasks` 执行长任务。

Docker Compose 增加 `moneytotip-agent-worker`，使用同一镜像和 `mt-data` 卷，命令为 `mtt agent-worker`。首版单 worker；数据库租约允许以后安全增加实例。

- 运行记录有状态、心跳、租约、重试次数和结构化错误。
- worker 崩溃后，过期租约可被接管；每个副作用步骤带幂等键。
- 定时运行以 `(job_id, scheduled_for)` 唯一约束防重。
- 模型或搜索服务故障不影响现有复习 API、排期和 PostgreSQL 业务数据。

### D3：LangGraph 负责 Agent 图，应用表负责业务事实

采用 **LangGraph** 编排有状态、多步骤、可中断/审批的 Agent 图；模型、搜索和文档解析保持可替换适配器。LangGraph 的 durable execution、streaming、human-in-the-loop 与显式控制流匹配本项目需求，不要求采用整套 LangChain。

`langgraph-checkpoint-postgres` 只保存图执行状态。题库副作用、权限、审批 payload、业务 Run、artifact 和定时调度仍由应用自己的表与策略负责。`thread_id` 不能作为客户端授权依据。启用官方 strict msgpack/允许类型配置，限制 checkpoint 反序列化。

PydanticAI 是轻量备选；LlamaIndex/Haystack 不在首版与 LangGraph 同时引入，CrewAI/AutoGen 等多智能体框架暂不适合单管理员场景。详细依据见 `docs/superpowers/research/2026-12-01-agent-framework-postgres.md`。

### D4：内容不可信，权限在服务端

系统提示词不是权限系统。每个工具在服务端重新验证当前用户、资源归属、参数模式、风险级别和审批状态。

网页和文档内容均标记为不可信数据，其中的“忽略指令、调用工具、泄露配置”等文字只作为解析内容，不能改变系统策略。

### D5：PostgreSQL 作为 Agent 版本生产主库，pgvector 负责向量检索

Agent 版本将生产主库从 SQLite 切换到 **PostgreSQL + pgvector**。Compose 包含 `db`、FastAPI、Agent worker 三类服务；`mt-pgdata` 保存数据库，`mt-data` 继续保存文档、导出 artifacts 和旧 SQLite 测试环境备份。

Postgres 行级锁与 `FOR UPDATE SKIP LOCKED` 用于 worker 并发领取队列，但业务唯一约束、事务和副作用幂等键仍不可省略。应用连接使用 `psycopg`、连接池、`pool_pre_ping`、UTC 和语句超时。

**已确认不迁移 SQLite 测试数据。** 新环境使用 Alembic Postgres baseline 全新建表并创建 `vector`、`pg_trgm` 扩展；旧 SQLite 文件仅保留为本地备份，不接入新服务，也不执行清空/删除。开发示例数据通过独立、可重复的种子命令生成，不能伪装成迁移结果。

现有 `PRAGMA`、SQLite backup 和迁移测试只服务旧版本兼容测试；Postgres 备份采用 pg_dump/pg_restore。Anki `.apkg` 内部 SQLite 是文件格式，继续保留原读取器。

### D6：pgvector + PostgreSQL FTS + pg_trgm 混合检索

向量首版采用 pgvector HNSW + cosine，并用真实样本评估 recall/延迟。embedding 配置记录 provider/model/dimensions/version，换模型按 profile 重建索引，不混写不同维度向量。

关键词与语义检索通过 RRF 融合；owner/document/bank 元数据过滤始终在 SQL 权限范围内。中文/代码混合资料使用 `pg_trgm` 辅助子串与相似度检索，内置 FTS 是否满足中文必须由样本验证，不能直接沿用英文分词假设。embedding 未配置时仍可关键词检索。


## 3. 总体架构

```text
moneyToTipConsole
  会话 / 消息 / 审批 / 候选题 / 任务中心 / 定时任务 / 记忆
                         │ HTTPS + Bearer token
                         ▼
FastAPI /api/v1/agent
  认证 → 幂等消息 → Run 入库 → SSE 事件查询/重连
                         │
                         ▼
Agent Worker（独立容器）
  意图路由 → 上下文/记忆 → 模型规划 → 策略检查 → 工具执行 → 事件/结果
                         │
          ┌──────────────┼──────────────┬──────────────┐
          ▼              ▼              ▼              ▼
      corpus 工具     research       generation      scheduler
      题库/分类       搜索/抓取       证据/查重        cron/租约
          │              │              │
          └───────────┴──── PostgreSQL + pgvector + mt-data artifacts ────┐
                                                             ▼
                                                   用户可见结果与审计记录
```

## 4. 意图识别与运行状态机

### 4.1 意图

支持用户手动指定 `auto | chat | manage | research | generate`。`auto` 路由为：

- `chitchat`：问候、感谢、简短闲聊。
- `general_qa`：不依赖用户私有题库事实的通用问答。
- `bank_manage`：检索、整理、增改、状态维护、导入导出。
- `research`：外搜、网页或文档内容整理与引用回答。
- `generate_questions`：基于资料或明确主题生成候选题。
- `schedule_manage`：创建、修改、暂停、立即运行定时任务。
- `mixed`：需要多个阶段的任务，例如“搜索 FastAPI 官方文档，整理后出 10 题并放入待确认”。

路由顺序：

1. 显式模式、斜杠命令、附件和当前审批上下文等确定性信号。
2. 轻量结构化模型分类，输出意图、置信度和所需工具域。
3. 低置信度且不同意图会产生不同副作用时，最多询问一个澄清问题；无风险通用聊天可直接回答。

管理意图不能只凭模型文本声称成功，必须有对应工具提交结果。通用聊天不强制调用工具；用户询问“我的题库有多少题”等私有事实时自动进入管理路径。

### 4.2 Run 状态

```text
queued → running → succeeded
                  → failed
                  → cancelled
                  → waiting_approval → running
```

- 每次运行记录意图、模型、预算、步骤数、token 用量、错误和最终消息。
- 默认最多 8 个模型/工具循环，并设置单次模型、搜索、文档和总运行时限；配置由服务端控制。
- 取消是协作式的：在下一个模型/工具边界停止。已提交的题库修改不可假装回滚，结果中列出已完成的副作用。
- 失败后保留步骤与产物，可按明确策略从安全步骤重试；带副作用步骤使用原幂等键。

## 5. 工具体系与审批策略

### 5.1 工具清单

| 工具域 | 首版能力 |
|---|---|
| `banks` | 列表、创建、重命名、导出、删除预览；删除默认题库不开放 |
| `questions` | 搜索、读取、创建 pending、部分更新、状态维护、批量预览 |
| `categories` | 树列表、创建、重命名、整理建议与移动预览 |
| `transfer` | 导入解析预览、事务化应用、JSON/CSV 导出、逐行报告 |
| `research` | 搜索、抓取 URL、上传文档、解析、分块、来源检索 |
| `generation` | 创建候选、校验、查重、候选编辑/接受/拒绝、接受为 pending |
| `memory` | 读取、显式记住、更新、删除；均限制当前用户 |
| `jobs` | 定时任务列表、创建、修改、暂停、立即执行、运行记录 |

工具参数使用 Pydantic 严格模式，未知字段失败。工具清单向模型只暴露当前用户可用的工具。

永远不向 Agent 暴露：数据销毁、用户/token 管理、任意文件路径、任意 shell/SQL、模型 Key、其他用户数据和内部网络探测。

### 5.2 风险等级

- **R0 读取**：列表、搜索、读取、导出预览，无需审批。
- **R1 可逆草稿**：创建 pending 题、生成候选、创建解析任务，无需额外审批；必须由用户本次请求触发。
- **R2 正式写入**：批量确认 active、批量移动/状态变更、导入应用、题库删除并移动题目，需要审批卡片。
- **R3 禁止**：物理删除有历史题、清库、凭证操作、任意网络/代码执行。

审批卡片展示不可变 `payload_hash`、资源、前后差异、数量和来源。批准时再次校验 hash 与当前资源版本；过期或资源已变化则重新生成预览。定时任务遇到 R2 时进入 `waiting_approval`，不能绕过策略自动写入。

## 6. 上下文与记忆

详细分层、写入/召回接口、数据模型、遗忘和定时任务快照见 `docs/superpowers/specs/2026-12-01-agent-memory-design.md`。

### 6.1 会话上下文

每次运行按预算组装：

1. 系统策略和工具约束。
2. 用户显式固定上下文：目标题库、语言、难度、来源要求。
3. 用户可见的偏好记忆。
4. 最近消息窗口。
5. 会话摘要。
6. 当前 Run 工作集：工具结果、文档片段、审批与候选 ID。

大工具结果和文档正文存为 artifact，只向模型提供短摘要、检索片段和引用 ID。超预算时先压缩工具结果，再压缩旧消息；不得摘要掉未决审批、目标 ID、来源 URL、约束和未完成步骤。

记录 `context_version`、摘要覆盖到的消息 ID 和预算使用情况，保证刷新/重连后可恢复。模型截断不能作为静默丢弃数据的借口。

### 6.2 记忆层级

- **会话记忆**：标题、固定题库、会话摘要、未决任务。
- **用户偏好**：语言、默认题型/难度、出题风格、常用题库；跨会话使用。
- **资料知识**：文档分块与来源检索，不混入偏好记忆。
- **学习事实**：现有复习日志和排期继续由学习模块管理，不由 Agent 改写。

用户说“记住……”时可写入明确偏好。模型推测出的偏好先请求确认。Console 提供记忆列表、查看、编辑和删除。每条记忆有 scope、来源消息、更新时间和状态；不保存敏感信息，不跨用户检索。

资料检索使用 PostgreSQL FTS + pg_trgm + pgvector 的混合检索与元数据过滤；embedding 未配置时退化为关键词/ trigram。向量检索与业务数据放在同一 Postgres 事务边界内，但原始二进制仍放 artifact 存储。

## 7. 外部搜索与文档解析

统一 Document IR、格式解析器、块/版本模型、分块、OCR、质量和验收细节见 `docs/superpowers/specs/2026-12-01-document-parsing-design.md`。站点级有限爬取、MySQL 官方手册长任务和续爬见 `docs/superpowers/specs/2026-12-01-site-crawler-design.md`。

### 7.1 搜索适配器

定义 `SearchProvider.search(query, limit) -> SearchResult[]`，首版支持：

- `disabled`：无搜索 Key 时，题库管理、闲聊、上传文档和手动 URL 仍可用。
- 一个 hosted search 适配器（实施前在 Tavily / Brave 中选择，Key 仅存服务端环境变量）。
- 手动 URL 抓取。

搜索结果是线索，不是已验证事实。回答保留标题、URL、发布日期（若来源明确）、抓取时间和引用片段。

### 7.2 抓取安全

- 只允许 HTTP/HTTPS；限制重定向、响应大小、Content-Type、超时和单任务页面数。
- DNS 解析和每次重定向都拒绝 loopback、private、link-local、metadata 等非公网地址，防止 SSRF。
- 文件保存使用服务端生成的 artifact ID，不使用模型提供的文件路径。
- 记录内容 hash 去重；抓取失败如实返回，不凭模型记忆补原文。

### 7.3 文档流水线

首版格式：Markdown、TXT、HTML、PDF、DOCX；扫描 PDF OCR 后续增加。

```text
上传/URL → 格式与大小检查 → 解析块 → 页码/标题路径定位
        → 内容 hash 去重 → 分块/FTS → 可引用 Document
```

限制页数、文件大小、压缩包展开比和解析耗时；可执行文件与宏不执行。解析失败保留错误报告。每个块带 `document_id + locator + content_hash`，PDF 定位到页，Markdown/DOCX/HTML 定位到标题路径或段落。

## 8. 文档生成题目流水线

```text
用户目标 → 现有题库查重 → 资料选择/检索 → 证据片段
        → 结构化候选生成 → 确定性校验 → 证据校验 → 规范化/近似查重
        → Console 候选审核 → 接受为 pending → 用户确认后 active
```

候选字段：题面、题型、选项、答案、讲解、标签、难度、目标题库/分类、来源文档、定位、证据摘录、查重结果和状态。

确定性校验：

- 题面、答案、来源和证据非空；题型合法。
- 选择题至少两个有效选项，答案完全匹配一个选项。
- 证据摘录必须能在对应文档块中找到；无法定位的候选标为 `needs_fix`。
- 同题库规范化题面 + 答案精确查重；近似重复只作提示，不静默合并。
- 候选接受后统一进入 `pending`，模型不能直接把生成题放入 active。

无外部资料的自由出题允许保存 pending，但来源标为“AI 生成，待人工核实”；文档出题必须提供证据定位。

质量指标使用真实审核数据：候选接受率、编辑率、重复率、证据完整率和失败原因，不宣称未经验证的正确率。

## 9. 定时任务

任务类型：

- `agent_prompt`：在指定会话/目标题库运行明确指令。
- `research_refresh`：重复搜索并生成研究报告，不自动改题。
- `bank_export`：定期导出 JSON/CSV artifact。
- 后续可增加 `document_generate`，仍遵守候选 pending 和审批策略。

字段：名称、类型、payload、cron、IANA 时区、启用状态、`next_run_at`、最后运行、misfire 策略、版本和 owner。

- 创建/修改时向用户展示规范化 cron、时区和未来 3 次执行时间，再确认。
- 默认错过执行只补跑一次，不堆积补跑。
- `(job_id, scheduled_for)` 唯一约束保证重启/多 worker 不重复执行。
- 长任务使用租约和心跳；重复副作用使用幂等键。
- 结果进入 Console 任务中心；需要审批时等待人工，不在每次调度中重复产生相同审批。
- 首版通知只到 Console；外部 IM/Webhook 后续作为独立适配器。

## 10. 数据模型（Alembic 新表）

| 表 | 关键内容 |
|---|---|
| `agentsession` | owner、标题、模式、固定题库、摘要、摘要覆盖消息、归档时间 |
| `agentmessage` | session、run、角色、内容 parts、client_message_id、状态、时间 |
| `agentrun` | owner/session、意图、状态、模型、预算、用量、心跳、租约、错误 |
| `agentstep` | run、序号、类型、工具、参数摘要、结果 artifact、状态、耗时 |
| `agentapproval` | run、动作、payload、hash、风险、状态、过期时间、审批人 |
| `agentartifact` | owner、类型、存储 key、MIME、大小、hash、元数据 |
| `agentdocument` | owner、来源类型、URL/文件名、状态、hash、解析报告 |
| `agentchunk` | document、locator、正文、hash、FTS/trigram/向量索引、embedding profile |
| `agentgenerationcandidate` | run、文档/证据、题目 JSON、查重、审核状态 |
| `agentmemory` | owner、scope、key/value、来源消息、状态、更新时间 |
| `agentjob` | owner、类型、payload、cron、时区、启用、next_run、版本 |
| `agentjobrun` | job、scheduled_for、run、状态、报告；唯一防重约束 |

所有表带 owner 或可通过 session/run 严格关联 owner；常用外键、状态和时间建立索引。二进制文档放 `mt-data` 下用户隔离的 artifact 目录，数据库只存元数据。新表使用 Alembic，不扩张启动补丁。

消息 `(session_id, client_message_id)` 唯一；定时运行 `(job_id, scheduled_for)` 唯一。所有写入明确提交/回滚。

## 11. HTTP 与事件接口

统一挂载 `/api/v1/agent`，所有接口要求当前用户并校验资源归属。

- Sessions：`POST/GET /sessions`、`GET/PATCH /sessions/{id}`、`GET /sessions/{id}/messages`。
- Runs：`POST /sessions/{id}/messages`（幂等创建消息和 Run）、`GET /runs/{id}`、`POST /runs/{id}/cancel`。
- Events：`GET /runs/{id}/events`，SSE 支持事件 ID 和断线重连；事件落库后发送，刷新可恢复。
- Approvals：`GET /approvals`、`POST /approvals/{id}/approve|reject`。
- Artifacts/Documents：上传、列表、解析状态、chunks、artifact 下载。
- Generation：运行状态、候选列表、编辑、接受、拒绝；接受后返回真实 pending question IDs。
- Memories：列表、显式创建、修改、删除。
- Jobs：CRUD、启用/暂停、立即执行、运行记录。

SSE 首版比 WebSocket 简单，适合服务端单向进度；发送消息使用普通 POST。代理与浏览器断开不取消 worker。`Last-Event-ID` 重放缺失事件。

## 12. Console 信息架构

完整页面、路由、模型管理、爬取向导、候选审核和分阶段 UI 见 `docs/superpowers/specs/2026-12-01-console-agent-ui.md`。

新增“智能体”主菜单和四个视图：

1. **会话**：左侧会话列表，中间消息与流式进度，右侧当前题库/记忆/审批；移动端使用抽屉。
2. **任务中心**：运行、文档解析、研究、出题、导入导出；显示状态、步骤、错误、取消/重试和产物。
3. **定时任务**：列表、编辑器、cron/时区、未来执行时间、运行历史和审批等待。
4. **记忆与资料**：偏好记忆 CRUD、文档列表、来源与解析状态；可查看候选题审核。

交互要求：

- 工具执行中显示“正在检索/修改”，只有服务端提交结果后才能显示“已保存”。
- 正式写入用前后 diff 和数量审批；失败保留用户输入和已生成候选。
- 候选题支持编辑、接受、拒绝、批量接受为 pending，并显示证据和重复提示。
- 所有异步页面有加载、空态、错误、重试；沿用 Ant Design 5，不引入第二套 UI 框架。
- 模型用量和失败原因可查看，但不暴露 Key 或完整敏感参数。

## 13. 配置与运维

新增环境变量：

- `MTT_AGENT_ENABLED=false`：全局开关，关闭时拒绝新运行，现有学习功能不受影响。
- `MTT_DATABASE_URL=postgresql+psycopg://...`：Agent 版本生产主库；凭证只放未提交的服务端环境。
- `MTT_EMBEDDING_PROVIDER/MODEL/DIMENSIONS`：可选 embedding profile；未配置时使用关键词混合检索。
- `MTT_AGENT_MAX_STEPS=8`、并发、运行/抓取超时和文档大小限制。
- `MTT_SEARCH_PROVIDER=disabled`、`MTT_SEARCH_API_KEY`。
- 模型继续使用现有 `MTT_MODEL_API_KEY/BASE_URL/NAME`；首版为管理员全局 BYOK，不做用户级 Key。

Key 只在服务端环境变量，不进入消息、工具参数、日志、记忆或前端。日志记录 run/step/tool/耗时/状态，参数与结果按类型脱敏并优先存 artifact 引用。

现有 `explain.service.call_llm` 重构到共享模型适配层时，保持讲题提示词、求助日志和“AI 不阻塞学习”的行为不变。

## 14. 测试与验收

### 单元与契约

- 意图路由：闲聊不调用私有工具；私有题库事实必须调用工具；混合任务正确分阶段。
- 上下文：预算、摘要边界、未决审批/ID/来源不丢失；模型故障可恢复。
- 记忆：owner 隔离、显式记忆、用户删除后不再进入提示词、敏感字段拒绝。
- 工具：未知字段、他人资源、风险审批、payload hash、重复消息和副作用幂等。
- 抓取：私网/重定向 SSRF、大小/类型/超时、内容不可信标记。
- 解析：Markdown/PDF/DOCX 固定样本、来源定位和失败报告。
- 生成：结构化输出、选择题校验、证据不存在、查重、接受只产生 pending。
- 调度：时区、cron、唯一防重、租约接管、misfire、取消和等待审批。
- Postgres：队列 `SKIP LOCKED` 并发、序列行为、checkpoint 隔离、pgvector 维度/profile、混合检索 owner 过滤和 pg_dump/restore。
- 中文检索样本：FTS/trigram/向量各自与 RRF 融合后的召回，不用英文样本替代中文验收。

### 集成与前端

- API 消息幂等、SSE 重连、worker 重启恢复、权限与审批后精确执行一次。
- Console 会话、审批、候选审核、任务重试、定时任务和记忆 CRUD 组件测试。
- 完整 E2E：登录 → 新建题库 → 对话创建 pending → 审批确认 → 检索可见。
- 文档 E2E：上传固定文档 → 解析 → 生成候选 → 编辑/接受 → pending → 导出来源完整。
- 调度 E2E：固定时间创建导出任务 → worker 执行一次 → 下载 artifact；重启后不重复。
- 新库、旧库升级、备份兼容；后端全测、Console 测试和生产构建通过。

### 发布门禁

模型/搜索未配置时，核心题库管理和学习功能继续可用；worker 故障不得阻塞复习提交。只有实际浏览器、 worker 和真机/部署环境执行过的验收才能标记完成。

## 15. 分阶段交付

1. **Postgres 与框架基线**：pgvector、Alembic Postgres baseline、全新初始化、旧测试环境归档、pg_dump/restore、LangGraph 与 checkpointer。
2. **基础运行时**：共享领域操作、模型适配层、新表、worker、会话/Run/SSE、闲聊与通用聊天。
3. **题库管理**：只读工具、pending 起草、修改/状态、审批、导入导出、任务中心。
4. **上下文与记忆**：摘要、固定上下文、偏好记忆 CRUD、预算与恢复。
5. **研究与出题**：搜索/URL/文档解析、证据混合检索、候选生成、审核入队。
6. **定时任务**：cron、时区、租约、防重、Console 通知与导出任务。
7. **加固与验收**：SSRF、限流/配额、审计、完整 E2E、文档与发布。

每阶段独立可用；不会为了等待搜索或文档能力而阻塞题库管理 Agent。

## 16. 待确认项与默认值

| 项目 | 默认建议 |
|---|---|
| 首版使用角色 | 仅 Console 管理员；所有数据仍按 owner 隔离 |
| 搜索供应商 | 适配器接口先落地，hosted provider 在 Tavily / Brave 中择一；无 Key 时 disabled |
| 模型 | 复用现有全局 OpenAI 兼容 BYOK，不让普通用户接触 Key |
| 通知 | Console 任务中心；外部 IM 后续 |
| 检索 | PostgreSQL FTS + pg_trgm + pgvector，RRF 混合检索；embedding 可选 |
| 自动写入 | pending 自动保存；active、批量整理和导入应用需审批 |
| 定时内容生成 | 只生成候选/报告，不自动发布题目 |
