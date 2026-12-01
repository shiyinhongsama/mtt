# Agent 题库 CLI 与 Skill 实施计划

**Goal:** 交付 Agent 可安全调用的题库维护 CLI 和可发现 Skill。

**Architecture:** `mtt.agent` 是 Typer 适配层；`corpus` 提供共享请求模型、完整性校验与导入导出实现。Skill 只编排 CLI，不直接访问数据库。

### Task 1: 共享题目请求模型

- [x] 将题库/题目请求模型移到 `corpus/schemas.py`，FastAPI 与 Agent CLI 共用。
- [x] 运行现有题库 API 测试。

### Task 2: Agent CLI

- [x] 实现 owner 解析、JSON 成功/错误协议、题库和题目维护命令。
- [x] 实现事务化导入及 JSON/CSV 原始导出。
- [x] 用真实 Typer 入口 + 临时 SQLite 覆盖账号隔离、查重、修改、状态和导入导出。

### Task 3: Agent Skill

- [x] 创建模型可发现的 `skills/mtt-question-bank/SKILL.md`。
- [x] 将详细命令、字段和输出契约放入 `references/cli.md`。
- [x] 覆盖出题查重、审题入队、维护暂停、导入报告和导出验收流程。

### Task 4: 交付验证

- [x] `uv run --frozen pytest -q` 全部通过（95 项）。
- [x] 在 Docker 服务中实际执行 banks/search/export smoke test。
- [x] 更新 README、命令帮助与路线图；检查无凭证或数据产物进入 Git。
