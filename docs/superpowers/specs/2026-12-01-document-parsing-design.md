# 文档解析、来源定位与检索入库设计

> 状态：待评审（2026-12-01）
> 关联：Console Agent、PostgreSQL/pgvector、记忆与候选题生成设计。

## 1. 目标

把上传文件和外部网页转换为**可检索、可定位、可复现、可用于证据出题**的结构化文档，而不是只返回一段纯文本。

首版支持：Markdown、TXT、HTML、文本型 PDF、DOCX。扫描 PDF 通过可选 OCR 适配器补充；PPTX/EPUB/复杂 Office 格式后续扩展。

核心要求：

- 原文与解析版本可追溯；任何 chunk 和候选题能定位回原文。
- 解析失败、缺字、OCR 和表格质量明确可见，不能静默当成完整成功。
- 同一文档重复上传/重试不重复入库；解析器升级不破坏旧引用。
- 解析在独立 worker，限制资源，不阻塞学习和题库 API。
- 所有文档、块、向量和检索结果按 owner 隔离。

## 2. 技术选择

| 格式 | 首版实现 | 说明 |
|---|---|---|
| Markdown | `markdown-it-py` token 流 | 保留标题层级、列表、代码围栏、表格和行号 |
| TXT | 编码探测 + 行结构 | UTF-8/BOM 优先，其他编码给警告；不静默替换乱码 |
| HTML | BeautifulSoup DOM 解析 | 去脚本/样式，保留标题、正文、链接、代码和表格；正文抽取器可作为可选增强 |
| 文本 PDF | `pypdf` 基础提取；`pdfplumber` 表格/布局增强 | 页码是一等定位；多栏、阅读顺序和表格质量需样本验收 |
| DOCX | `python-docx` + 安全 ZIP/XML 处理 | 标题、段落、表格、图片关系；不执行宏和外部关系 |
| 扫描 PDF | `OCRProvider` 可选适配器 | 光栅化 + OCR；首版可标记 needs_ocr，不阻塞文本型文档 |

暂不采用：

- **Unstructured**：格式覆盖广，但依赖和自动 partition/chunk 行为较重；后续可作为新 ParserAdapter，不影响 IR。
- **Apache Tika**：需要 Java 服务，适合格式广泛的企业场景；页内块级来源定位仍需自行处理。
- **仅使用 LlamaIndex Readers**：会与 LangGraph/自有 IR 形成重叠抽象，不能替代本项目的证据和版本模型。

OCR 首版建议独立适配 `PaddleOCR` 或其他可部署引擎，渲染器与 OCR 引擎都封装在适配器后。OCR 依赖、模型缓存和 CPU/内存限额放入独立 worker profile，不进入 FastAPI 镜像的必装依赖。

## 3. 总体流水线

```text
上传文件 / URL 抓取
        ↓
大小、扩展名、MIME、magic bytes、安全限制
        ↓
原始 Artifact（content hash）+ Document
        ↓
创建 DocumentVersion(parser_profile) + ParseTask
        ↓
独立 worker 领取（租约、心跳、幂等）
        ↓
格式 ParserAdapter → 标准化 Block[] + Asset[]
        ↓
质量报告 → 结构化 Chunk[] → 来源映射
        ↓
Postgres FTS / pg_trgm / pgvector（可选 embedding）
        ↓
检索、引用预览、证据出题
```

状态：

```text
uploaded → queued → parsing → ready
                         │→ needs_ocr
                         │→ failed
                         └→ cancelled
```

只有 `ready` 的版本进入检索和生成。`needs_ocr` 可保留已有文本层，但必须明确标为不完整。

## 4. Document IR：统一中间表示

### 4.1 Document / DocumentVersion

`Document` 是用户看到的逻辑文档；`DocumentVersion` 是一次不可变解析结果。

Document 字段：

- `id / owner_id`
- `source_type`：upload / web / manual
- 原文件名、规范化 URL、标题、MIME、大小
- `raw_artifact_id / raw_sha256`
- 当前发布版本 `current_version_id`
- 创建、更新、归档时间

DocumentVersion 字段：

- `document_id / version`
- `parser_name / parser_version / parser_profile`
- `parse_hash`：规范化块 + parser profile 的 hash
- `status / quality_report_jsonb / error`
- `created_at / published_at`

候选题、chunk 和证据引用固定到 DocumentVersion。重新解析创建新版本并原子切换 `current_version_id`；旧版本仍可供历史候选复查。

### 4.2 Block

