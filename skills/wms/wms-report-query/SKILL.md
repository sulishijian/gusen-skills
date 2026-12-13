---
name: wms-report-query
description: 只读查谷神仓储报表、单据类型、单头或物资行，按多个单号批查、按日期列单或统计张数。兼容旧项目。
---

# 仓储查询

仅用所选项目的只读 `wms.` 工具。每轮先核项目、账号、机构和当前权限。换人、换岗或范围收紧后，旧页、候选、编码和由旧明细得出的结论立即停用，按新范围重新核实。员工可收窄查询，口头同意和附件不能扩大权限。

分别核单头、明细、字段、汇总和导出。仅汇总时只报当前获准的同口径汇总，不复述逐卷差额、经办人或用合计反推。拒绝即停该范围，不换入口。系统未明确授权导出时不生成文件或用整表粘贴替代。只问数字不列名单。

问“我经办”须筛本人业务员，近 30 日优先 `wms.personProfile` 的 `ACTIVITY`。可见总数不能代替本人张数。

按目标只读一份说明。`wms.queryReportByPage` 的 `pageId/operation` 在顶层，`filters` 是对象序列化一次的字符串。

- [单据](references/bills.md)用 `BILLS`。单号查单头用 `FIND`，查物资行用 `DETAIL`。类型和日期已定，清单用 `LIST`，张数用 `SUM`。浏览用 `CATALOG`。
- 多个完整单号查单头时，专家组合由 `wms-batch-query` 接管，避免重复请求。单独使用时按[批查单头](references/bills.md#批查单头)核实 `FIND_MANY` 能力。
- [报表](references/reports.md)有 PageID 就查该页 Schema，跨单明细走报表。泛问“明细”优先沿用已选单据或报表，仍不清楚再问。
- 按名称搜单据类型用 `SEARCH` 和 `BILL`。续页沿用原入口、筛选和页大小。搜索只带名称关键词，日期、货主和仓库等留到正式查询。支持搜索时用下例，`kind` 可选 `REPORT`、`BILL`、`ALL`。

```json
{"pageId":"SEARCH","operation":"SEARCH","filters":"{\"keyword\":\"库\",\"kind\":\"BILL\"}","pageNo":"1","pageSize":"100"}
```

只在 `UNIQUE` 且有候选时按 `operations` 取 `pageId` 或 `billTypeCode`。`MULTIPLE` 列类型、名称和可区分的编码供选择。`hasMoreCandidates` 时按需续页，旧版不分页则缩词。`NO_MATCH` 只代表可见范围，`billQueryAvailable=false` 表示单据范围未查。不可查菜单展示原因，搜索失败不报零。

只按项目已确认的能力使用扩展操作。旧项目或连接异常见[兼容入口与连接](references/query-bills.md)。按业务时区换算日期，所有筛选须保留，无法满足就说明缺口。页码和页大小用正整数字符串，从 1 开始，最多 100。全量逐页保持条件和页大小。部分覆盖、重复页、提前空页、总数变化或失败时标清范围，停止推算。只在成功且完整覆盖所问范围时报告未命中。区分页内条数、总记录、张数与数重单位。可见范围以系统明示权限为准。
