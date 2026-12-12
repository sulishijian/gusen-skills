# 旧版单据入口 wms.queryBills

该工具仅查单据。员工要查报表时另查当前连接的报表能力。`wms.billQuery` 是另一个接口，不能套用以下参数。

直接传**顶层参数**，不用 `pageId`、`operation` 或 `filters`。分页用工具定义的 `pageNo` 和 `pageSize`。

| 意图 | 调用及结果 |
|---|---|
| 可见类型 | `mode=CATALOG`，可传 `billType` 作名称关键词。后续将返回的 `billTypeCode` 传给 `billType`。 |
| 按日期列单或统计张数 | `mode=LIST`，传 `billType`、`startDate`、`endDate`。日期用 `yyyy-MM-dd`，含首尾两天。清单读 `items`，总张数读 `pagination.totalCount`。 |
| 完整单号找单头 | `mode=FIND`，传原样的 `billCode`，已知类型可加 `billType`。按 `pagination.hasMore` 翻页，保留单号、类型和候选页大小。命中多条时请员工选择。 |

`AMBIGUOUS_TYPE` 时展示候选，选定后按编码重查。`PARTIAL` 时根据 `coverage` 说明未覆盖范围。`FIND` 只返回单头。员工要物资行时需另有支持该类型明细的入口，缺少时说明限制。
