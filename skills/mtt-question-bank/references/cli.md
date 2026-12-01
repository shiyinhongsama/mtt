# `mtt agent` 命令与数据契约

所有命令支持 `--owner <username>` 或环境变量 `MTT_OWNER`。以下示例省略命令前缀；本机为 `uv run --frozen mtt agent`，Docker 为 `docker compose exec -T moneytotip uv run --no-sync mtt agent`。

## 输出

除原始导出外，成功输出：

```json
{"ok": true, "owner": {"id": 1, "username": "owner"}, "result": {}}
```

失败写入 stderr，退出码为 2：

```json
{"ok": false, "error": {"code": "invalid_input", "message": "..."}}
```

常见错误：`owner_not_found`、`bank_not_found`、`question_not_found`、`category_not_found`、`duplicate_bank`、`duplicate_question`、`invalid_input`、`invalid_question`、`invalid_status`、`invalid_format`。

## 题库

```bash
banks
bank-create "Python 基础" --description "基础语法与数据结构"
search --q "列表" --bank-id 3 --status pending --limit 20 --offset 0
export 3 --format json --output ./python-bank.json
export 3 --format csv --output ./python-bank.csv
import 3 --input ./python-bank.json
```

`search` 关键词匹配题面、答案、来源、标签。`limit` 为 1–100。状态为 `pending | active | flagged | suspended`。

`export` 不指定 `--output` 时，stdout 是原始 JSON/CSV，不带成功信封，可直接保存或再导入。指定输出文件后返回文件元数据。

导入报告字段：`created`、`duplicates`、`by_status`、`invalid`、`needs_review`、`truncated`。导入在事务中完成；重复内容跳过，无效行和无法直接入队的内容会明确列出。

## 新增题目

```bash
create --input ./question.json
# 或
create --input - <<'JSON'
{
  "stem": "Python 中 2 ** 3 的结果是什么？",
  "answer": "8",
  "qtype": "choice",
  "options": ["6", "8", "9"],
  "explanation": "** 是幂运算符。",
  "source": "Python 3 教程 · 数字与运算符",
  "tags": ["Python", "运算符"],
  "difficulty": 1,
  "bank_id": 3,
  "category_id": null,
  "status": "pending"
}
JSON
```

字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `stem` / `answer` | string | 必填；题面与标准答案 |
| `qtype` | string | `choice` / `blank` / `judge` / `qa` / `scenario`，默认 choice |
| `options` | string[] | 选择题使用；答案必须完全匹配一个选项 |
| `explanation` / `source` | string | 讲解与真实来源；进入 active 前 source 不能为空 |
| `tags` | string[] | 检索标签 |
| `difficulty` | integer | 1–5，默认 3 |
| `bank_id` | integer/null | 必须属于 owner；省略进入默认题库 |
| `category_id` | integer/null | 必须属于 owner |
| `status` | string | 默认 pending；active 必须通过完整性校验 |

同题库中相同题面和答案返回 `duplicate_question`，不会重复新增。

## 读取、修改与状态

```bash
get 42
update 42 --input ./patch.json
update 42 --input - <<'JSON'
{"explanation": "补充后的讲解", "difficulty": 2}
JSON
set-status 42 active
set-status 42 flagged
set-status 42 suspended
set-status 42 pending
```

`update` 支持 `QuestionCreate` 中除 `status` 外的字段，只更新显式提供的字段；空对象与未知字段会失败。状态变更使用 `set-status`，不要通过 `update` 修改。

`active` 校验：题面和答案非空、来源非空；选择题至少两个有效选项，且答案是有效选项之一。失败时原状态保持不变。

## 安装 Skill

将仓库中的 `skills/mtt-question-bank` 链接到 Agent 的技能目录，例如：

```bash
mkdir -p ~/.agents/skills
ln -s "$(pwd)/skills/mtt-question-bank" ~/.agents/skills/mtt-question-bank
```

在仓库根目录执行上述链接命令。安装后由支持 Agent Skills 的客户端重新发现技能。
