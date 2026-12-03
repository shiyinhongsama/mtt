# Console Agent v2 开发计划（当前主计划）

> 版本：v2 · 2026-12-02
> 状态：设计基线完成，待实施
> 取代：`2026-12-01-console-agent.md` 的增量任务编排；旧文件仅保留为过程记录。

## 1. 已确认决策

- **Agent 编排**：LangGraph；Postgres checkpointer 只保存图状态，不替代业务 Run、审批、题库和调度表。
- **主库**：PostgreSQL + pgvector，全新建库；**不迁移 SQLite 测试数据，也不清空或删除旧 SQLite 文件**。
- **检索**：PostgreSQL FTS + pg_trgm + pgvector HNSW，RRF 融合；embedding 未配置时关键词检索仍可用。
- **工具权限**：服务端校验 owner 和参数；pending 草稿可保存，active、批量整理和导入应用需要审批。
- **任务运行**：独立 worker、数据库队列、租约/心跳、幂等副作用、SSE 断线恢复。
- **文档**：Document IR + 不可变 DocumentVersion + Block/Chunk locator；扫描件走可选 OCR 适配器。
- **爬虫**：Scrapy 独立 worker、有限 host/path/预算、robots/AutoThrottle、暂停续爬；Playwright 仅静态正文不足时使用。
- **记忆**：工作/会话/偏好/资料/程序/学习事实分层；长期偏好显式写入，用户可查看、修改、停用和忘记。
- **Console**：对话、任务、资料、候选、定时、记忆和 AI 设置完整工作区；首版仅管理员。
- **秘密**：P0 模型配置只读 + 连通性测试，Key 存服务端环境变量，不进入浏览器、数据库、日志或记忆。
- **通知**：首版 Console 任务中心；不接外部 IM。

## 2. 设计基线

| 文档 | 内容 |
|---|---|
| `specs/2026-12-01-console-agent-design.md` | 总体架构、权限、状态机、数据与 API |
| `research/2026-12-01-agent-framework-postgres.md` | LangGraph、Postgres/pgvector 官方资料与选型 |
| `specs/2026-12-01-agent-memory-design.md` | 分层记忆、召回、遗忘和版本快照 |
| `specs/2026-12-01-document-parsing-design.md` | Document IR、解析器、分块和证据定位 |
| `specs/2026-12-01-site-crawler-design.md` | 有限站点爬取、MySQL 长任务和续爬 |
| `specs/2026-12-01-console-agent-ui.md` | Console 信息架构、页面和交互 |

以上路径均相对 `docs/superpowers/`。实施若改变已确认决策，先修订对应设计并在提交说明中注明原因。

## 3. 发布切片

| 产品版本 | 交付目标 |
|---|---|
| **v0.2.0 · Agent Management MVP** | Postgres 基线、Console 对话、题库管理、审批、worker、基础模型状态与审计 |
| **v0.3.0 · Research & Documents** | 记忆、资料库、文档解析、候选审核、MySQL 有限爬取与题库生成 |
| **v0.4.0 · Automation & Governance** | 定时任务、刷新、完整配额/审计、高级服务管理和发布加固 |

每个版本独立可验收、可发布；不把全部功能堆到最后一次性联调。

---

## Milestone A：Postgres + LangGraph 全新基线（v0.2.0）

### A1. Compose 与依赖

**Files:**
- `docker-compose.yml`
- `Dockerfile`
- `moneyToTip/pyproject.toml`
- `moneyToTip/mtt/config.py`

- [x] 增加固定 major 的 Postgres + pgvector `db` 服务、`mt-pgdata` 卷和健康门禁。
- [x] 增加 `psycopg`、pgvector、LangGraph、Postgres checkpointer 依赖并锁定版本。
- [x] 配置 `postgresql+psycopg` 连接、池、`pool_pre_ping`、UTC 和语句超时。
- [x] API/worker 凭证只来自未提交环境；旧 `mt-data` 与 SQLite 文件保留。

**验收（2026-12-02 已完成）：** `mtt-db` 与应用均 healthy；vector 0.8.7 / pg_trgm 1.6 可创建；Postgres 引擎 UTC/30s timeout 集成测试通过；完整后端 98 项测试通过；旧 SQLite SHA-256 前后不变。A1 仅建立基础设施，API 主库尚未切换。

### A2. Fresh schema、备份与测试