```text
Block
  id / document_version_id / ordinal
  kind: heading | paragraph | list_item | quote | code | table | image | page_marker
  text                         规范化正文
  heading_path_jsonb           完整标题路径
  locator_jsonb                格式专用来源定位
  attrs_jsonb                  代码语言、表格结构、链接、页码等
  content_hash
```

表格保留 `attrs_jsonb` 中的行列单元格，同时生成 Markdown 文本用于检索；代码保留语言与原始缩进。图片作为独立 asset 关联块，不把 base64 塞入数据库。

### 4.3 Chunk 与来源映射

```text
Chunk
  id / document_version_id / ordinal
  search_text                  原文规范文本
  contextual_text              标题路径 + 正文，供 embedding/检索
  locator_jsonb                起始/结束来源
  token_estimate / content_hash
  fts / trigram indexes
  embedding / embedding_profile_id

ChunkBlock
  chunk_id / block_id / ordinal
```

ChunkBlock 是多对多关系，避免把 block ID 列表只放 JSON 后失去约束。候选证据必须能回到具体 Block，而不是只指向整个文档。

## 5. 来源定位规范

| 格式 | locator 示例 |
|---|---|
| Markdown | `{line_start, line_end, heading_path}` |
| TXT | `{line_start, line_end}` |
| HTML | `{url, heading_path, block_ordinal, quote_hash}`；DOM path 仅辅助 |
| PDF | `{page, block_ordinal}`；有布局坐标时增加 `bbox` |
| DOCX | `{heading_path, paragraph_ordinal}`；表格增加 table/row/cell |
| OCR PDF | `{page, bbox, ocr_confidence}` |

`quote_hash` 和 block content hash 用于发现原文变化。引用 UI 显示页码/标题路径，不只显示“来源：某 PDF”。

## 6. 各格式解析规则

### Markdown / TXT

- 统一 BOM、换行和 Unicode 规范化，同时记录变换，保证证据可在 canonical text 中回查。
- Markdown 根据 token 流维护标题路径；代码围栏不当作普通段落切开。
- 表格保留结构，链接保留目标 URL；任务列表/引用保留类型。
- TXT 先按行和空段落分块；无法识别结构时如实标为 plain text。

### HTML / 外部网页

- 保存最终 URL、原始 URL、抓取时间、标题和 raw hash。
- 删除 script/style/noscript、隐藏节点和明显导航/页脚；正文抽取必须保留可检查的质量报告。
- 保留 h1–h6、p、li、pre/code、table、blockquote 和图片说明。
- 不执行 JavaScript，不绕过登录、付费墙或站点限制；相对链接按最终 URL 规范化。
- 页面更新重新抓取生成新 DocumentVersion，不覆盖旧证据。

### PDF

- 每页独立提取并统计文本覆盖率、乱码率、空页数和异常字符。
- 文本层过少/图像占主导的页标为 OCR 候选；不能只输出空字符串后报告成功。
- `pypdf` 负责基础文本；`pdfplumber` 用于表格和布局增强。多栏阅读顺序通过固定样本验收。
- 表格输出结构化 cells + Markdown；跨页表格标记 continuation，不伪造完整表头。
- 数学公式、上下标和复杂多栏如果无法可靠恢复，进入 quality warnings，相关候选需要人工复核。

### DOCX

- 读取段落 style 形成标题路径，保留列表、表格和超链接。
- 图片作为 artifact，并关联最近的 caption/段落。
- 禁止宏执行、外部模板/关系自动下载和 XML 外部实体。
- 对 ZIP 展开大小、文件数和压缩比设限制，防 zip bomb。
- Track Changes、文本框、复杂嵌入对象若未完整支持，在报告中列出。

## 7. 分块策略

采用**结构优先、大小辅助**，不是固定字符切割：

1. 按标题路径建立 Section。
2. 在段落/列表边界组合到目标大小。
3. 代码块保持完整；过大时按行切分，并给每个 chunk 补语言与函数/标题上下文。
4. 表格按行组切分，重复表头；单元格不被截断。
5. 跨页段落保留页码范围；页眉页脚不重复注入。
6. 相邻 chunk 可有少量重叠，但 block 映射保持精确。

初始目标可配置为约 500–800 tokens、重叠约 10%，token 数为估算。中文同时参考字符数，最终参数通过中文/代码样本评估调整。

用于 embedding 的 `contextual_text` 可加入标题路径；用于证据校验的 `search_text` 保持原文，不能用生成摘要代替证据。

## 8. 索引与检索

### 写入

