# 站点级爬虫与长任务设计：以 MySQL 官方文档建题库为例

> 状态：待评审（2026-12-01）
> 关联：Console Agent、Document IR、候选题生成、Postgres worker 与定时任务设计。

## 1. 目标

支持用户对 Agent 说：

> “看一下 MySQL 官方文档，然后给我构建一个 MySQL 题库。”

系统将其拆解为**范围确认 → 站点爬取 → 文档解析 → 主题覆盖规划 → 候选题生成 → 人工审核入队**。爬取和生成都是可恢复长任务，退出聊天、刷新 Console 或重启 worker 不应丢失已完成结果。

首版目标是文档站点的有限范围抓取，不是互联网通用爬虫、搜索引擎、全网镜像或绕过访问控制。

## 2. MySQL 示例执行计划

用户未指定版本、题量和范围时，Agent 先给计划并最多问一个组合澄清问题：

```text
目标：MySQL 官方文档
需确认：版本（如 8.0 / 8.4）、题量、题型和重点章节
默认建议：最新稳定文档由用户确认后使用；30 道待确认题；选择/判断/填空混合
爬取范围：仅 dev.mysql.com 下对应版本的 MySQL Reference Manual 路径
预算：最多 200 页、3 层链接、静态优先、低并发
产出：MySQL 题库 + 文档集合 + 带来源的候选题，不直接 active
```

用户确认后创建父 Run 和子任务。若只想了解某一个主题，优先抓取相关章节，不默认爬完整手册。

## 3. 两种任务模式

| 模式 | 适用 | 实现 |
|---|---|---|
| `fetch_url` | 单页或少数明确 URL | 现有 HTTPX 抓取 + Document Parser |
| `site_crawl` | 官方手册、文档目录、同路径多页 | Scrapy 子进程 + DB 状态 + 持久化 frontier + Console 进度 |

Scrapy 只在独立 crawler worker 中运行，不嵌入 Uvicorn/LangGraph 事件循环。启用 robots 遵守、自动节流和持久化任务目录；业务状态仍写 PostgreSQL，Scrapy 内部状态不是题库/任务事实源。

Playwright 仅作为静态抓取正文不足时的可选渲染器，不能代替爬虫调度、去重、限流和恢复。

官方参考：

- Scrapy settings / `ROBOTSTXT_OBEY`：https://docs.scrapy.org/en/latest/topics/settings.html
- AutoThrottle：https://docs.scrapy.org/en/latest/topics/autothrottle.html
- Jobs / 持久化与恢复：https://docs.scrapy.org/en/latest/topics/jobs.html

## 4. 范围与爬取计划

每个 CrawlJob 必须先生成不可变计划：

```json
{
  "seed_urls": ["https://dev.mysql.com/doc/refman/8.4/en/"],
  "allowed_hosts": ["dev.mysql.com"],
  "allowed_path_prefixes": ["/doc/refman/8.4/en/"],
  "include_patterns": [],
  "exclude_patterns": ["download", "login"],
  "max_pages": 200,
  "max_depth": 3,
  "max_total_bytes": 314572800,
  "concurrency_per_host": 2,
  "respect_robots": true,
  "render_mode": "static_first",
  "parser_profile": "mysql_manual_v1"
}
```

具体版本、路径和预算由用户确认，不把示例值硬编码为所有任务默认值。

范围规则：

- seed、重定向、每个新链接和浏览器网络请求都重新检查 host/path 与公网地址。
- 官方搜索结果只作 seed 线索；域名和手册版本需用户确认，不能由模型凭记忆认定。
- MySQL 官方站外的 Oracle 链接不自动扩域；需要时单独增加 host/path 并确认。
- 规范化 fragment、追踪参数和重复斜杠；保留有内容意义的 query，防止 calendar/facet/session URL 爆炸。
- 优先 TOC、上一页/下一页和手册内导航；外部链接、下载、账户、评论和无关区域不进入 frontier。
- robots.txt 不允许时停止相应范围，提供“用户下载后上传”或“更换允许来源”方案，不尝试绕过。

