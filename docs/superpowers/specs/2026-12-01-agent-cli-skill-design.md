# Agent 题库 CLI 与 Skill 设计

> 状态：已实现并完成 95 项后端测试及 Docker banks/search/export 验收（2026-12-01）

## 目标

让 AI Agent 通过受控命令完成题库列表/创建、题目查重/检索/读取/新增/修改/状态维护，以及题库导入导出。CLI 与 Skill 共用现有 `corpus` 领域模型、完整性校验和事务化导入，不直接暴露 SQL，不复制学习排期逻辑。

## 接口

统一入口：`uv run mtt agent --owner <username> <command>`；也可用 `MTT_OWNER` 固定账号。省略账号时沿用现有 CLI 的第一个管理员规则。Docker 中使用 `docker compose exec -T moneytotip uv run --no-sync mtt agent ...`。

- `banks`：题库与有效题目数。
- `bank-create --name ... [--description ...]`：创建题库，同名冲突失败。
- `search [--q ...] [--bank-id ...] [--status ...] [--limit ...] [--offset ...]`：检索题面、答案、来源和标签。
- `get <id>`：读取单题。
- `create --input <json|->`：新增题，默认 pending；按题库 + 题面 + 答案查重。
- `update <id> --input <json|->`：部分更新；沿用内容完整性校验。
- `set-status <id> <pending|active|flagged|suspended>`：维护状态；active 必须通过校验。
- `import <bank-id> --input <json|csv|tsv|txt>`：使用事务化导入模块，保留逐行错误、待修正和去重报告。
- `export <bank-id> --format json|csv [--output path]`：导出内容，不包含学习历史；stdout 为原始可再导入文档。

除原始导出外，成功输出为 `{ok, owner, result}`；失败向 stderr 输出 `{ok:false,error:{code,message}}` 并非零退出。JSON 输入支持 `-` 表示 stdin。未知字段、他人资源、无效状态与无效题目均明确失败。

## 安全与学习语义

- 所有查询和写入绑定 owner；不输出 API token 或密码。
- Agent 不提供物理删除。已有学习记录的题使用 suspended，历史保持可关联。
- 新题默认 pending；只有用户要求直接入队或明确确认后才设 active。
- 导入完成必须核对 `invalid`、`needs_review`、`duplicates` 和 `created`，不得只凭退出码声称全部有效。
- 导出只搬运题目内容；学习记录和排期不在题库导出中。

## Skill

新增 `skills/mtt-question-bank/SKILL.md`（模型可自动触发），以查重 → 写入 → 回读 → 报告为固定闭环。完整命令和 JSON 字段放入 `references/cli.md` 按需加载。Skill 不改变 Agent 的凭证管理，不要求把凭证写入对话。

## 验收

通过 Typer 实际命令入口和临时 SQLite 验证：账号隔离、查重、CRUD 闭环、状态校验、导入报告、JSON/CSV 导出及再导入兼容；运行完整后端测试与 CLI smoke test。
