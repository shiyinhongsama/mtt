# 忙里偷题 · Money to Tip

> Small tips, big steps.

碎片时间刷题应用：任意材料 → 可溯源的题 → 科学复习排期 → 答错就地讲明白。
需求与决策见知识库 `知识库/想法/刷题APP/`（想法.md / 头脑风暴.md / 需求.md）。

## 快速开始

```bash
uv sync                      # 安装依赖
mtt init-db                  # 初始化或迁移数据库（SQLite，默认 ./mtt.db）
mtt user-create admin --admin  # 创建管理员，输出口令与 API token
mtt serve                    # 启动服务端 → http://127.0.0.1:8000/app/（复习端）
mtt agent-worker            # 可选：独立 Agent worker（本地 SQLite 不持久化 checkpoint）
uv run pytest                # 跑测试
```

数据库使用 Alembic 版本化迁移。全新安装直接创建当前结构；旧库在启动或执行 `mtt init-db` 时自动升级，随后执行每日自动备份。

Agent A2 的 `mtt.db.build_engine()` 同时支持 SQLite 与 `postgresql+psycopg` URL；Postgres 可配置 `MTT_DB_POOL_SIZE`、`MTT_DB_MAX_OVERFLOW`、`MTT_DB_POOL_TIMEOUT_SECONDS`、`MTT_DB_STATEMENT_TIMEOUT_MS` 和 `MTT_DB_POOL_PRE_PING`，并强制会话 UTC。Docker Compose 已切换至全新 `0004_postgres_baseline`，未迁移 SQLite 测试数据；本地非 Docker 默认仍使用 SQLite。

文档生成上限可通过 `MTT_AGENT_GENERATION_MAX_COUNT`（默认 20）配置，上传大小上限可通过 `MTT_AGENT_DOCUMENT_MAX_UPLOAD_BYTES`（默认 5MB）配置；`/api/v1/agent/model/status` 返回这两个限制供 Console 同步。Agent B1 的 `0005_agent_runtime` 在此之上增加会话、运行、步骤、审批与产物六张表。

模型调用统一经 `mtt.llm.gateway`（OpenAI 兼容 chat completions）：`MTT_MODEL_API_KEY` / `MTT_MODEL_BASE_URL` / `MTT_MODEL_NAME` 仍为 BYOK 配置，`MTT_MODEL_STRUCTURED_MODE` 控制结构化输出下发方式（`json_object` 默认、`json_schema` 严格模式、`prompt` 仅提示词）。Key 只存在于服务端环境变量，不进入错误信息、日志或数据库。Docker 下排查“页面显示未配置”：确认 `.env` 在项目根且键名为 `MTT_MODEL_API_KEY`，改后必须 `docker compose up -d` 重建容器（restart 不重读 .env）；shell 里 export 的同名变量优先级高于 `.env`；用 `docker compose exec moneytotip printenv MTT_MODEL_API_KEY` 确认容器内实际值。

开发初始化统一使用 `uv run mtt seed-dev admin`：命令会自行建表/迁移，幂等创建管理员和 3 道示例题。重复执行不重置密码、不重复建题；省略密码时仅在终端输出新账号的初始密码。

## Agent 题库 CLI + Skill

AI Agent 通过 `mtt agent` 维护题库，不直接访问数据库。所有管理命令使用 JSON 输出并校验账号归属；新题默认待确认，有学习历史的题通过暂停保留历史。

```bash
export MTT_OWNER='<your-local-username>'
uv run mtt agent banks
uv run mtt agent search --q 'Python' --status active
uv run mtt agent create --input ./question.json
uv run mtt agent export <bank-id> --format json --output ./bank.json
```

Docker 中将命令前缀替换为 `docker compose exec -T moneytotip uv run --no-sync mtt agent`。完整命令见 [`skills/mtt-question-bank/references/cli.md`](../skills/mtt-question-bank/references/cli.md)，Agent 工作流见 [`skills/mtt-question-bank/SKILL.md`](../skills/mtt-question-bank/SKILL.md)。