**Files:**
- `moneyToTip/mtt/db.py`
- `moneyToTip/mtt/data/service.py`
- `moneyToTip/mtt/alembic/versions/`
- `moneyToTip/tests/`

- [x] 用 Alembic 建立 Postgres baseline，不执行 SQLite 测试数据 ETL。
- [x] 提供独立、幂等的开发账号/示例题 seed 命令；凭证由用户终端持有。
- [x] Postgres 备份使用 `pg_dump` custom format，实际执行 `pg_restore` 演练。
- [x] CI/集成测试使用 Postgres + pgvector；保留旧 SQLite 版本兼容测试与 Anki 读取测试。
- [x] 验证序列、UTC、外键、事务、现有复习幂等与排期语义。

**完成条件（2026-12-03 已达成）：** `0004_postgres_baseline` 全新初始化成功，扩展可用；seed 两次返回相同 question IDs；隔离 Postgres 全套测试 **100 项通过**；pg_dump 实际恢复出版本、1 个管理员、1 个示例题库和 3 道 active 示例题。Compose API 已切换新库，旧 SQLite SHA-256 不变。备份目录在 `mt-data`，测试数据库与 dump 均未进入 Git。

### A3. LangGraph checkpoint 边界

- [x] 实现 thread_id ↔ agentrun 映射，客户端授权只认应用 owner。
- [x] 首次 setup、连接参数和升级流程纳入部署检查。
- [x] 启用 strict msgpack 或显式 allowed_msgpack_modules。
- [x] 验证 checkpoint 不含模型 Key，业务审批与题库写入不依赖 checkpoint 内部字段。

**完成记录（2026-12-03，随 B2.3）：** `thread_id = agentrun:<run_id>` 只由服务端派生，API 不接受客户端传入 thread_id，归属一律走应用表 owner；`build_checkpointer` 在 worker 启动时打开连接池并 `setup()`，失败直接抛错不静默降级，`mtt agent-worker --check` 把 checkpointer、模型连通性与心跳可写一次性输出为 JSON；序列化固定 `JsonPlusSerializer(allowed_msgpack_modules=None, pickle_fallback=False)`；`test_agent_checkpoint.py` 断言 checkpoint 内只有 GraphState 的纯数据字段，不含 api_key。**未验证项：** PostgresSaver 的真实建表与读写需在可连 Postgres 的环境跑 `mtt agent-worker --check`。

---

## Milestone B：Agent 管理对话 MVP（v0.2.0）

### B1. 共享领域操作与持久化

**Files:**
- `moneyToTip/mtt/corpus/maintenance.py`
- `moneyToTip/mtt/agent.py`
- `moneyToTip/mtt/agent_runtime/`（models、service、`0005_agent_runtime`）
- `moneyToTip/mtt/llm/gateway.py`

- [x] 下沉 CLI 通用题库操作，CLI 与 Console 工具共用同一领域接口。
- [x] 创建 session/message/run/step/approval/artifact 等表、索引和唯一约束。
- [x] 实现消息 `(session_id, client_message_id)` 幂等和 owner 隔离。
- [x] 抽象模型结构化输出/工具调用/用量；保持现有“问 AI”行为。

**完成记录（2026-12-03）：** `corpus.maintenance` 承接全部题库写操作，CLI 退化为薄封装，原 CLI 测试一行未改全部通过；`0005_agent_runtime` 在 Postgres 全新库已被 0004 create_all 建表时幂等跳过，SQLite 旧库升级逐表创建，三条建表路径由 `test_agent_runtime_schema.py` 统一断言；`agent_runtime.service` 以“先插入、撞唯一约束后回查”实现消息幂等，并发重试不产生第二个 Run；`llm.gateway` 提供 complete/structured/ping 与 Usage，错误码稳定且永不含 Key，`explain.call_llm` 行为不变。隔离 SQLite 全套 **127 项通过**。**未验证项：** 本机无 pgvector 镜像，Postgres 路径仅以 SQLite 模拟，需在可运行 `MTT_TEST_POSTGRES_URL` 的环境补跑 `test_postgres_schema.py`。

### B2. Worker、状态机与 SSE

**Files:**
- `moneyToTip/mtt/agent_runtime/runs.py`、`events.py`、`router.py`、`graph.py`、`worker.py`、`checkpoint.py`
- `moneyToTip/mtt/alembic/versions/0006_agent_events.py`
- `moneyToTip/mtt/cli.py`、`docker-compose.yml`

