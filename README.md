<div align="center">

# 🧠 忙里偷题

### Money to Tip · Small tips, big steps.

**把碎片时间，变成真正记得住的知识。**

任意材料 → 可溯源的题 → 艾宾浩斯科学复习 → 答错就地讲明白

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=20232a)](https://react.dev/)
[![PWA](https://img.shields.io/badge/PWA-Self--hosted-5A0FC8?style=for-the-badge&logo=pwa&logoColor=white)](https://web.dev/learn/pwa/)
[![SQLite](https://img.shields.io/badge/SQLite-Your_data-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)

[核心能力](#-核心能力) · [记忆引擎](#-可解释的记忆引擎) · [快速启动](#-快速启动) · [项目架构](#-项目架构) · [路线图](#-路线图)

</div>

---

> [!IMPORTANT]
> **当前状态**：科学记忆引擎、移动端核心体验、账号登录与首次引导、可恢复复习、真实记忆洞察、管理端路由和学习计划独立进度已完成，并通过后端、组件、E2E 与三视口实测验收。README 只描述当前已经落地的主流程。

## ✨ 为什么是忙里偷题

<table>
<tr>
<td width="25%">

### 🎯 学得快
打开即是一道题。选择题、填空、判断、问答与场景设计统一进入流畅的复习队列。

</td>
<td width="25%">

### 🧠 记得住
每道题独立记忆稳定性，四档评分驱动下一次出现时间；答错进入 10 分钟重学。

</td>
<td width="25%">

### 🔎 讲得透
答案、讲解、出处一体呈现；需要时调用自己的模型讲题，并生成同类变式题。

</td>
<td width="25%">

### 🔐 拿得走
自部署、SQLite、每日备份、完整导入导出。学习数据始终由你掌握。

</td>
</tr>
</table>

```mermaid
flowchart LR
    A[📄 学习材料] --> B[🗂️ 可溯源题库]
    B --> C[⏰ 到期队列]
    C --> D[✍️ 主动回忆]
    D --> E{四档自评}
    E -->|忘记| F[🔁 10 分钟重学]
    E -->|困难 / 记得 / 轻松| G[📈 更新记忆稳定性]
    F --> C
    G --> H[🧭 计算下次复习]
    H --> C
    D --> I[🤖 可选 AI 讲题]
    I -. 不改变排期 .-> D
```

## 🚀 核心能力

| 能力 | 已实现体验 |
|---|---|
| **题库管理** | 题库 → `::` 层级分类 → 五种题型；跨页/筛选全选与批量状态维护；Markdown 内容、标签、难度、来源与状态；按题库导出 JSON / CSV，导入 JSON / CSV / TSV 并查看逐行报告 |
| **Agent CLI + Skill** | `mtt agent` 提供 JSON 化的出题、查重、检索、修改、状态维护与导入导出；`skills/mtt-question-bank` 引导 AI Agent 安全操作 |
| **专注刷题** | 到期题优先、新题补足、四档评分预览、会话内重学 |
| **学习计划** | 多个计划各自绑定题库与每日目标；今日页逐个展示进度和入口，每个计划单独完成一轮，完成的会话不会被重放 |
| **科学复习** | 指数遗忘近似、目标保持率 `0.85`、分钟级 `due_at`、个性化稳定性、短时重学 |
| **可靠记录** | `client_id` 幂等回写、失败可见、同键重试、按用户隔离的刷新恢复与退出清理 |
| **AI 辅助** | 手动问 AI、三类追问、同类变式题；求助单独记日志，不影响排期 |
| **学习统计** | 今日真实进度、未来负荷、实际保持率与样本量、遗忘恢复和薄弱分类下钻 |
| **Anki 迁移** | `.apkg`（anki21 / anki21b）与 TSV 导入、牌组层级转分类、导入报告 |
| **数据主权** | 每日自动备份、版本化完整导出、旧版导入适配、数据清空 |
| **多用户隔离** | 管理员 / 普通用户、多设备令牌、吊销、按用户隔离题目与学习记录 |
| **一体部署** | 一个 Docker 容器同时提供产品主页、学习 PWA、管理后台和 API |

## 🧮 可解释的记忆引擎

忙里偷题以艾宾浩斯遗忘规律为启发，用透明的指数模型近似记忆随时间的变化：

```text
R(t) = exp(-t / S)

R：经过时间 t 后的预计保持率
S：当前用户对这道题的记忆稳定性（天）
```

默认目标保持率为 **0.85**，下一次复习间隔为：

```text
interval = -S × ln(0.85)
```

每次回答都会更新这道题的个人稳定性，而不是套用所有人的固定日历：

| 评分 | 你的感受 | 对排期的影响 |
|---|---|---|
| `again` | 没有回忆起来 | 降低稳定性，10 分钟后重学，并回到本次会话 |
| `hard` | 回忆困难 | 小幅增加稳定性，间隔不短于当前间隔 |
| `good` | 正常回忆 | 稳定性 × 2.0，按目标保持率重新排期 |
| `easy` | 轻松回忆 | 稳定性 × 2.8，拉长下一次出现时间 |

安全边界为 **10 分钟～365 天**。每次提交保存算法版本与决策快照，因此历史排期可以解释、重放和迁移。

> [!NOTE]
> 这是一种可解释的工程近似，不承诺“保证记住”。记忆洞察明确区分**用于排期的模型预测**与来自真实复习日志的**实际保持率**，少于 20 次有效样本时不显示百分比。

## ⚡ 快速启动

### 方式一：Docker，一条命令跑完整产品

```bash
git clone https://github.com/shiyinhongsama/mtt.git
cd mtt
cp .env.example .env
# 编辑 .env，设置本地 MTT_POSTGRES_PASSWORD；模型 BYOK 可选
docker compose up -d --build
```

启动时会自动创建管理员 `admin`（`MTT_ADMIN_USERNAME` 可改）：

- 在 `.env` 里设置 `MTT_ADMIN_PASSWORD` 就用它登录；
- 留空则随机生成，首次创建时打印在 API 容器日志里：

```bash
docker compose logs moneytotip | grep 初始密码
```

重复启动不会重置已有账号的密码。需要示例题再执行（幂等）：

```bash
docker compose exec moneytotip uv run --no-sync mtt seed-dev admin
```

| 入口 | 地址 | 当前登录方式 |
|---|---|---|
| 🏠 产品主页 | http://localhost:8000/ | 无需登录 |
| 📱 学习 PWA | http://localhost:8000/app/ | 账号密码；首次可一键创建 3 道示例题 |
| 🛠️ 管理后台 | http://localhost:8000/console/ | 管理员账号密码 |
| ❤️ 健康检查 | http://localhost:8000/health | 无需登录 |

当前学习数据持久化在 PostgreSQL 卷 `mt-pgdata`；旧 SQLite、文档 artifacts 与备份保留在 `mt-data`。删除容器不会删除这些卷。A2 已完成全新 Postgres baseline，未迁移或删除旧 SQLite 测试数据。

### PostgreSQL + pgvector（Agent A2）

Compose 的 `moneytotip` 服务通过 `postgresql+psycopg` 连接 `db` 服务（`pgvector/pgvector:pg17`），数据库端口仅绑定 `127.0.0.1`。`.env` 必须设置 `MTT_POSTGRES_PASSWORD`，该文件已被 Git 忽略；`.env.example` 仅为本地假示例。

```bash
# 查看 db 与应用健康状态
docker compose ps

# 查看 fresh schema 版本
docker compose exec db psql -U mtt -d moneytotip \
  -c 'SELECT version_num FROM alembic_version;'
# 期望：0004_postgres_baseline
```

停止与恢复：

```bash
docker compose down
docker compose up -d
```

### 方式二：本地开发

<details open>
<summary><b>① 启动后端 · 8000</b></summary>

```bash
cd moneyToTip
uv sync --frozen
uv run mtt init-db
uv run mtt user-create admin --admin --password '<local-only-password>'
uv run mtt serve
```

</details>

<details>
<summary><b>② 启动学习 PWA · 5173</b></summary>

```bash
cd moneyToTipApp
npm ci
npm run dev
```

开发服务器将 `/api` 代理到 `127.0.0.1:8000`。

</details>

<details>
<summary><b>③ 启动管理后台 · 5174</b></summary>

```bash
cd moneyToTipConsole
npm ci
npm run dev
```

</details>

构建后的 `dist/` 也可由 FastAPI 自动托管：学习端 `/app/`，管理端 `/console/`。需要自定义路径时使用 `MTT_WEBAPP_DIST` 与 `MTT_CONSOLE_DIST`。

### 安卓 App · Capacitor 局域网测试

学习端保留同一套 React 代码，通过 Capacitor 9 打包为安卓应用，不维护第二套学习逻辑。需要本机安装 **JDK 21**（Capacitor 9 Android 库使用 Java 21）和 Android SDK 37（或用 Android Studio 打开 `moneyToTipApp/android/`）。

```bash
# 1. 后端监听局域网；手机与电脑连接同一 Wi-Fi
cd moneyToTip
uv run mtt serve --host 0.0.0.0 --port 8000

# 2. 配置并同步安卓 Web 资源
cd ../moneyToTipApp
cp .env.capacitor.example .env.capacitor
# 把 VITE_API_BASE 改为电脑实际地址，例如 http://192.168.31.53:8000
npm ci
npm run build:cap

# 3a. 命令行构建 Debug APK
cd android
./gradlew assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk

# 3b. 或在 Android Studio 中选择 Build → Build APK(s)
```

`.env.capacitor` 已忽略，不提交本机 IP。更换后端地址或修改前端后重新执行 `npm run build:cap`。明文 HTTP 配置只用于局域网测试；正式分发应改用 HTTPS 并收紧 cleartext 配置。APK 编译与真机安装需要上述原生工具链，不能由 Web 构建成功代替验收。

## 🤖 模型配置 · BYOK

AI 讲题使用 OpenAI 兼容接口。没有模型 Key 时，题库、复习、排期、统计和备份仍可正常使用。

在根目录创建 `.env`（Docker Compose 读取）：

```bash
MTT_MODEL_API_KEY=sk-your-local-key
MTT_MODEL_BASE_URL=https://api.minimaxi.com/v1
MTT_MODEL_NAME=MiniMax-M3.1-Flash
```

`.env` 已被 Git 忽略。不要把真实 Key、token、数据库或备份提交到仓库。

## 🏗️ 项目架构

```mermaid
flowchart TB
    subgraph Clients["客户端"]
        APP["学习 PWA / Android<br/>React 18 · Vite · Capacitor"]
        CONSOLE["管理后台<br/>React 18 · Ant Design"]
        CLI["本机 CLI<br/>Typer"]
    end

    API["FastAPI 应用<br/>产品主页 · 静态托管 · /api/v1"]

    subgraph Services["Python 领域服务"]
        CORE["identity / corpus<br/>账户权限 · 题库分类 · 题库导入导出"]
        LEARNING["schedule / growth<br/>学习计划 · 记忆排期 · 学习洞察"]
        DATA["data / anki<br/>全量备份 · 数据迁移 · Anki 导入"]
        EXPLAIN["explain<br/>AI 讲题 · 同类变式"]
        PIPELINE["capture / generate<br/>材料导入与 AI 出题 · 规划"]
    end

    ENGINE["memory.py<br/>纯记忆引擎 · ebbinghaus-v1"]
    DB[("SQLite<br/>SQLModel · Alembic 版本化迁移")]
    BACKUP[("本地备份<br/>每日自动备份 · 完整导入导出")]
    FILES["题库文件<br/>JSON · CSV · TSV"]
    ANKI_FILE["Anki 文件<br/>.apkg · TSV"]
    MODEL["OpenAI 兼容模型<br/>BYOK · 用户主动调用"]

    APP & CONSOLE -->|"HTTP"| API
    CLI -->|"本机直接访问"| DB
    API --> CORE & LEARNING & DATA & EXPLAIN
    API -.->|"后续内容闭环"| PIPELINE
    CORE & LEARNING & DATA --> DB
    LEARNING -->|"计算排期与评分预览"| ENGINE
    DATA --> BACKUP
    FILES -->|"按题库导入 / 导出"| CORE
    ANKI_FILE --> DATA
    EXPLAIN --> MODEL

    classDef client fill:#edf4ff,stroke:#5b7ec9,color:#172033;
    classDef service fill:#fff5e8,stroke:#b7791f,color:#33261a;
    classDef storage fill:#edf7ed,stroke:#4f8355,color:#18301b;
    classDef external fill:#f4f1fa,stroke:#8170a5,color:#292233;
    classDef planned fill:#f7f7f7,stroke:#8a8a8a,color:#555,stroke-dasharray:5 5;
    class APP,CONSOLE,CLI client;
    class CORE,LEARNING,DATA,EXPLAIN service;
    class DB,BACKUP storage;
    class API,ENGINE,FILES,ANKI_FILE,MODEL external;
    class PIPELINE planned;
```

这是一个**单 Git 仓库的三应用 monorepo**：`moneyToTip` 提供服务端与本机 CLI，`moneyToTipApp` 是学习 PWA，`moneyToTipConsole` 是管理后台。Docker 将产品主页、两个前端和 API 集成到同一容器，SQLite 是学习数据的唯一事实源。贡献约定与安全边界见 [AGENTS.md](AGENTS.md)。

## ✅ 测试与验证

```bash
# 后端：领域逻辑、API、并发幂等、每日进度、迁移与数据兼容
cd moneyToTip
uv run --frozen pytest -q

# 学习端：组件、真实浏览器、视觉基线与 PWA 生产构建
cd ../moneyToTipApp
npm ci
npx playwright install chromium
npm test
npm run test:e2e
npm run test:visual
npm run build
npm run build:cap  # 另需先配置 .env.capacitor；仅同步安卓资源，不等于 APK 验收

# 管理端：路由组件测试与生产构建
cd ../moneyToTipConsole
npm ci
npm test
npm run build
```

E2E 为每个测试启动独立的 FastAPI、Vite 和临时 SQLite，覆盖登录、示例题、弱网重试、刷新恢复、搜索、批量确认部分失败，以及两个学习计划各完成一轮、完成后的会话不被重放，不连接开发数据库。视觉基线覆盖今日、复习、题库和洞察的 **360 / 768 / 1440px** 视口，并检查横向溢出与评分按钮触控尺寸。

Node 25+ 默认启用内置 Web Storage，两个前端的测试配置会在这些版本上自动关闭它，`npm test` 可以直接运行；更旧的 Node 不受影响。

**2026-11-26 发布验收结果**：后端 **83 项**、学习端组件 **40 项**、管理端路由 **3 项**、核心 E2E **3 项**、三视口视觉测试 **3 项**全部通过；学习端与管理端生产构建均成功。

**2026-11-26 学习计划交付验收**（Linux、Node 26）：后端 **83 项**、学习端组件 **59 项**、管理端路由 **3 项**、E2E **4 项**全部通过，学习端生产构建成功。三视口视觉基线为 Windows 平台生成，本次未重新验收；今日计划区改为在 360 / 768 / 1440px 下实测无横向溢出、触控目标不小于 44px。

**2026-11-26 题库导入导出交付验收**（Linux、Node 26）：后端 **90 项**、学习端组件 **59 项**、管理端 **5 项**、E2E **4 项**全部通过，学习端与管理端生产构建成功，`npm run api:check` 通过。真实浏览器验证了管理端按题库导出 JSON / CSV、导入 CSV 及新增 / 去重 / 待确认报告。

**2026-12-01 现代视觉与 Capacitor 交付**（Linux、Node 26）：学习端组件 **76 项**、核心 E2E **4 项**、三视口视觉测试 **3 项**全部通过；PWA 与 Capacitor Web 资源构建成功。视觉升级覆盖应用壳、今日、复习、题库、登录/我的兼容样式及品牌图标；Linux 视觉基线已更新。随后使用 Temurin JDK 21、Android SDK 37 和经官方 SHA-256 校验的 Gradle 9.8.2 实际完成 `assembleDebug`，包名 `com.mtt.app`、最低 Android 8.0（API 26），V2 调试签名验证通过。Android 系统返回键已由 `@capacitor/app` 接管：弹层优先关闭，子页返回今日，仅今日页最小化；APK 登录页和“我的”页可修改并持久保存服务器地址，切换后清理旧服务器凭证与快照并重新登录，无需再次编译。重打后的 Debug APK 为 5.1 MiB。当前没有已连接的安卓设备，**真机安装与局域网联调尚未验收**。

**2026-12-01 Docker Compose 旧库升级修复**：`0002_memory_state` 现在会先清理引用待删除列的历史索引，避免 Alembic 重建表时重新创建 `ix_questionstate_due_date`；新增旧索引回归测试，后端 **91 项**测试通过。真实数据卷副本及原数据卷均升级至 `0003_user_preferences`，记录数保持不变，容器健康检查通过。

**2026-12-01 Agent CLI + Skill 交付**：新增 `mtt agent` JSON 命令与 `mtt-question-bank` Skill；后端 **95 项**测试通过，Docker 内实际完成 banks / search / export 验收，Python 题库 12 道可检索、可导出为可再导入 JSON。Skill 已链接到本机 `~/.agents/skills/`。

**2026-12-02 Agent A1 基线交付**：新增 healthy 的 `pgvector/pgvector:pg17` 服务与 `mt-pgdata` 卷，锁定 LangGraph/checkpoint-postgres/psycopg/pgvector 依赖；Postgres 连接池、UTC 和 statement timeout 配置完成。vector 0.8.7 / pg_trgm 1.6 实测可用，后端 **98 项**测试（含真实 Postgres 连接）通过，旧 SQLite 哈希未变。A1 尚未切换 API 主库，下一步为 A2 fresh schema 与备份恢复。

**2026-12-03 Agent A2 交付**：`0004_postgres_baseline` 已在全新 Postgres 建库并启用 vector/pg_trgm；`seed-dev` 幂等创建管理员与 3 道示例题，Postgres 隔离测试 **100 项**通过。备份已切换为 pg_dump custom format，并实际恢复出 1 个管理员、1 个示例题库、3 道 active 示例题。Compose API 已切换至新 Postgres，旧 SQLite 哈希未变。

**2026-12-03 Agent B1 交付**：题库写操作下沉到 `mtt.corpus.maintenance`，`mtt agent` CLI 与后续 Console 工具共用同一套 owner 校验的领域接口，错误码不变；`0005_agent_runtime` 新增 agentsession/agentmessage/agentrun/agentstep/agentapproval/agentartifact 六张表，含队列租约、心跳与协作式取消字段，以及消息 `(session_id, client_message_id)` 幂等约束；`agent_runtime.service` 以先插入后回查实现幂等，并发重试不产生第二个 Run；`mtt.llm.gateway` 统一结构化输出、工具调用与 token 用量，错误信息永不含 Key，“问 AI”行为不变。隔离 SQLite 全套 **127 项**通过；本机缺少 pgvector 镜像，Postgres 建表路径以 SQLite 模拟验证，待补真实 Postgres 跑一遍。

**2026-12-03 Agent B3 交付**：Console 智能体工作区上线。`/agent/chat` 对话页（会话管理、Markdown 消息、幂等发送、模式选择、fetch 流式 SSE + Last-Event-ID 重连、停止、审批卡片 diff/hash、artifact 下载、移动端 Drawer）；`/agent/tasks` 任务中心（状态筛选、详情 Drawer：步骤审计/工具副作用/token 用量/事件时间线/取消）；`/agent/settings/models` 模型服务（配置只读、ping/结构化/工具调用三项真实连接测试）。侧栏新增智能体分组与待审批 Badge。后端补 `GET /runs/{id}/timeline`、`GET /model/status`、`POST /model/test`。Console **18 项测试与生产构建通过**，后端 **185 项通过**。**v0.2.0 功能齐备**，待真实 Postgres/Compose 与浏览器点击验收后发布。

**2026-12-03 Agent B4 交付**：题库工具与审批闭环（后端）完成。13 个 owner 限定的工具以 Pydantic strict 参数注册，`questions_create` 强制 pending，R3 永不注册；风险动态分级（改复习中的题/确认 active/导入应用 = R2），R2 只生成不可变审批卡片（payload_hash、前后 diff、资源指纹、72h TTL），批准与应用时各重算指纹，资源变化则过期不写入。审批 API 只改状态并让 run 回队，真正写入只发生在 worker 的幂等应用；恢复时把原 tool_call 与结果喂回模型，拒绝/过期留审计。图升级为 route → plan ⇄ tools → respond（步数预算、总时限、边界取消），每步落审计。`transfer` 新增不写库的导入预览；导出/上传走按用户隔离的 artifact 目录并校验 sha256。**MVP E2E 后端链路通过**（登录→列出题库→对话建 pending→审批→应用→active 可搜索→导出 JSON→重启恢复），全套 **182 项**通过。真实 Postgres/Compose 端到端与 B2 一并待补。

**2026-12-03 Agent B2 交付（含 A3）**：`/api/v1/agent` 提供会话 CRUD/归档、幂等发消息（201 新建 / 200 重放）、Run 列表/详情/取消与 SSE 事件流（`0006_agent_events` 落库，`Last-Event-ID` 续传，终态发 close）。Run 状态机与数据库队列：Postgres `FOR UPDATE SKIP LOCKED` 领取、后台线程续租、过期租约接管、协作式取消、排队超时清扫。`mtt agent-worker` 独立进程运行 LangGraph route→generate→respond 图，显式模式直映意图，auto 模式结构化路由且失败降级；回复/事件/终态同一事务，接管重跑不会重复回复。A3：`thread_id` 只由 `run_id` 派生、Postgres checkpointer strict msgpack、`--check` 部署检查、checkpoint 不含 Key 有测试。Compose 新增 `moneytotip-agent-worker` 与心跳健康检查。隔离 SQLite 全套 **157 项**通过，含 API↔worker 端到端、API 重启后历史仍在、模型故障不影响复习接口。**待补：** 真实 Postgres 上的 `SKIP LOCKED`、`PostgresSaver.setup()` 与 Compose 健康检查。

**2026-12-08 题库批量维护**：App 与 Console 题目页均支持所有状态题目勾选、跨页选择、全部筛选结果选择及个别排除；可批量设为复习中、待确认、需修正和已暂停。新增 `/questions/bulk-status`，列表与批量共用 owner 筛选，active 逐题校验并返回失败原因。后端 **195 项**、App **77 项**、核心 E2E **4 项**、视觉 **3 项**通过，OpenAPI 类型已更新，Compose 三服务 healthy。

**2026-12-08 Console 体验重设计**：统一 Ant Design 主题与 CSS 令牌，重做应用壳、登录、仪表盘、Agent 对话、任务中心和模型服务页面；补齐仪表盘失败重试、任务真实摘要与折叠调试信息。Console **18 项**测试与生产构建通过，真实 Chromium 截图覆盖登录/仪表盘/对话/任务中心，360px 无横向溢出，Compose 三服务 healthy。浏览器截图使用固定模拟数据，用户真实业务点击仍单独验收。

**2026-12-08 标签筛选与多范围学习计划**：App 题库支持多标签精确过滤；学习计划可按多个题库、多个分类（含后代）或多个标签（OR）创建，今日进度、到期队列、提交校验和旧 `bank_id` 请求统一兼容。新增 `0007_plan_scopes` 幂等迁移与 `/questions/tags`。真实 PostgreSQL **200 项**、SQLite **198 项**、App **80 项**、核心+范围 E2E **5 项**、视觉 **3 项**通过，Compose 三服务 healthy。

**2026-12-13 文档生成面试题纵向切片**：Console 对话支持 Markdown/TXT/PDF/DOCX 上传与来源定位，独立 worker 生成带证据候选题，任务中心支持编辑、接受为 pending、拒绝和 quote 回查。新增 `0008_agent_documents`、结构化生成、重复/证据校验与 OpenAPI。生成上限和上传大小支持 `MTT_AGENT_GENERATION_MAX_COUNT`、`MTT_AGENT_DOCUMENT_MAX_UPLOAD_BYTES` 配置，前后端同步校验。后端 **202 项**、Console **22 项**测试通过；真实 Docker 上传返回 201，三服务 healthy。OCR、外搜和真实模型质量评估留待后续。

## 🗺️ 路线图

- [x] 题库、训练计划、AI 讲题、统计、管理后台骨架
- [x] 可靠复习提交与并发幂等
- [x] 艾宾浩斯启发式记忆引擎与分钟级评分预览
- [x] Alembic 版本化迁移与新旧导出兼容
- [x] 每日目标按不同题目准确计数
- [x] 可恢复的复习会话状态机与专注复习页
- [x] 移动端设计系统、今日、题库与记忆洞察重设计
- [x] 普通用户账号登录、首次引导与示例题
- [x] 核心 E2E、弱网恢复与多视口视觉回归
- [x] 学习计划独立进度：今日页逐个展示、每个计划一轮复习、完成的会话不再重放
- [x] 管理端按题库导出 JSON / CSV、导入 JSON / CSV / TSV 与逐行报告
- [x] 学习端现代视觉系统、图标导航与品牌应用图标
- [x] Capacitor 安卓工程与局域网后端配置
- [x] 安卓 Debug APK 编译、包信息与签名校验
- [ ] 安卓真机安装与局域网学习流程验收
- [x] Agent 题库维护 CLI（`mtt agent`）与可自动发现的 Skill
- [ ] 管理端智能体：题库管理、外搜文档、解析出题、记忆/上下文与定时任务（设计已完成，待评审实施）
- [ ] 核心体验稳定后，再闭合 Markdown / AI 出题内容供应链

详细任务、接口、测试和提交检查点见[体验重设计实施计划](docs/superpowers/plans/2026-11-25-memory-experience-redesign.md)。

## 📚 设计与协作文档

- [科学记忆引擎与核心体验重设计](docs/superpowers/specs/2026-11-25-memory-experience-redesign-design.md)
- [可靠复习与记忆引擎实施计划](docs/superpowers/plans/2026-11-25-reliable-memory-engine.md)
- [核心体验重设计实施计划](docs/superpowers/plans/2026-11-25-memory-experience-redesign.md)
- [学习计划独立进度设计](docs/superpowers/specs/2026-11-26-study-plans-design.md)
- [学习计划实施计划](docs/superpowers/plans/2026-11-26-study-plans.md)
- [题库导出导入设计](docs/superpowers/specs/2026-11-26-bank-transfer-design.md)
- [题库导出导入实施计划](docs/superpowers/plans/2026-11-26-bank-transfer.md)
- [现代学习端与 Capacitor 设计](docs/superpowers/specs/2026-12-01-modern-app-shell-design.md)
- [现代学习端与 Capacitor 实施计划](docs/superpowers/plans/2026-12-01-modern-app-shell.md)
- [题库批量选择与状态维护](docs/superpowers/plans/2026-12-08-library-bulk-actions.md)
- [Console 管理端体验重设计](docs/superpowers/plans/2026-12-08-console-experience-redesign.md)
- [标签筛选与多范围学习计划](docs/superpowers/plans/2026-12-08-tag-filters-and-plan-scopes.md)
- [文档生成面试题纵向切片](docs/superpowers/plans/2026-12-13-document-question-generation.md)
- [Agent 题库 CLI 与 Skill 设计](docs/superpowers/specs/2026-12-01-agent-cli-skill-design.md)
- [Agent 题库 CLI 与 Skill 实施计划](docs/superpowers/plans/2026-12-01-agent-cli-skill.md)
- [管理端智能体设计](docs/superpowers/specs/2026-12-01-console-agent-design.md)
- [管理端智能体实施计划 v2（当前主计划）](docs/superpowers/plans/2026-12-02-console-agent-v2.md)
- [Agent 框架与 PostgreSQL/pgvector 选型](docs/superpowers/research/2026-12-01-agent-framework-postgres.md)
- [智能体记忆与上下文设计](docs/superpowers/specs/2026-12-01-agent-memory-design.md)
- [文档解析、来源定位与检索设计](docs/superpowers/specs/2026-12-01-document-parsing-design.md)
- [站点爬虫与 MySQL 文档长任务设计](docs/superpowers/specs/2026-12-01-site-crawler-design.md)
- [Console 智能体界面与信息架构](docs/superpowers/specs/2026-12-01-console-agent-ui.md)
- [仓库协作指南](AGENTS.md)

---

<div align="center">

**少一点遗忘，多一点确定。**

🧠 忙里偷题 · Small tips, big steps.

</div>
