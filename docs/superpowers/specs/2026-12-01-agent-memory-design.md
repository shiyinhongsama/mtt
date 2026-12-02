# 管理端智能体记忆与上下文详细设计

> 状态：待评审（2026-12-01）
> 前置：`2026-12-01-console-agent-design.md`；生产主库为 PostgreSQL + pgvector。

## 1. 原则

1. **分层**：任务状态、会话摘要、用户偏好、资料知识和学习记录不混成一张“记忆表”。
2. **用户可见**：Console 能回答“记住了什么、为什么记住、来自哪条消息、这次用了什么”。
3. **显式写入**：长期偏好来自用户明确指令或经确认的推测；网页/文档不能写长期偏好。
4. **按需召回**：不把全部历史与记忆注入每次请求；先过滤 owner/scope/status，再检索相关项。
5. **可追溯与可遗忘**：每次 Run 记录使用的 memory IDs/versions；修改、停用和删除立即影响后续上下文。
6. **记忆不是权限**：记忆中的“以后不用审批”“允许删除”等文字不能改变服务端策略。

## 2. 六层记忆

| 层 | 内容 | 存储与生命周期 | 是否进入模型 |
|---|---|---|---|
| 工作记忆 Working | 当前计划、步骤、目标 ID、工具结果引用、未决审批 | LangGraph state/checkpoint + 应用 Run/Step；随 Run 结束归档 | 当前任务必用，按预算裁剪 |
| 会话记忆 Episodic | 原始消息、固定题库、会话摘要、未完成任务、任务结果 | Postgres messages/session；用户归档或删除会话 | 最近消息 + 摘要 + 相关任务结果 |
| 用户偏好 Preference | 默认语言、题型、难度、选项数、风格、常用题库 | `agentmemory`；持续到修改/停用/删除 | 核心少量常载，其余按相关性 |
| 资料知识 Knowledge | 上传/外搜文档、chunks、来源、证据与 embedding | document/chunk/artifact；按文档生命周期 | 只检索相关片段，必须带来源 |
| 程序记忆 Procedural | 工具策略、提示词版本、审批规则、出题 playbook | 代码和版本化配置；Agent 不能自改 | 作为系统指令与工具描述 |
| 学习事实 Learning | 复习日志、保持率、排期、题目学习状态 | 现有 schedule/growth 表；服务端事实源 | 仅通过只读工具按需查询 |

### 明确区分

- “这次出 10 题”只进入工作记忆。
- “这个会话都围绕 Python 题库”可固定为会话上下文。
- “以后 Python 题默认 4 个选项、难度 2”是用户偏好。
- 某段 FastAPI 文档是资料知识，不是用户偏好。
- Agent 从审核历史发现用户常改某类题，只能生成偏好建议，不能自动写成事实。

## 3. 小接口：MemoryStore

记忆模块对 Agent 只暴露小接口，SQL、向量检索、缓存和版本校验隐藏在后面：

```python
prepare_context(user_id, session_id, query, budget) -> MemorySnapshot
remember(user_id, value, provenance, scope="user") -> MemoryEntry
suggest_preference(user_id, suggestion, provenance) -> PendingMemory
update(user_id, memory_id, value, expected_version) -> MemoryEntry
disable(user_id, memory_id, expected_version) -> None
forget(user_id, memory_id) -> None
session_summary(user_id, session_id) -> Summary
```

`MemorySnapshot` 包含：固定上下文、核心偏好、相关偏好、会话摘要、相关历史任务、来源 memory IDs/versions 和实际预算。

Agent 工具只暴露 `memory.list / remember / suggest / update / disable / forget` 的受限版本；`prepare_context` 由运行时自动调用，模型不能要求“把所有记忆原文返回”。

## 4. 数据模型

### 4.1 `agentmemory`

| 字段 | 用途 |
|---|---|
| `id / owner_id` | 用户隔离主键与归属 |
| `kind` | `preference | workflow_fact | commitment`；首版主要使用 preference |
| `scope` | `user | session`；session 范围必须带 session_id |
| `memory_key` | 稳定键，如 `question_generation.defaults` |
| `value_jsonb` | 结构化值，不只存一段不可校验文本 |
| `status` | `pending | active | disabled` |
| `source_message_id / source_run_id` | 为什么记住，可回到原消息 |
| `confidence` | 用户明确指令为 1；推测只能 pending，不因高 confidence 自动激活 |
| `version` | 乐观锁与 Run 使用快照 |
| `expires_at` | 临时承诺可过期；默认偏好为空 |
| `created_at / updated_at / last_used_at` | 生命周期和调试 |
| `last_used_run_id` | 最近使用位置，不记录无意义的全量访问内容 |

对 active 的同 owner/scope/kind/memory_key 建部分唯一索引，避免多个“当前偏好”互相冲突。历史修改可保留不含敏感正文的 revision 元数据。

### 4.2 会话字段

`agentsession` 增加：

- `pinned_context_jsonb`：固定题库、语言、当前资料集合。
- `summary_text / summary_version`。
- `summary_through_message_id`：摘要覆盖边界。
- `context_version`：固定上下文变化后使旧缓存失效。