## Agent Runtime（Console 对话后端）

`/api/v1/agent` 提供会话、消息、Run 与 SSE 事件接口；`mtt agent-worker` 是独立进程，从数据库队列领取 Run、调用模型、写回复与事件。API 只负责入队与查询，模型或 worker 故障不影响学习接口。

- 幂等：`POST /sessions/{id}/messages` 以 `(session_id, client_message_id)` 去重，首次 201、重放 200 并返回原消息与 Run。
- 队列：`agentrun` 表即队列；Postgres 用 `FOR UPDATE SKIP LOCKED` 领取，worker 每 `lease/3` 续租，租约过期的 Run 由任意 worker 接管重跑；回复与终态同一事务，接管不会写出第二条回复。
- SSE：`GET /runs/{id}/events` 从 `agentevent` 表轮询推送，支持 `Last-Event-ID` 头与 `?after=` 续传，Run 终态后发 `event: close`。
- 配置：`MTT_AGENT_RUN_TIMEOUT_SECONDS`（排队超时直接失败，默认 600）、`MTT_MODEL_STRUCTURED_MODE`（意图路由的结构化输出方式）；`MTT_AGENT_MAX_STEPS`（单次运行模型/工具步数上限，默认 24；连续重复调用同一工具会提前以 repeated_tool_loop 中止）；worker 的租约/轮询参数是 `mtt agent-worker` 命令行选项，见 `--help`。
- 运维：`mtt agent-worker --check` 输出 checkpointer/模型连通性/心跳可写的 JSON 报告；`--healthcheck` 读 `/app/data/agent-worker.heartbeat`，超过 90 秒无心跳退出码 1（Compose 健康检查即用它）。
- Checkpoint 边界（A3）：`thread_id = agentrun:<run_id>` 只由服务端派生；Postgres 用 strict msgpack（禁 pickle、不允许自定义模块），checkpoint 里只有图状态纯数据，不含模型 Key；SQLite 本地开发不持久化 checkpoint。

## 架构

服务端 Python + FastAPI + SQLModel（SQLite），通过 `/api/v1` 向两个**独立前端工程**供数：

| 工程 | 形态 | 入口 | 登录 |
|---|---|---|---|
| [`moneyToTipApp`](../moneyToTipApp) | 复习端（React 18 + TS + Vite + PWA） | `/app/` | 账号密码 |
| [`moneyToTipConsole`](../moneyToTipConsole) | 管理端（React 18 + TS + Vite） | `/console/` | 账号密码（仅管理员） |

另有本仓库的 Typer CLI（`mtt`），与 Web 管理端能力互补，只限本机使用。

### 独立前端工程

- 复习端 `moneyToTipApp`：`npm run dev` → http://localhost:5173/app/（代理到 8000）
- 管理端 `moneyToTipConsole`：`npm run dev` → http://localhost:5174/console/（代理到 8000）

### 复习端 moneyToTipApp

```bash
cd ../moneyToTipApp
npm install
npm run dev     # 开发：http://localhost:5173/app/（/api 代理到 127.0.0.1:8000）
npm run build   # 生产：构建到 dist/，由本服务挂在 /app/（自动探测，或用 MTT_WEBAPP_DIST 指定）
```

- HashRouter 静态托管免服务端路由配置；`base: /app/`
- PWA（vite-plugin-pwa）：可安装、App Shell 预缓存、API 永远走网络（服务端是唯一事实源）
- `src/api/`：API 客户端 + 契约类型，与服务端对齐
- `src/pages/`：刷题 / 加题 / 预览区 / 统计 / 管理 / 登录

代码模块与需求 §4 能力地图一一对应，构建顺序即依赖顺序（单向无环）：