- [x] 实现 queued/running/waiting_approval/succeeded/failed/cancelled。
- [x] 实现数据库队列、`FOR UPDATE SKIP LOCKED`、租约、心跳、取消和崩溃接管。
- [x] Compose 增加 `moneytotip-agent-worker` 与健康检查。
- [x] 实现会话/消息/Run API、事件落库和 `Last-Event-ID` 重放。
- [x] 验证 API/worker 重启不丢任务、不重复副作用；学习 API 不受模型故障影响。

**完成记录（2026-12-03）：** `runs.py` 实现状态迁移校验、`claim_next`（Postgres 用 `FOR UPDATE SKIP LOCKED`，SQLite 靠 `UPDATE … WHERE status='queued'` 行数校验）、心跳续租、过期租约回收、协作式取消（无租约时立即终结）与排队超时清扫；`waiting_approval` 释放租约、审批决定后重新入队。`/api/v1/agent` 提供会话 CRUD/归档、幂等发消息（201 新建 / 200 重放）、Run 列表/详情/取消与 SSE（先读状态再读事件，终态不漏最后一帧；`Last-Event-ID` 与 `?after=` 续传），事件落库于 `0006_agent_events`。LangGraph 图 route → generate → respond，显式模式直映意图，auto 模式走结构化路由且失败降级为 general_qa；worker 后台线程每 lease/3 续租，回复、事件、终态同一事务，接管重跑时已有完整回复则不再调模型。Compose 新增 `moneytotip-agent-worker`（等 API 健康后启动，心跳文件健康检查）。隔离 SQLite 全套 **157 项通过**，含 API↔worker 端到端、API 重启后历史与 SSE 仍在、同 `client_message_id` 不重复入队、模型故障不影响 `/reviews/due`。**未验证项：** `SKIP LOCKED` 分支与容器健康检查需在真实 Postgres/Compose 环境补跑。

### B3. Console 对话与任务中心

**Files:**
- `moneyToTipConsole/src/agent/`（api、types、useRunEvents、AgentChatPage、AgentTasksPage、AgentModelsPage、components/ApprovalCard）
- `moneyToTipConsole/src/App.tsx`、`routes.tsx`
- 后端补充：`GET /runs/{id}/timeline`、`GET /model/status`、`POST /model/test`

- [x] 新增会话列表、消息、流式状态、停止、重连、失败重试和模式选择。
- [x] 新增任务列表/详情、子任务、进度、取消/重试和通知 Badge。
- [x] 增加模型服务状态与结构化输出/工具调用连接测试。
- [x] 增加基础 Run 审计、token 用量和真实资源链接。
- [x] 完成 loading/empty/error/retry、移动端 Drawer 和 Console 生产构建。

**完成记录（2026-12-03）：** `/agent/chat` 会话列表（新建/搜索/重命名/归档，URL 选中）、Markdown 消息、Enter 发送且 `client_message_id` 幂等、模式选择、SSE 用 fetch 流解析（EventSource 不能带 Authorization 头）+ Last-Event-ID 断线重连、运行状态条与停止、失败可编辑后重发；审批卡片展示前后 diff 与 payload hash，只有服务端返回成功才更新；artifact 部件可下载。`/agent/tasks` 状态筛选、任务表、详情 Drawer（步骤审计、工具副作用与资源 IDs、token 用量、事件时间线、取消）；重试走对话页重发（不自动重放副作用）。`/agent/settings/models` 配置只读（Key 永不显示）+ ping/结构化/工具调用三项真实连接测试。侧栏新增智能体分组与待审批 Badge。Console **18 项测试通过、生产构建通过**，后端全套 **185 项通过**。**未验证项：** 浏览器真实点击验收与 Compose 端到端待补。

### B4. 题库工具与审批闭环

**Files:**
- `moneyToTip/mtt/agent_runtime/tools.py`、`policy.py`、`approvals.py`、`artifacts.py`、`steps.py`
- `moneyToTip/mtt/agent_runtime/graph.py`、`worker.py`、`router.py`

- [x] 接入 banks/questions/categories/transfer 只读与 pending 起草工具。
- [x] 实现 R0–R3 策略、严格参数、owner 校验、diff 和 payload hash 审批。
- [x] 实现修改/暂停、导入预览/应用和导出 artifact。
- [x] Console 审批卡片只在真实提交后显示已保存。