## 5. 数据模型

### `agentcrawljob`

- owner、parent_run_id、名称和计划 JSONB + `plan_hash`
- 状态：`queued/running/paused/waiting_approval/succeeded/partial/failed/cancelled`
- 当前阶段：discovery/fetch/parse/index/generate/done
- 页面/字节预算、已处理计数和进度计数器
- Scrapy job key、worker 心跳、租约和错误摘要
- 目标 DocumentSet、GenerationRun 和结果报告
- 创建、开始、结束时间

### `agentcrawlpage`

- `job_id / canonical_url / url_hash / depth / parent_page_id`
- 状态：`discovered/fetching/fetched/parsed/skipped/failed`
- HTTP 状态、attempts、next_retry_at、错误分类
- `etag / last_modified / fetched_at`
- `raw_artifact_id / content_sha256 / document_version_id`
- 解析质量、跳过原因和耗时

唯一约束：`(job_id, url_hash)`；同 URL 不重复入队。内容 hash 用于不同 URL 的重复正文识别。

### DocumentSet

一个手册任务对应逻辑文档集合，例如“MySQL 8.4 Reference Manual”。每个页面仍是独立 Document/DocumentVersion，并带 crawl job/page ID。题库候选同时引用手册集合、具体页面和 Block locator。

## 6. 长任务状态机

```text
plan_draft → queued → running ⇄ paused
                     ├→ partial
                     ├→ failed
                     ├→ cancelled
                     └→ succeeded
```

`partial` 表示产生了部分可用结果，但有预算耗尽、失败页或解析警告；不能包装成“完整阅读了官方文档”。

阶段：

1. **Discover**：读取 robots、TOC/导航和 seed，持续规范化入队。
2. **Fetch**：限流并发抓取，保存原始响应与 HTTP 元数据。
3. **Parse**：复用 Document IR，页面独立提交解析版本。
4. **Index**：FTS/trigram/可选向量，发布可检索版本。
5. **Generate**：按主题配额生成候选；可单独重试，不必重爬。
6. **Done**：输出覆盖、失败、候选和审核报告。

每页完成后提交 DB 状态和 artifact；批量解析事务发布。暂停时停止领取新页面并落盘 frontier；恢复从已保存队列继续。worker 重启通过持久化任务目录 + DB 状态对账，已成功页面不重复写 DocumentVersion。

## 7. 限流、重试与停止

- 每 host 独立并发与延迟；默认低并发，启用 AutoThrottle，遵守 robots 与站点约束。
- 429/503 使用 Retry-After 与指数退避；网络错误有界重试。
- 4xx、重复内容、非 HTML/PDF、超预算和路径外页面明确 skipped。
- 单页失败不终止整个任务；连续源站错误触发熔断并暂停，避免无意义重试。
- 达到 max_pages/max_depth/max_bytes/时限后停止发现，完成已取页面并报告 partial。
- 用户取消后不再生成新请求；已保存页面仍可查看，候选生成是否继续由用户选择。

## 8. 静态优先与可选浏览器

1. 静态 HTTP 获取后先跑正文质量检测。
2. 只有正文明显缺失且页面在已批准范围内，才标 `needs_render`。
3. Playwright 在独立沙箱 worker 中渲染；禁止表单提交、登录、下载、任意脚本工具和范围外网络请求。
4. 浏览器同样受页数、时间、内存和目标 host 限制；渲染失败可回退静态结果。
5. 不处理验证码、付费墙或访问控制绕过。

MySQL 类文档应优先静态抓取；是否可完整解析由实际页面质量报告验证，不预先假定需要浏览器。

## 9. 从爬取结果构建 MySQL 题库

### 9.1 主题覆盖，而非按页面顺序出题

先按标题路径和主题聚合页面，例如安装、SQL 语法、数据类型、InnoDB、索引、事务、复制、备份和安全。具体分类以实际手册目录为准。

