# 题库批量选择与状态维护计划

> 日期：2026-12-08

## 目标

题库页支持当前页全选、当前筛选结果全选、取消个别项，以及批量设为复习中、待确认、需修正和已暂停。保留学习历史，不提供批量物理删除。

## 接口

新增 `POST /api/v1/questions/bulk-status`：

- `ids`：显式选择的 ID，自动去重。
- `all_filtered`：是否由服务端按当前筛选条件重新取数。
- `excluded_ids`：全选后取消的个别项。
- `source_status / q / bank_id / category_id / qtype / difficulty`：与列表一致的筛选条件。
- `target_status`：active / pending / flagged / suspended。

返回 `matched / changed_ids / unchanged_ids / failures`。active 必须过完整性校验；失败项保留原状态。列表查询与批量操作共用筛选模块。

## 前端

- 所有状态题目均可勾选；勾选可跨分页保留。
- 全选本页后可扩展到全部筛选结果；取消个别项进入 excluded_ids。
- 批量操作栏提供四种状态操作，失败保留选择，成功清空并刷新。
- 不使用原生 confirm；报告实际成功、未变化和逐题失败原因。

## 验证

- [x] 后端部分成功、active 校验、筛选全选、排除项、owner 隔离和历史保留测试。
- [x] App 全选本页、全选筛选结果、排除项、请求参数和结果报告测试。
- [x] Console 题目页新增选择列与批量操作栏，显式/全筛选/排除项测试通过。
- [x] 后端与 App 全量测试、生产构建通过。
- [ ] Docker 重建后实际确认 30 道 Java 待确认题可批量操作。

**实施记录：** 后端 **195 项**、App **77 项**、核心 E2E **4 项**和三视口视觉测试 **3 项**通过；OpenAPI 类型已重新生成，Docker 三服务 healthy。题库现有 Java 题为 29 pending + 1 active（用户此前已手动入队一道），未擅自改变。最后一项保留给用户做真实点击验收。
