---
name: mtt-question-bank
description: Maintain MoneyToTip question banks with the mtt agent CLI. Use when asked to author, deduplicate, search, inspect, edit, confirm, pause, import, or export questions or question banks.
---

# MoneyToTip 题库维护

通过 `mtt agent` 完成操作。不要直接写 SQLite、调用需要 token 的 API，或把密码/token 放进对话与文件。

## 准备

在仓库根目录确认运行方式：

- 本机 Python：`cd moneyToTip`，命令前缀为 `uv run --frozen mtt agent`。
- Docker：命令前缀为 `docker compose exec -T moneytotip uv run --no-sync mtt agent`。

写操作前明确目标账号，使用 `MTT_OWNER` 或 `--owner`。不知道账号时询问用户，不依赖默认管理员。详细参数与 JSON 字段见 [references/cli.md](references/cli.md)。

先列出当前账号题库，并保存返回的 bank ID：

```bash
MTT_OWNER=<username> uv run --frozen mtt agent banks
```

## 出题与新增

1. 明确主题、题型、数量和目标题库；用 `search --q <关键词> --bank-id <id>` 查重。
2. 每题只考一个清晰知识点，记录真实来源。选择题答案必须与一个选项完全相等；不能确认的内容不出题。
3. 用 `create --input -` 从 stdin 写入，默认保持 `pending`。一次创建多道题时逐题执行，逐题检查返回 ID。
4. 用 `get <id>` 回读每道题，核对题面、答案、选项、来源、标签、难度和题库。
5. 只有用户要求直接入队或明确确认时，才执行 `set-status <id> active`。否则报告“已保存为待确认”及题目 ID。

完成标准：返回的每个题目 ID 都已回读；账号、题库、内容和状态均已核对。

## 检索与维护

- 先用 `search` 缩小范围，再用 `get` 读取完整题目，避免凭搜索摘要修改。
- `update` 只写需要改变的字段；完成后回读。未知字段和非空校验失败时修正输入，不重复盲试。
- 内容有误用 `flagged`；暂不学习用 `suspended`；修复且确认后用 `active`。
- 有学习历史的题必须保留历史，使用 `suspended`。本接口不提供物理删除，不要绕过它操作数据库。

## 导入

1. 用 `banks` 确认目标题库 ID；文件格式只取 JSON / CSV / TSV / TXT。
2. 执行 `import <bank-id> --input <path>`。
3. 阅读报告中的 `created`、`duplicates`、`invalid`、`needs_review` 和 `by_status`。
4. 有失败或待修正项时如实列出；需要时用 `search --bank-id <id>` 核对实际落库数量。

完成标准：报告中的每一类结果都已处理或告知用户，不能把“命令退出成功”说成“全部题目有效”。

## 导出

用 `export <bank-id> --format json --output <path>` 保存可再导入副本；表格编辑使用 `--format csv`。导出后检查文件存在、非空，JSON 能解析且题目数符合预期。题库导出不包含学习记录或排期；需要完整备份时使用项目现有数据备份功能。

## 报告

最终只报告实际执行结果：账号、题库、题目 ID/数量、状态、导入异常和导出路径。未执行的确认、导入或校验不写成已完成。