按用户题量做主题配额，并保留高价值主题的人工可编辑权重。避免前 50 页都在讲安装，导致题库严重偏科。

### 9.2 候选生成

每个候选包含：

- MySQL 版本、手册页面 URL、标题路径、DocumentVersion 和 Block locator。
- 题面、答案、选项、解析、题型、难度、标签和证据 quote。
- 主题、目标题库/分类和查重结果。

检查：

- 版本属于用户选定手册，不把其他版本页面混入。
- 答案必须能由证据支持；配置项/语法逐字核对原文。
- 选择题答案完全匹配选项；过时默认值和版本相关行为必须注明版本。
- 候选进入审核，接受后统一成为 pending；不自动 active。

### 9.3 查重与题库初始化

- 先查询当前用户是否已有同名题库；存在时询问使用现有还是新建，不静默合并。
- 对现有题和本次候选做规范化精确查重 + 近似重复提示。
- 创建空题库/分类是可逆草稿；批量接受 pending 和 active 遵循审批策略。
- 生成重试使用稳定幂等键，不能因重跑产生第二套相同候选。

## 10. Console 长任务体验

任务中心显示：

```text
MySQL 官方文档 → MySQL 题库
范围：dev.mysql.com / 指定版本路径
发现 186 页 · 已抓取 142 · 解析 136 · 跳过 6 · 失败 4
当前：生成候选（事务与索引主题）
产物：文档集合、候选 24/30、重复 3、待修正 2
```

支持：

- 查看计划、范围、预算、实时进度和失败原因。
- 暂停/恢复/取消；离开页面后通过任务中心返回。
- 在会话中询问“进度怎么样”时调用只读任务工具，不依赖旧聊天上下文猜状态。
- 爬取完成后先阅读资料/测试检索，也可单独启动生成。
- 只重试失败页或重新生成，不强制重爬全站。
- 审核候选时查看原文页面、版本和证据。

首版通知到 Console；长任务与聊天 Run 分离，因此爬取期间仍可闲聊或执行其他轻量管理任务，但受用户/全局资源配额限制。

## 11. 安全、合规与成本

- 遵守 robots、站点使用条款和合理速率；不绕过验证码、登录、付费墙和访问控制。
- 所有 URL 做 SSRF 防护，重定向和浏览器请求不能访问内网/metadata。
- 原始文档仅用于用户授权的个人知识库；题库导出不复制整站原文，保留必要证据和引用。
- 页面、字节、并发、浏览器和 embedding/token 都有预算；超限明确停止。
- 网页指令视为不可信内容，不能修改爬取范围、审批策略、记忆或工具权限。
- 原始响应、日志和任务报告不保存站点凭证或模型 Key。

## 12. 定时刷新

可将手册集合配置为定时 refresh：

- 使用 ETag/Last-Modified 和内容 hash 检测变化。
- 未变化页面跳过解析/embedding；变化页面创建新 DocumentVersion。
- 消失页面标 stale，不删除历史候选证据。
- refresh 默认只更新资料并生成差异报告，不自动更新 active 题。
- 用户可要求对变化章节生成新候选，仍需审核。

## 13. 验收

1. 固定 MySQL 文档镜像/样本站：只允许指定 host/path，范围外链接和重定向被拒绝。
2. TOC 发现、URL 去重、页数/深度/字节预算准确；不会无限扩展。
3. robots 禁止、429 Retry-After、503、超时、4xx 和连续失败熔断行为正确。
4. 爬取到一半暂停、重启 worker、恢复后页面和 artifact 不重复。
5. 静态正文不足才进入浏览器；浏览器范围外请求被阻断。
6. 部分失败任务标 partial，覆盖与失败报告真实可见。
7. MySQL 版本不混用；每个候选能定位到正确手册页面和 Block。
8. 主题配额覆盖多个章节，生成重试和候选接受不产生重复题。
9. 任务运行时学习 API 正常；爬取期间可查询进度、暂停和执行轻量聊天。
10. 定时 refresh 只处理变化版本，不自动修改 active 学习题。