```
mtt/
├── config.py        # 全局配置（BYOK 模型 Key、排期算法开关）
├── db.py / deps.py  # 版本化数据库 / 鉴权依赖
├── alembic/         # 数据库版本与旧库升级
├── main.py          # FastAPI 入口
├── api/             # 接口聚合层（客户端只消费这里）
├── identity/        # [已实现] 账户、角色、令牌（R-identity）
├── capture/         # [模型+占位] 材料入库：Markdown 导入包（R-capture）
├── corpus/          # [已实现] 题库、树形分类、题目状态（R-corpus）
├── agent.py         # [已实现] Agent JSON CLI：出题、检索、维护、导入导出
├── generate/        # [模型+占位] AI 出题与质控（R-generate）
├── schedule/        # [已实现] 记忆排期引擎 + 全量 review log（R-schedule）
├── explain/         # [已实现] 手动「问 AI」对话框（R-explain）
├── data/            # [已实现] 备份 / 导出 / 导入 / 销毁（R-data）
├── growth/          # [已实现] 成熟知识量等统计（R-growth）
├── anki/            # [已实现] Anki 导入与进度迁移（R-anki）
└── mcp/             # [占位] 智能体接入（R-mcp，v1 仅占位）
```

设计要点：
- **服务端是唯一事实源**；复习端（PWA）与管理端（CLI/Web）都走 `/api/v1`
- **术语黑名单**：内部状态码 new/learning/review/relearning 映射为 新学/学习中/稳定复习/重学中；“已掌握”只是稳定复习且间隔达到 21 天的展示标签
- **幂等回写**：`client_id` 去重，并发重发也只产生一条日志、推进一次排期（R-api-10）
- **零模型成本复习**：判定与标准答案不走模型；AI 只在用户主动「问 AI」时调用

### 记忆排期与计划范围

当前使用可解释的指数遗忘近似 `R(t)=exp(-t/S)`，根据每题的回忆记录更新稳定性 `S`。
学习计划除全部题库外，可按多个题库、多个分类（含后代）或多个标签取 OR 范围；今日不同题数、到期队列和提交归属校验使用同一 scope 模块。旧 `bank_id` 单题库请求和旧计划保持兼容。

当前使用可解释的指数遗忘近似 `R(t)=exp(-t/S)`，根据每题的回忆记录更新稳定性 `S`。
默认目标保持率为 `0.85`；答错进入 10 分钟重学，复习间隔最短 10 分钟、最长 365 天。
该模型是个性化排期的初始近似，不承诺保证记忆。算法版本记录在每题状态和每次决策快照中，后续可迁移到 FSRS。

`GET /api/v1/reviews/due` 使用分钟级 `due_at` 排序并返回四个评分的预览；`POST /api/v1/reviews` 返回保存后的排期决策，重放同一 `client_id` 会返回首次决策快照。

## 路线图（对应需求构建顺序）

- [x] 骨架：模块边界、账户、题库模型、复习引擎、统计、CLI、测试
- [x] corpus 功能：题目增删改查、预览区确认、分类树、JSON 批量导入（R-corpus-05）
- [x] agent：JSON 题库维护 CLI 与 Agent Skill（账号隔离、查重、导入导出）
- [x] session：React PWA 复习端（打开即答、自评四档、计时、5 层视觉、离线 App Shell、按分类刷题）
- [x] data：每日自动备份 + 一键导出/再导入（可重放去重）+ 数据清空（R-data-01~05）
- [x] growth：热力图 + 分类掌握度 + 薄弱分类一键去刷（R-growth-01~04）
- [ ] capture：Markdown 目录 → 标准导入包（等项目完整后再做）
- [ ] generate：材料 → 客观题 → 校验 → 预览区（依赖 capture）
- [ ] 离线题包：未来 N 日题目预下载、离线回写（R-api-06、R-session-08）
- [x] anki：`.apkg` 与 TSV 导入、牌组层级映射和学习进度迁移
- [x] agent-runtime B1–B2：共享维护层、agent runtime 表、模型网关、Run 队列/worker、会话与 SSE API
- [ ] agent-runtime B3–B4：Console 对话与任务中心、题库工具与审批闭环
- [ ] mcp：智能体接入，排在核心内容闭环之后