**完成记录（2026-12-03）：** 13 个工具全部以 Pydantic strict 参数注册，owner 永远来自 run，`questions_create` 强制 pending，R3（删除有历史题、清库、凭证、任意路径/shell/SQL、Key）永不注册；风险动态分级——改复习中的题、确认 active、导入应用为 R2，只生成不可变审批卡片（payload_hash 覆盖 action+args、before/after diff、资源指纹、72h TTL），批准/应用时各重算一次指纹，资源已变化则过期不写入。审批 API 只改状态并让 run 回队，真正的写入只发生在 worker 的幂等应用；恢复时把原 tool_call 与结果喂回模型，被拒绝/过期也留审计。`transfer` 拆出不写库的预览；导出/上传走 `mt-data/artifacts/<owner>/<id>` 并校验 sha256。图上 route → plan ⇄ tools → respond，有步数预算、总时限与边界取消检查；每步落 `agentstep` 审计。**MVP E2E 已在隔离 SQLite 通过**：登录 → 列出题库 → 对话创建 pending → 审批卡片 → 批准 → worker 应用 → active 可搜索 → 导出 JSON 含该题 → 新 app 实例恢复会话/4 个 run/已应用审批，重放不新增。全套 **182 项通过**。**未验证项：** 真实 Postgres 与 Compose 下的端到端（同 B2 遗留）；Console 审批卡片 UI 属 B3，尚未开始。

**MVP E2E：** 管理员登录 → 列出题库 → 对话创建 pending → 审批 active → 搜索可见 → 导出 JSON → 刷新恢复会话与任务。**[后端链路已于 2026-12-03 在隔离 SQLite 通过，见 `tests/test_agent_mvp_e2e.py`；Console UI 待 B3]**

**v0.2.0 发布门禁：** 后端/Console 全测与构建通过，核心 E2E 通过，worker 重启恢复通过，README 和运维文档完整。

---

## Milestone C：记忆与上下文（v0.3.0）

- [ ] 实现最近消息、摘要覆盖边界、工作集 artifact 化和预算裁剪。
- [ ] 实现固定题库、显式偏好、pending 建议、version 乐观锁和使用快照。
- [ ] 实现偏好编辑、停用、忘记和使用轨迹；删除后不再进入提示词。
- [ ] 验证冲突优先级、跨用户隔离、敏感信息拒绝和摘要约束不丢失。
- [ ] 完成 Console 记忆页及“为什么记住/这次用了哪些记忆”。

**完成条件：** 新会话能使用明确偏好；本次指令可临时覆盖；推测未确认不生效；删除不复活。

---

## Milestone D：资料解析与候选题库（v0.3.0）

### D1. 单 URL 与上传文档

- [ ] 实现 Markdown/TXT/HTML/PDF/DOCX ParserAdapter 与统一 Block IR。
- [ ] 实现上传/URL 安全、raw hash、DocumentVersion、质量报告和不可变版本。
- [ ] 实现结构分块、ChunkBlock、locator、FTS/trigram 和可选 pgvector embedding。
- [ ] 将 capture 501 骨架接到真实任务；OCR 未启用时明确 needs_ocr。

### D2. 资料库 UI

- [ ] 实现上传、URL、文档列表、原文/Block/Chunk、质量和版本页面。
- [ ] 实现检索测试、重新解析、artifact 下载和引用定位。
- [ ] 实现 SSRF、XML/zip bomb、超限和跨 owner 访问测试。

### D3. 候选生成与审核

- [ ] 实现证据片段、结构化候选、确定性校验、quote 回查和查重。
- [ ] 实现候选编辑、接受、拒绝、批量接受为 pending 与报告。
- [ ] 将 generate 501 骨架接入真实任务；自由出题标待人工核实。
- [ ] 完成候选与证据并排 UI、主题覆盖和真实 question IDs。

**文档 E2E：** 上传固定中文文档 → 解析 → 检索 → 生成 → 编辑/接受 → pending → 导出证据完整。

---

## Milestone E：MySQL 有限爬取长任务（v0.3.0）

### E1. CrawlJob 与 worker

- [ ] 创建 crawljob/crawlpage/documentset 与 `(job_id,url_hash)` 唯一约束。
- [ ] 实现 seed、host/path、include/exclude、页数/深度/字节/并发计划与 plan_hash。
- [ ] Scrapy 独立运行，启用 robots、AutoThrottle 和持久化 frontier。
- [ ] 实现暂停/恢复/取消、心跳、partial、失败页重试和 worker 重启对账。
- [ ] Playwright 仅对允许范围内 `needs_render` 页面启用。