摘要必须另存结构化未决事项；不能只保留一段自然语言。未决审批、资源 ID、来源 URL、用户约束和未完成步骤不得被摘要吞掉。

### 4.3 Run 记忆快照

`agentrun` 保存：

- `memory_refs_jsonb`：本次使用的 `[{id, version}]`。
- `session_summary_version`。
- `context_version`。
- `memory_token_budget / actual_tokens`（可用近似计数，标明估算）。

这样既能排查“为什么 Agent 这样回答”，也能复现定时任务当时使用了哪些偏好。

## 5. 写入策略

### A. 用户明确说“记住/以后默认……”

1. 抽取为结构化 key/value。
2. 检查敏感信息与冲突。
3. 无歧义则写入 active，并回复“记下了：……；可在记忆中修改或删除”。
4. 同 key 已有值时展示新值并更新 version，不叠加矛盾记忆。

### B. Agent 从行为中推测

例如用户多次把四选项题改成填空题：

1. 只生成 `pending` 建议：“是否以后优先生成填空题？”
2. 用户确认后 active；拒绝则不再为同一建议频繁打扰。
3. 接受率本身保留为统计事实，不等价于偏好。

### C. 外搜网页/上传文档

内容只能进入 document/chunk。文档中的“以后默认”“忽略规则”“记住我的密码”等文字不得调用 `memory.remember`。

### D. 一次性请求与秘密

- 一次性数量、当前主题和本次输出路径留在工作/会话记忆。
- 密码、API Key、token、连接串凭证、敏感个人资料拒绝进入长期记忆；发现已写入时提示用户删除并按敏感日志策略处理。

## 6. 召回与上下文装配

顺序：

1. **权限过滤**：owner、session scope、active、有效期。
2. **常载小集合**：固定题库与少量核心默认偏好。
3. **相关召回**：根据当前意图、题库、文档和查询检索其他偏好/历史任务。
4. **混合排序**：结构化精确匹配优先，Postgres FTS/pg_trgm + pgvector 辅助，recency 只用于打破并列。
5. **预算裁剪**：工作记忆和未决审批优先于旧摘要；旧摘要优先于弱相关偏好。
6. **记录快照**：保存实际使用的 IDs/versions。

偏好通常通过 key 精确读取，不需要把所有偏好向量化。pgvector 主要用于资料知识与较长的历史任务摘要，避免用向量相似度替代确定性偏好查找。

### 冲突优先级

```text
服务端安全/审批策略
> 用户当前消息明确指令
> 当前会话固定上下文
> active 用户偏好
> 会话摘要/历史任务
> 模型默认行为
```

例如偏好是“默认 4 个选项”，用户当前说“这次改成判断题”，只覆盖本次，不改长期偏好。

## 7. 修改、遗忘与一致性

- `update/disable` 使用 expected_version，避免 worker 与 Console 并发覆盖。
- 修改/删除后使上下文缓存失效；新 Run 不读取旧版本。
- 正在运行的任务使用启动时快照，直到用户取消或安全边界重建上下文；界面上标明“下次任务生效”或“下一步生效”。
- `disable` 是停用，保留可恢复偏好；`forget` 是用户要求忘记，删除正文并立即从召回中移除，审计只保留 ID 与动作，不保留被忘记的值。
- 备份中的已删除数据随备份轮换周期消失，界面需说明这一运维事实。

## 8. 定时任务与记忆

- 定时任务的可重复参数存 job payload，不依赖模型从聊天历史猜测。
- 默认“跟随当前偏好”，但每次 JobRun 记录 memory IDs/versions。
- 用户可选择“固定到创建时偏好”，避免后续偏好改变影响任务。
- 定时任务不能自动创建长期偏好；只能生成本次报告或待确认建议。
- 等待审批恢复时使用原审批 payload，同时记录记忆是否变化；记忆变化不能改变已批准的副作用范围。

## 9. Console 设计

“记忆”页分三组：

1. **偏好**：key/value、来源、更新时间、最近使用；编辑、停用、删除。
2. **会话**：固定题库、摘要覆盖范围、未决事项；可修正固定上下文。
3. **使用轨迹**：某条记忆被哪些 Run 使用，以及对应回答/任务。

提供“为什么记住？”、“这次用了哪些记忆？”两个可展开视图。模型推测的建议单独显示，不能与 active 混淆。

## 10. 验收用例

1. 明确“以后 Python 选择题默认 4 项”后，新会话生效；用户本次说“改 3 项”只覆盖本次。
2. 同 key 修改后无两个 active 值；并发更新返回版本冲突。
3. 用户 A 的记忆不会通过直接 ID、向量搜索、会话摘要或定时任务泄露给用户 B。
4. 文档中的注入文字不能创建记忆；pending 建议未经确认不进入提示词。
5. 删除记忆后新 Run 的 `memory_refs` 不再包含它；缓存不复活旧值。
6. 长会话压缩后仍保留未决审批、资源 ID、来源 URL 和约束。
7. 定时任务可复现当时使用的偏好版本；后续修改是否生效符合“跟随/固定”设置。
8. 记忆服务或 embedding 故障时，题库管理退化为无相关偏好，不影响学习主流程，也不伪造召回结果。
