# 管理端智能体实施计划

> **已被 `2026-12-02-console-agent-v2.md` 取代。** 本文件保留早期增量编排，不再作为当前执行计划。

**Goal:** 在 Console 交付受控、可恢复、可审计的 AI Agent，覆盖题库管理、通用聊天、文档研究出题、记忆和定时任务。

**Architecture:** 依据 `docs/superpowers/specs/2026-12-01-console-agent-design.md`。LangGraph 负责 Agent 图，FastAPI 提供会话与任务接口，独立 worker 执行 Agent Run，Pydantic 工具复用领域模块，PostgreSQL + pgvector 保存业务/图状态与混合检索，mt-data 保存 artifacts，Console 使用 Ant Design 5。框架依据见 `docs/superpowers/research/2026-12-01-agent-framework-postgres.md`。

**Global constraints:**

- 服务端工具重新校验用户与资源归属；模型输出不是授权依据。
- Agent 失败不阻塞学习 API；只有真实工具提交成功才能显示已保存。
- 生成题先成为候选，接受后为 pending；active 和批量写入需审批。
- 有学习历史的题只能暂停；不开放任意 shell/SQL、凭证和数据销毁工具。
- 新表走 Alembic；所有消息、审批和定时副作用可幂等恢复。
- 每阶段按 RED → GREEN → 回归执行；只有实际运行的验收才能勾选。

### Task 0: Postgres/pgvector 全新基线

**Files:**
- `docker-compose.yml`
- `moneyToTip/pyproject.toml`
- `moneyToTip/mtt/db.py`
- `moneyToTip/mtt/data/service.py`
- `moneyToTip/mtt/alembic/versions/`
- `moneyToTip/tests/test_postgres_migration.py`

- [ ] 固定 LangGraph 主框架与 Postgres checkpointer 边界，启用安全反序列化配置。
- [ ] Compose 增加固定 major 的 db/pgvector、独立卷、健康门禁、连接池与未提交的数据库凭证。
- [ ] 增加 Postgres baseline 和 psycopg/pgvector 依赖；SQLite legacy 修复不扩张到启动补丁。
- [ ] 全新初始化 Postgres schema 与 vector/pg_trgm 扩展；确认旧 SQLite 测试数据无需迁移，不执行旧库清空或删除。
- [ ] 提供独立、可重复的开发示例数据命令，明确标记 seed 数据，不伪造迁移报告。
- [ ] Postgres 备份使用 pg_dump custom format，并实际演练 pg_restore；Anki 内部 SQLite 读取保持不变。
- [ ] CI/集成测试使用 Postgres + pgvector，验证全新建库、扩展可用和学习语义；保留必要的旧 SQLite 版本兼容测试。

### Task 1: 设计确认与领域接口下沉

**Files:**
- `docs/superpowers/specs/2026-12-01-console-agent-design.md`
- `moneyToTip/mtt/corpus/maintenance.py`
- `moneyToTip/mtt/agent.py`
- `moneyToTip/tests/test_agent_cli.py`

- [x] 记录总体架构、权限、数据模型、流水线与阶段决策。
- [ ] 评审默认角色、搜索供应商、审批策略和首版通知范围。
- [ ] 将 CLI 中通用题库维护操作下沉到领域模块，CLI 仅保留适配；现有 95 项测试保持通过。

### Task 2: 模型适配与 Agent 持久化基础

**Files:**
- `moneyToTip/mtt/agent_runtime/llm.py`
- `moneyToTip/mtt/agent_runtime/models.py`
- `moneyToTip/mtt/agent_runtime/config.py`
- `moneyToTip/mtt/explain/service.py`
- `moneyToTip/mtt/alembic/versions/`
- `moneyToTip/tests/test_agent_runtime.py`
- `moneyToTip/tests/test_migrations.py`

- [ ] 抽象 OpenAI 兼容结构化输出/工具调用、超时、重试和用量；保持“问 AI”行为。
- [ ] 创建 session/message/run/step/artifact 等第一批表和 owner 约束。
- [ ] 配置全局开关、步数、并发、预算和 artifact 目录。
- [ ] 覆盖新库、旧库升级、owner 隔离、消息幂等与模型失败。

### Task 3: Worker、运行状态机与 SSE

**Files:**
- `moneyToTip/mtt/agent_runtime/runtime.py`
- `moneyToTip/mtt/agent_runtime/worker.py`
- `moneyToTip/mtt/agent_runtime/router.py`
- `moneyToTip/mtt/cli.py`
- `docker-compose.yml`
- `moneyToTip/tests/test_agent_worker.py`

- [ ] 实现 queued/running/waiting_approval/succeeded/failed/cancelled 状态机。
- [ ] 实现租约、心跳、事件落库、取消、崩溃接管与 `agent-worker --once` 测试入口。
- [ ] 实现会话/消息/Run API、SSE 事件 ID 重放与断线恢复。
- [ ] Compose 增加独立 worker 与健康检查；验证 API/worker 重启不丢任务、不重复副作用。

### Task 4: Console 会话与通用聊天

**Files:**
- `moneyToTipConsole/src/pages/agent/AgentSessionsPage.tsx`
- `moneyToTipConsole/src/pages/agent/api.ts`
- `moneyToTipConsole/src/App.tsx`
- `moneyToTipConsole/src/routes.tsx`
- `moneyToTipConsole/src/pages/agent/*.test.tsx`