### E2. MySQL 题库场景

- [ ] Agent 先确认版本、题量、题型和章节范围，再启动计划。
- [ ] 按实际手册目录做主题配额，不按页面顺序机械出题。
- [ ] 候选记录 MySQL 版本、页面 URL、DocumentVersion、Block locator 和证据。
- [ ] 同名题库选择、查重、候选审核和 pending 入队遵循审批策略。

### E3. 爬取 UI 与验收

- [ ] 实现爬取向导、真实进度、当前 URL、失败原因、暂停/恢复和文档集合。
- [ ] 固定样本站验证范围、预算、robots、429/503、取消和恢复。
- [ ] 爬取期间学习 API 正常，用户可查询进度和进行轻量聊天。

**MySQL E2E：** 指定版本手册样本 → 有限爬取 → 暂停/恢复 → 多主题候选 → 审核 pending；partial 和覆盖报告真实可见。

---

## Milestone F：定时任务与发布加固（v0.4.0）

### F1. 定时与刷新

- [ ] 实现 job/jobrun、cron/IANA 时区、未来 3 次预览、暂停和立即执行。
- [ ] 实现 `(job_id,scheduled_for)` 防重、misfire、租约接管和等待审批。
- [ ] 支持 agent_prompt、research_refresh、bank_export；通知进入任务中心。
- [ ] 定时记忆支持跟随当前/固定创建时版本；每次 JobRun 记录快照。
- [ ] 资料刷新使用 ETag/hash，只创建变化版本，不自动修改 active 题。

### F2. 管理、配额与审计

- [ ] 完成工具开关、用户/全局配额、站点 allowlist 和策略 dry-run。
- [ ] 完成模型/搜索/抓取/存储用量与脱敏审计报告。
- [ ] 评估多模型 profile；没有服务端秘密加密与轮换前不开放 UI 存 Key。
- [ ] 可选接入 OCR、Rerank、浏览器服务和外部通知，不作为核心发布阻塞项。

### F3. 发布验收

- [ ] 后端、Console、新库/备份恢复、核心/文档/爬取/调度 E2E 全部通过。
- [ ] 验证模型、搜索、embedding、worker 分别故障时的降级与学习主流程。
- [ ] 完成 prompt injection、SSRF、敏感日志、幂等和跨 owner 安全测试。
- [ ] 更新 README、环境变量、seed、备份恢复、worker 运维和发布说明。
- [ ] 检查 Git 无 Key、token、数据库、原始文档、artifacts 或导出产物。

## 4. 每阶段共同完成定义

- 测试先于实现覆盖关键失败路径，且实际执行通过。
- 新表、约束和索引使用 Alembic；读写明确提交或回滚。
- 工具只有服务端提交成功才能对 UI 返回成功；部分失败如实呈现。
- 新数据有 owner 约束和归属测试；模型输出不能扩大权限。
- Console 覆盖加载、空态、错误、重试、刷新恢复和移动布局。
- 文档与真实行为一致；未执行的验收保持未勾选。

## 5. 当前立即执行项

按顺序进入：

1. **[已完成] A1 Compose + Postgres/pgvector + 依赖**。
2. **[已完成] A2 Fresh schema + seed + pg_dump/restore + Postgres 测试**。
3. **[已完成 2026-12-03] B1 共享领域操作 + agent runtime 表 + 消息幂等 + 模型网关**。
4. **[已完成 2026-12-03] B2 Worker + 状态机 + SSE + Compose；A3 checkpointer 边界一并完成**。
5. **[已完成 2026-12-03] B4 题库工具与审批闭环（后端）；MVP E2E 后端链路通过**。
6. **[已完成 2026-12-03] B3 Console 对话与任务中心 + 模型服务；v0.2.0 功能齐备**。
7. **[下一步] v0.2.0 发布门禁验收：真实 Postgres/Compose 端到端（含 B2 遗留的 SKIP LOCKED、PostgresSaver.setup、worker 健康检查）、浏览器实际点击验收、运维文档核对，然后进入 Milestone C（记忆与上下文）**。

搜索供应商、OCR 和完整模型秘密管理不阻塞 A/B 阶段。