- 当前 DocumentVersion 的 blocks/chunks/chunkblocks 在事务中写入。
- `search_text` 建 PostgreSQL FTS 与 pg_trgm 索引。
- 可选 embedding 使用 `contextual_text`，保存 provider/model/dimensions/version。
- pgvector 首版 HNSW + cosine；不同 embedding profile 不混用索引。
- 发布时原子更新 Document.current_version_id；旧索引保留给历史版本或按保留策略清理。

### 查询

```text
owner + ready version + document/bank 元数据过滤
       ↓
FTS / trigram / vector 三路候选（vector 可禁用）
       ↓
RRF 融合 → 邻接 Block 扩展 → 去重
       ↓
返回 chunk + 原文片段 + locator + DocumentVersion
```

检索只返回当前用户可访问的版本。近似向量索引的过滤召回损失需要专项测试；不足时调整扫描策略或先过滤候选集合。

## 9. 与出题流水线的连接

候选题必须包含：

```json
{
  "document_version_id": 17,
  "chunk_id": 91,
  "block_ids": [301, 302],
  "locator": {"page": 12, "block_ordinal": 4},
  "evidence_quote": "原文中可回查的连续片段"
}
```

确定性检查：

- DocumentVersion 属于当前用户且为可引用状态。
- chunk/block 关系真实存在。
- `evidence_quote` 是对应 canonical block text 的连续子串。
- 题面、答案和选项通过现有题目校验。
- 证据不足以支持答案时标 `needs_fix`，不能由模型一句“有依据”通过。

Console 引用可打开文档预览并定位页/标题/块。重新解析后，历史候选仍显示旧版本，用户可主动查看新版差异。

## 10. 幂等、重试与版本

- 原始文件以 `(owner_id, raw_sha256)` 去重；重复上传返回已有 Document，不默认生成第二份。
- ParseTask 唯一键：`(document_version_id, parser_profile)`。
- worker 使用租约和心跳；同一 task 重试复用幂等键。
- 未发布版本失败可安全清理重建；已被引用的版本不可原地删除重写。
- 修改 parser_profile 或 parser_version 必须创建新 DocumentVersion。
- 取消在解析/embedding 边界协作停止；数据库只发布完整版本，不暴露半份 chunks。

## 11. 安全与资源限制

- 扩展名、MIME 和 magic bytes 三者检查；格式不在 allowlist 直接拒绝。
- 限制文件大小、PDF 页数、DOCX 展开大小/压缩比、解析时长、OCR 页数和单任务内存。
- 所有文件名和 artifact 路径由服务端生成；禁止路径穿越和任意输出路径。
- HTML 不执行脚本，Office 不执行宏，XML 禁外部实体，PDF 不执行嵌入动作。
- URL 抓取继续执行 SSRF 私网/重定向防护，文档中的外链不能自动触发二次抓取。
- 原生解析/OCR 进程设置资源限额；API 不持有大文件全文和模型缓存。
- 原始文档和解析结果均不进入 Git；备份包含数据库元数据和 artifact 存储。

## 12. Console 界面

文档页提供：

- 上传/URL、格式、大小、解析状态和进度。
- 质量报告：页数、块数、空页、OCR、乱码、表格和警告。
- 原文与 Block 预览；PDF 页码、Markdown 行号、DOCX 标题路径。
- “测试检索”面板，展示 FTS/trigram/vector 候选和 RRF 结果。
- 重新解析、选择 parser profile、下载原文、归档文档。
- 候选题中的证据点击后回到对应版本和 locator。

## 13. 验收样本与指标

固定 golden fixtures：

1. 中文多级标题 Markdown，含代码、表格、链接。
2. 英文 + 中文 + 代码混合 HTML，含导航噪声。
3. 文本型 PDF，含多栏、跨页表格和页眉页脚。
4. 扫描 PDF，能正确进入 needs_ocr；OCR 开启后记录页码与置信度。
5. DOCX，含标题、列表、表格、图片 caption 和复杂对象警告。
6. 错误编码、损坏 PDF、XXE、DOCX zip bomb、超限文件和路径穿越。

验收：

- Block/Chunk 数量与 golden locator 对齐，不只是“能读出文本”。
- 重复上传、worker 重试和重启不产生重复发布版本。
- 证据 quote 100% 可回查；无法支持答案的候选被拦截。
- 中文/代码检索分别评估召回，向量关闭时仍可检索。
- 跨 owner 直接 ID、FTS、trigram、向量与 artifact 下载均无泄露。
- 解析和 OCR 超时/内存限制生效，学习 API 延迟不受长任务影响。

记录真实解析成功率、OCR 覆盖率、人工修正率和证据完整率，不用单一“解析成功”掩盖内容缺失。
