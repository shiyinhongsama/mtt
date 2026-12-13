# 文档生成面试题纵向切片交付计划

> 日期：2026-12-13

## 范围

Console 对话支持 Markdown/TXT/PDF/DOCX 上传，解析后由独立 worker 生成带证据的候选面试题，经编辑/接受/拒绝后进入 pending。不是爬虫、OCR 或向量检索版本。

## 已完成

- [x] `0008_agent_documents`：文档、不可变解析版本、内容块与候选表。
- [x] Markdown 标题/行号、PDF 页码、DOCX 标题/表格定位；大小、编码、页数和 DOCX 展开限制。
- [x] `GenerationOutput` 结构化生成、块 ID/证据 quote 回查、选项与重复校验。
- [x] Agent worker `generate` 分支、run 状态、事件、候选与报告持久化及恢复。
- [x] 上传、生成、候选编辑/接受/拒绝 API；接受复用题库维护接口进入 pending。
- [x] Console 上传弹窗、任务中心候选审核、证据展示与编辑。
- [x] 后端文档/生成/worker 测试和 Console 候选测试。
- [x] OpenAPI 类型与 Docker 实际上传验收。
- [x] 生成上限与上传大小支持环境配置，前端通过 `/agent/model/status` 同步；超限分别返回 422/413。

## 验收记录

- 后端 **202 项**测试通过；Console **22 项**测试通过，生产构建通过。
- Docker 三服务 healthy，主库版本 `0008_agent_documents`。
- 容器内真实上传 Markdown 返回 `201`、`ready`、`block_count=2`。
- 浏览器已确认“文档出题”入口与上传弹窗可见。

## 尚未覆盖

- OCR、FTS/pgvector 检索、外搜和 Scrapy 爬取。
- 真实模型供应商的端到端质量评估（需要用户配置 BYOK）。
- 用户真实文档的点击验收与候选质量复核。