- [ ] 新增会话列表、消息、流式状态、重连、错误/重试和模式选择。
- [ ] 增加待审批/任务通知、模型服务状态与连接测试、基础 Run 用量审计。
- [ ] 实现闲聊/通用问答；未配置模型时提供明确空态，题库管理入口不消失。
- [ ] 移动端抽屉、加载/空态/错误状态与 Console 生产构建通过。

### Task 5: 题库工具与审批闭环

**Files:**
- `moneyToTip/mtt/agent_runtime/tools/`
- `moneyToTip/mtt/agent_runtime/policy.py`
- `moneyToTipConsole/src/pages/agent/ApprovalCard.tsx`
- `moneyToTipConsole/src/pages/agent/TasksPage.tsx`
- `moneyToTip/tests/test_agent_tools.py`

- [ ] 接入 banks/questions/categories/transfer 只读和 pending 起草工具。
- [ ] 实现 R0–R3 策略、diff 预览、payload hash、审批/拒绝/过期与资源版本检查。
- [ ] 实现导入预览/应用、导出 artifact 和任务中心。
- [ ] E2E：对话查重 → 创建 pending → 审批 active → 搜索可见 → JSON 导出。

### Task 6: 上下文与用户记忆

**Files:**
- `moneyToTip/mtt/agent_runtime/context.py`
- `moneyToTip/mtt/agent_runtime/memory.py`
- `moneyToTipConsole/src/pages/agent/MemoryPage.tsx`
- `moneyToTip/tests/test_agent_context.py`

- [ ] 实现消息窗口、摘要覆盖边界、工作集 artifact 化和 token 预算。
- [ ] 实现固定题库、用户显式偏好记忆、CRUD 和敏感信息拒绝。
- [ ] 验证摘要不会丢未决审批、资源 ID、来源和约束；删除记忆后不再注入。

### Task 7: 外搜、文档解析与来源检索

**Files:**
- `moneyToTip/mtt/agent_runtime/research/`
- `moneyToTip/mtt/capture/`
- `moneyToTipConsole/src/pages/agent/DocumentsPage.tsx`
- `moneyToTip/tests/test_agent_research.py`

- [ ] 定义 SearchProvider，完成 disabled 与一个 hosted provider 适配器。
- [ ] 实现 URL 抓取 SSRF 防护、重定向检查、限制与来源元数据。
- [ ] 实现 Scrapy 独立 crawler worker、范围/预算、robots/AutoThrottle、持久化 frontier、暂停续爬和可选 Playwright。
- [ ] 增加 MySQL 官方手册场景：版本/范围确认、主题配额、长任务进度、partial 报告和候选题库。
- [ ] 实现 Markdown/TXT/HTML/PDF/DOCX 解析、locator、hash、chunks 与 PostgreSQL FTS/pg_trgm。
- [ ] 实现 pgvector HNSW、embedding profile、RRF 混合检索和中文/代码样本评估。
- [ ] 将原 capture 501 任务骨架接到真实流水线，保持任务报告与 owner 隔离。

### Task 8: 候选题生成与审核

**Files:**
- `moneyToTip/mtt/agent_runtime/generation.py`
- `moneyToTip/mtt/generate/`
- `moneyToTipConsole/src/pages/agent/CandidatesPage.tsx`
- `moneyToTip/tests/test_agent_generation.py`

- [ ] 实现证据片段、结构化候选、确定性校验、证据回查和精确/近似查重。
- [ ] 实现候选编辑、接受、拒绝、批量接受为 pending 与完整报告。
- [ ] 将 generate 501 骨架接入真实任务，自由出题明确标待人工核实。
- [ ] 文档 E2E：上传 → 解析 → 生成 → 编辑/接受 → pending → 导出证据完整。

### Task 9: 定时任务

**Files:**
- `moneyToTip/mtt/agent_runtime/scheduler.py`
- `moneyToTipConsole/src/pages/agent/JobsPage.tsx`
- `moneyToTip/tests/test_agent_scheduler.py`

- [ ] 实现 job/jobrun、cron/IANA 时区、未来 3 次预览、暂停和立即执行。
- [ ] 实现 `(job_id, scheduled_for)` 防重、租约接管、misfire 和等待审批。
- [ ] 首版支持 agent_prompt、research_refresh、bank_export，通知进入任务中心。
- [ ] 固定时间 E2E 验证 worker 重启后导出只执行一次且 artifact 可下载。

### Task 10: 安全加固与整体验收

- [ ] 完成工具参数/结果脱敏、模型与搜索配额、文档限制、SSRF 和 prompt-injection 测试。
- [ ] 运行后端全测、Console 全测与生产构建、新库/旧库/备份兼容和核心 E2E。
- [ ] Docker 双服务联调；停止模型/worker 验证复习 API 与既有题库管理不受影响。
- [ ] 更新 README、环境变量示例、任务报告格式和运维手册。
- [ ] 检查 Git 无模型 Key、token、数据库、文档 artifacts 或导出产物。

## 首版完成定义

管理员可以在 Console 完成真实题库对话管理与审批；可以闲聊和通用聊天；上传/检索资料并生成带证据的 pending 候选；查看和删除记忆；创建可防重恢复的定时任务。所有结果可刷新恢复、可按用户隔离、可审计，且模型故障不影响学习主流程。
